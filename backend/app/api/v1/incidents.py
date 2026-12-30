"""Scoped intake, reservation, explicit response actions and durable alert delivery."""
import asyncio
import hashlib
import logging
import os
from datetime import datetime, timezone, timedelta
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime
from sqlalchemy import select, update, case
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.audit import append_audit
from ...core.db import get_db, SessionLocal
from ...core.rbac import UserPrincipal, get_current_user, allowed_station_ids
from ...core.sse import emit_event
from ...models.dynamic import Notification
from ...models.incidents import Incident, IncidentEvent, ACTIVE, OPERATORS
from ...models.static import Station, Personnel
from ...services.dispatch import candidates
from ...services.ledger_service import record_workload_completion

from ...services.sms_service import officer_alert

router = APIRouter(prefix="/incidents", tags=["incidents"])
DB = Annotated[AsyncSession, Depends(get_db)]
User = Annotated[UserPrincipal, Depends(get_current_user)]
Skill = Literal["", "CCTNS", "DRIVER", "CRIME", "SW", "SB", "COMPUTER", "LO"]
UTC = timezone.utc


class Request(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    client_request_id: str = Field(min_length=1, max_length=80)


class Intake(Request):
    station_id: int
    category: Literal["Traffic", "Medical", "Fire", "Public order", "Other"]
    priority: Literal["Critical", "High", "Normal"]
    description: str = Field(min_length=1, max_length=2000)
    location: str = Field(default="", max_length=300)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)


class Assign(Request):
    expected_version: int
    responder_id: str
    starts: AwareDatetime
    ends: AwareDatetime
    skill: Skill = ""


class Transition(Request):
    expected_version: int
    action: Literal["Acknowledged", "Responding", "Resolved", "Cancelled", "Escalated"]
    note: str = Field(default="", max_length=2000)


def scoped(user):
    query = select(Incident)
    allowed = allowed_station_ids(user)
    if allowed is not None:
        query = query.where(Incident.station_id.in_(allowed))
    if user.role == "PERSONNEL" and user.personnel_id:
        return query.where(Incident.responder_id == user.personnel_id)
    if user.role not in OPERATORS:
        raise HTTPException(403, "Incident access unavailable")
    return query


async def get_one(db, user, iid, lock=False):
    query = scoped(user).where(Incident.id == iid)
    row = await db.scalar(query.with_for_update() if lock else query)
    if not row:
        raise HTTPException(404, "Incident not found")
    return row


def view(row):
    result = {}
    for col in Incident.__table__.columns.keys():
        value = getattr(row, col)
        if isinstance(value, datetime) and not value.tzinfo:
            value = value.replace(tzinfo=UTC)
        result[col] = value
    return result


@router.get("")
async def queue(db: DB, user: User, station_id: int | None = None, status: str = "", priority: str = "",
                offset: int = 0, limit: int = 100):
    q = scoped(user)
    if station_id is not None:
        q = q.where(Incident.station_id == station_id)
    if status == "active":
        q = q.where(Incident.status.in_(ACTIVE))
    elif status:
        q = q.where(Incident.status == status)
    if priority:
        q = q.where(Incident.priority == priority)
    q = q.order_by(Incident.status.in_(ACTIVE).desc(),
                   case({"Critical": 0, "High": 1}, value=Incident.priority, else_=2),
                   Incident.created_at, Incident.id)
    return [view(row) for row in await db.scalars(q.offset(max(0, offset)).limit(min(200, max(1, limit))))]


@router.get("/{iid}")
async def detail(iid: str, db: DB, user: User):
    return view(await get_one(db, user, iid))


@router.get("/{iid}/history")
async def history(iid: str, db: DB, user: User):
    await get_one(db, user, iid)
    return [dict(id=e.id, actor=e.actor, status=e.status, version=e.version, at=e.at.replace(tzinfo=UTC))
            for e in await db.scalars(select(IncidentEvent).where(
                IncidentEvent.incident_id == iid).order_by(IncidentEvent.version))]


def check_window(start, end):
    if start >= end or end <= datetime.now(UTC) or end - start > timedelta(days=1):
        raise HTTPException(422, "Choose a valid response window of up to 24 hours")


