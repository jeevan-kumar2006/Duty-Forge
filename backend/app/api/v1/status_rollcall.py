"""Status entries (with W/OFF -> C-OFF minting), roll-call, and drift D1-D4 endpoints."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.audit import append_audit
from ...core.db import get_db
from ...core.rbac import Role, UserPrincipal, assert_station_scope, get_current_user, require_roles
from ...core.sse import emit_event
from ...models.dynamic import (
    Assignment,
    Attendance,
    CoffCredit,
    DriftFlag,
    Notification,
    Roster,
    RosterSlot,
    StatusPeriod,
)
from ...models.static import DutyTemplate, Personnel
from ...schemas.roster import DriftResolve, RollcallSubmit, StatusCreate

router = APIRouter(tags=["status_rollcall"])


@router.post("/status", status_code=201)
async def create_status_period(
    body: StatusCreate,
    user: UserPrincipal = Depends(require_roles(Role.SW, Role.ASW, Role.SHO, Role.ACTING_PSI, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    p = await db.get(Personnel, body.personnel_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Personnel not found")
    assert_station_scope(user, p.station_id)

    # Portable overlap guard (mirrors PG EXCLUDE gist ex_status_period_overlap)
    overlap = (
        await db.execute(
            select(StatusPeriod).where(
                StatusPeriod.personnel_id == body.personnel_id,
                StatusPeriod.cancelled.is_(False),
                StatusPeriod.during_start < body.during_end,
                StatusPeriod.during_end > body.during_start,
            )
        )
    ).scalars().first()
    if overlap is not None:
        raise HTTPException(
            status_code=409,
            detail=f"Overlaps existing status period {overlap.id} ({overlap.status})",
        )

    sp = StatusPeriod(
        personnel_id=body.personnel_id,
        status=body.status,
        during_start=body.during_start,
        during_end=body.during_end,
        location=body.location,
        out_station=body.out_station,
        source=body.source,
        reason=body.reason,
        created_by=user.user_id,
    )
    db.add(sp)
    await db.flush()
    await append_audit(
        db,
        action="STATUS_CREATE",
        entity="status_period",
        entity_id=str(sp.id),
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=p.station_id,
        after=body.model_dump(mode="json"),
        ip=user.ip,
    )
    await db.commit()
    await emit_event("board.delta", {"station_id": p.station_id, "status_id": sp.id}, station_id=p.station_id, db=db)
    return {"id": sp.id, "personnel_id": sp.personnel_id, "status": sp.status}


@router.delete("/status/{status_id}")
async def cancel_status_period(
    status_id: int,
    reason: str = Query(default="CANCELLED_FOR_DUTY"),
    user: UserPrincipal = Depends(require_roles(Role.SW, Role.SHO, Role.ACTING_PSI, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    sp = await db.get(StatusPeriod, status_id)
    if sp is None:
        raise HTTPException(status_code=404, detail="Status period not found")
    p = await db.get(Personnel, sp.personnel_id)
    if p:
        assert_station_scope(user, p.station_id)
    if sp.cancelled:
        return {"ok": True, "already_cancelled": True, "coff_minted": False}

    sp.cancelled = True
    sp.reason = reason
    coff_id: Optional[int] = None

    # Atomic C-OFF minting when W/OFF is cancelled (mirrors PG trg_mint_coff)
    if sp.status == "W_OFF":
        today = date.today()
        coff = CoffCredit(
            personnel_id=sp.personnel_id,
            earned_on=today,
            expires_on=today + timedelta(days=30),
            source_status_period=sp.id,
            state="ESCROW",
        )
        db.add(coff)
        await db.flush()
        coff_id = coff.id
        db.add(
            Notification(
                to_personnel=sp.personnel_id,
                station_id=p.station_id if p else None,
                kind="COFF_MINTED",
                payload={"status_period_id": sp.id, "coff_credit_id": coff_id, "reason": reason},
            )
        )

    await append_audit(
        db,
        action="STATUS_CANCEL",
        entity="status_period",
        entity_id=str(sp.id),
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=p.station_id if p else None,
        before={"status": sp.status, "cancelled": False},
        after={"status": sp.status, "cancelled": True, "coff_credit_id": coff_id},
        reason=reason,
        ip=user.ip,
    )
    await db.commit()
    if p:
        await emit_event("board.delta", {"station_id": p.station_id, "coff_minted": coff_id is not None}, station_id=p.station_id, db=db)
    return {"ok": True, "id": sp.id, "coff_minted": coff_id is not None, "coff_credit_id": coff_id}


@router.get("/rollcall/{station_id}/{on_date}/pool")
async def get_rollcall_pool(
    station_id: int,
    on_date: date,
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    assert_station_scope(user, station_id)
    people = (
        await db.execute(
            select(Personnel).where(
                Personnel.station_id == station_id,
                Personnel.active.is_(True),
                Personnel.is_auxiliary.is_(False),
            )
        )
    ).scalars().all()
    p_ids = [p.id for p in people]
    att_map = {
        a.personnel_id: a
        for a in (
            await db.execute(
                select(Attendance).where(Attendance.on_date == on_date, Attendance.personnel_id.in_(p_ids))
            )
        ).scalars().all()
    } if p_ids else {}

    day_start = datetime.combine(on_date, time.min, tzinfo=timezone.utc)
    day_end = datetime.combine(on_date, time.max, tzinfo=timezone.utc)
    sp_map = {
        sp.personnel_id: sp.status
        for sp in (
            await db.execute(
                select(StatusPeriod).where(
                    StatusPeriod.personnel_id.in_(p_ids),
                    StatusPeriod.cancelled.is_(False),
                    StatusPeriod.during_start <= day_end,
                    StatusPeriod.during_end >= day_start,
                )
            )
        ).scalars().all()
    } if p_ids else {}

    pool = []
    for p in people:
        att = att_map.get(p.id)
        pool.append(
            {
                "personnel_id": p.id,
                "label": p.label,
                "rank": p.rank,
                "belt_no": p.belt_no,
                "name_en": p.name_en,
                "status": sp_map.get(p.id, "AVAILABLE"),
                "present": att.present if att else None,
                "reported_from": att.reported_from if att else None,
            }
        )
    return {"station_id": station_id, "on_date": on_date.isoformat(), "pool": pool}


@router.post("/rollcall/{station_id}/{on_date}")
async def submit_rollcall(
    station_id: int,
    on_date: date,
    body: RollcallSubmit,
    user: UserPrincipal = Depends(require_roles(Role.SW, Role.ASW, Role.SHO, Role.ACTING_PSI, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    assert_station_scope(user, station_id)
    now = datetime.now(timezone.utc)
    domino_alerts: List[Dict[str, Any]] = []
    tpl_map = {t.id: t for t in (await db.execute(select(DutyTemplate))).scalars().all()}

    for entry in body.entries:
        att = await db.get(Attendance, (entry.personnel_id, on_date))
        if att:
            att.present = entry.present
            att.rollcall_at = now
            att.reported_from = entry.reported_from
            att.marked_by = user.user_id
        else:
            db.add(
                Attendance(
                    personnel_id=entry.personnel_id,
                    on_date=on_date,
                    rollcall_at=now,
                    present=entry.present,
                    reported_from=entry.reported_from,
                    marked_by=user.user_id,
                )
            )
        # Transition DUE_FROM_LEAVE -> cancelled when officer reports present
        if entry.present and entry.reported_from == "DUE_FROM_LEAVE":
            day_start = datetime.combine(on_date, time.min, tzinfo=timezone.utc)
            day_end = datetime.combine(on_date, time.max, tzinfo=timezone.utc)
            sp_list = (
                await db.execute(
                    select(StatusPeriod).where(
                        StatusPeriod.personnel_id == entry.personnel_id,
                        StatusPeriod.status == "DUE_FROM_LEAVE",
                        StatusPeriod.cancelled.is_(False),
                        StatusPeriod.during_start <= day_end,
                        StatusPeriod.during_end >= day_start,
                    )
                )
            ).scalars().all()
            for sp in sp_list:
                sp.cancelled = True
                sp.reason = "REPORTED_AT_ROLLCALL"

        # If marked ABSENT while holding a CRITICAL_HANDOVER assignment -> domino alert!
        if not entry.present and body.trigger_domino_on_critical_absent:
            day_start = datetime.combine(on_date, time.min, tzinfo=timezone.utc)
            day_end = datetime.combine(on_date, time.max, tzinfo=timezone.utc)
            crit_asns = (
                await db.execute(
                    select(Assignment, RosterSlot, Roster)
                    .join(RosterSlot, RosterSlot.id == Assignment.slot_id)
                    .join(Roster, Roster.id == RosterSlot.roster_id)
                    .where(
                        Assignment.personnel_id == entry.personnel_id,
                        Assignment.voided.is_(False),
                        Roster.station_id == station_id,
                        Assignment.during_start <= day_end,
                        Assignment.during_end >= day_start,
                    )
                )
            ).all()
            for a, rs, r in crit_asns:
                tpl = tpl_map.get(rs.template_id)
                if tpl and tpl.criticality in {"CRITICAL_HANDOVER", "STATUTORY"}:
                    alert_payload = {
                        "roster_id": r.id,
                        "slot_id": rs.id,
                        "slot_key": rs.slot_key,
                        "tpl_code": tpl.code,
                        "absent_personnel_id": entry.personnel_id,
                    }
                    domino_alerts.append(alert_payload)
                    db.add(Notification(to_role="SHO", station_id=station_id, kind="DOMINO_ALERT", payload=alert_payload))

    await append_audit(
        db,
        action="ROLLCALL_SUBMIT",
        entity="attendance",
        entity_id=f"{station_id}:{on_date.isoformat()}",
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=station_id,
        after={"entries": len(body.entries), "domino_alerts": len(domino_alerts)},
        ip=user.ip,
    )
    await db.commit()
    await emit_event("board.delta", {"station_id": station_id, "on_date": on_date.isoformat()}, station_id=station_id, db=db)
    for alert in domino_alerts:
        await emit_event("domino.alert", alert, station_id=station_id, db=db)
    return {"ok": True, "recorded": len(body.entries), "domino_alerts": domino_alerts}


@router.get("/boards/{station_id}/drift")
async def get_board_drifts(
    station_id: int,
    user: UserPrincipal = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    assert_station_scope(user, station_id)
    rows = (
        await db.execute(select(DriftFlag).where(DriftFlag.station_id == station_id).order_by(DriftFlag.code.asc(), DriftFlag.id.asc()))
    ).scalars().all()
    p_map = {p.id: p.label for p in (await db.execute(select(Personnel).where(Personnel.station_id == station_id))).scalars().all()}
    return {
        "station_id": station_id,
        "unresolved_count": sum(1 for r in rows if r.resolved_by is None),
        "drifts": [
            {
                "id": r.id,
                "code": r.code,
                "kind": r.kind,
                "personnel_id": r.personnel_id,
                "label": p_map.get(r.personnel_id, r.personnel_id) if r.personnel_id else None,
                "detail": r.detail,
                "resolved": r.resolved_by is not None,
                "resolved_by": r.resolved_by,
                "resolved_at": r.resolved_at.isoformat() if r.resolved_at else None,
                "resolution_note": r.resolution_note,
            }
            for r in rows
        ],
    }


@router.post("/drift/{drift_id}/resolve")
async def resolve_drift(
    drift_id: int,
    body: DriftResolve,
    user: UserPrincipal = Depends(require_roles(Role.SW, Role.ASW, Role.SHO, Role.ACTING_PSI, Role.SYSADMIN)),
    db: AsyncSession = Depends(get_db),
):
    dr = await db.get(DriftFlag, drift_id)
    if dr is None:
        raise HTTPException(status_code=404, detail="Drift flag not found")
    assert_station_scope(user, dr.station_id)
    dr.resolved_by = user.user_id
    dr.resolved_at = datetime.now(timezone.utc)
    dr.resolution_note = f"[{body.action}] {body.resolution_note}"
    await append_audit(
        db,
        action="DRIFT_RESOLVE",
        entity="drift_flag",
        entity_id=str(dr.id),
        actor=user.user_id,
        actor_role=user.role,
        acting_for=user.acting_for,
        station_id=dr.station_id,
        after={"code": dr.code, "action": body.action, "note": body.resolution_note},
        ip=user.ip,
    )
    await db.commit()
    await emit_event("drift", {"station_id": dr.station_id, "drift_id": dr.id, "resolved": True}, station_id=dr.station_id, db=db)
    return {"ok": True, "id": dr.id, "code": dr.code, "resolved": True}