@router.get("/{iid}/candidates")
async def choices(iid: str, db: DB, user: User, starts: AwareDatetime, ends: AwareDatetime, skill: Skill = ""):
    if user.role not in OPERATORS:
        raise HTTPException(403, "Supervisor required")
    row = await get_one(db, user, iid)
    check_window(starts, ends)
    return await candidates(db, row.station_id, starts.astimezone(UTC), ends.astimezone(UTC), skill)


def interval(priority):
    seconds = os.getenv("INCIDENT_REMINDER_" + priority.upper(), "300")
    return timedelta(seconds=max(10, min(86400, int(seconds))) if seconds.isdecimal() and len(seconds) < 10 else 300)


def payload(row, event):
    return dict(event_id=event.id, incident_id=row.id, station_id=row.station_id,
                version=event.version, occurred_at=event.at.replace(tzinfo=UTC).isoformat())


async def replay(db, user, body, fingerprint):
    event = await db.scalar(select(IncidentEvent).where(
        IncidentEvent.actor == user.user_id, IncidentEvent.request_id == body.client_request_id))
    if event:
        if fingerprint != event.fingerprint:
            raise HTTPException(409, "Request ID already used for different input")
        return view(await get_one(db, user, event.incident_id))


async def change(db, user, body, iid=""):
    digest = hashlib.sha256((iid + body.model_dump_json()).encode()).hexdigest()
    # SQLite lacks row locks. Acquire the writer lock before eligibility reads.
    if db.get_bind().dialect.name == "sqlite":
        await db.execute(update(Incident).where(Incident.id == "").values(version=0))
    existing = await replay(db, user, body, digest)
    if existing:
        return existing
    now = datetime.now(UTC)
    previous = None
    if isinstance(body, (Intake, Assign)) and os.getenv("INCIDENT_INTAKE", "true").lower() == "false":
        raise HTTPException(503, "New incidents and assignments are temporarily disabled")
    if isinstance(body, Intake):
        if user.role not in OPERATORS:
            raise HTTPException(403, "Operator required")
        allowed = allowed_station_ids(user)
        if (allowed is not None and body.station_id not in allowed) or not await db.get(Station, body.station_id):
            raise HTTPException(404, "Station not found")
        if ((body.latitude is None) != (body.longitude is None)
                or (body.latitude is None and not body.location)
                or (body.latitude is not None and 70 <= body.latitude <= 85 and 8 <= body.longitude <= 20)):
            raise HTTPException(422, "Provide a location or valid latitude and longitude")
        row = Incident(**body.model_dump(exclude={"client_request_id"}), id=str(uuid4()),
                       reporter=user.user_id, created_at=now, version=0, status="Open")
        db.add(row)
        action = "Open"
    else:
        row = await get_one(db, user, iid, True)
        previous = row.status
        if row.version != body.expected_version or previous not in ACTIVE:
            retry = await replay(db, user, body, digest)
            if retry:
                return retry
            raise HTTPException(409, "Incident changed. Refresh and review before retrying.")
        action = "Assigned" if isinstance(body, Assign) else body.action
        if action in ("Acknowledged", "Responding"):
            if not user.personnel_id or user.personnel_id != row.responder_id:
                raise HTTPException(403, "Only the assigned responder can confirm this action")
        elif user.role not in OPERATORS:
            raise HTTPException(403, "Operator required")
        required = {"Assigned": "Open", "Acknowledged": "Assigned", "Responding": "Acknowledged",
                    "Resolved": "Responding", "Escalated": "Open"}
        if action in required and required[action] != previous:
            raise HTTPException(409, "Invalid status change")
        if action == "Assigned":
            starts, ends = body.starts.astimezone(UTC), body.ends.astimezone(UTC)
            check_window(starts, ends)
            await db.scalar(select(Personnel.id).where(Personnel.id == body.responder_id,
                                                       Personnel.station_id == row.station_id).with_for_update())
            options = await candidates(db, row.station_id, starts, ends, body.skill)
            person = next((p for p in options if p["id"] == body.responder_id and not p["conflict"]), None)
            if not person:
                raise HTTPException(409, "Responder unavailable. Refresh candidates.")
            row.responder_id, row.owner, row.assignment_id = person["id"], person["name"], str(uuid4())
            row.starts, row.ends, row.skill = starts, ends, body.skill
            row.remind_at = max(now, starts) + interval(row.priority)
        elif action == "Acknowledged":
            row.acknowledged_at, row.remind_at = now, None
        elif action == "Responding":
            row.responding_at = now
        elif action == "Escalated":
            if await db.scalar(select(IncidentEvent.id).where(IncidentEvent.incident_id == iid,
                                                               IncidentEvent.status == action)):
                raise HTTPException(409, "Already escalated")
        else:
            if not body.note:
                raise HTTPException(422, "Closure note required")
            row.closed_by, row.closed_at, row.closure_note, row.remind_at = user.user_id, now, body.note, None
            if action == "Resolved" and row.responder_id:
                await record_workload_completion(
                    db,
                    personnel_id=row.responder_id,
                    on_date=now.date(),
                    source_kind="EMERGENCY_WORK",
                    source_id=row.id,
                    su=1.5,
                    is_night=False,
                )
        if action != "Escalated":
            row.status = action
    row.updated_at = now
    row.version += 1
    event = IncidentEvent(id=str(uuid4()), incident_id=row.id, actor=user.user_id, fingerprint=digest,
                          request_id=body.client_request_id, previous=previous, status=action,
                          at=now, version=row.version)
    try:
        await db.flush()
        db.add(event)
        if action in ("Open", "Assigned", "Escalated"):
            target = dict(to_personnel=row.responder_id) if action == "Assigned" else dict(to_role="SP" if action == "Escalated" else "SHO")
            db.add(Notification(**target, station_id=row.station_id, kind="INCIDENT_" + action.upper(),
                                payload=payload(row, event), created_at=now))
        if action == "Assigned":
            await officer_alert(db, row.responder_id, row.station_id, f"incident:{event.id}", "New assignment")
        await append_audit(db, action="INCIDENT_" + action.upper(), entity="incident", entity_id=row.id,
                           actor=user.user_id, actor_role=user.role, station_id=row.station_id,
                           before={"status": previous}, after={"status": row.status, "event_id": event.id})
        await db.commit()
    except IntegrityError:
        await db.rollback()
        retry = await replay(db, user, body, digest)
        if retry:
            return retry
        raise HTTPException(409, "Concurrent change. Refresh and retry.")
    return view(row)


@router.post("", status_code=201)
async def create(body: Intake, db: DB, user: User):
    return await change(db, user, body)


@router.post("/{iid}/assign")
async def assign(iid: str, body: Assign, db: DB, user: User):
    return await change(db, user, body, iid)


@router.post("/{iid}/transitions")
async def transition(iid: str, body: Transition, db: DB, user: User):
    return await change(db, user, body, iid)


async def deliver(db):
    now = datetime.now(UTC)
    due = select(Incident).where(Incident.status == "Assigned", Incident.remind_at <= now)
    for row in await db.scalars(due):
        result = await db.execute(update(Incident).where(
            Incident.id == row.id, Incident.status == "Assigned", Incident.remind_at <= now
        ).values(remind_at=now + interval(row.priority)).execution_options(synchronize_session=False))
        if result.rowcount:
            db.add(Notification(to_role="SHO", station_id=row.station_id, kind="INCIDENT_OVERDUE",
                                payload={"incident_id": row.id, "version": row.version}, created_at=now))
    events = select(IncidentEvent, Incident).join(Incident).where(
        IncidentEvent.delivered.is_(False)).order_by(IncidentEvent.at).limit(100)
    for event, row in await db.execute(events):
        await emit_event(
            "incident.changed",
            payload(row, event),
            station_id=row.station_id,
            target_personnel_id=row.responder_id,
            event_uid=f"inc:{event.id}",
            db=db,
        )
        event.delivered = True
    await db.commit()


async def worker():
    while True:
        try:
            async with SessionLocal() as db:
                await deliver(db)
        except Exception:
            logging.exception("Incident delivery will retry")
        await asyncio.sleep(3)
