"""Command notices. Resolve recipients again at send time, never trust the picker."""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.audit import append_audit
from ...services.sms_service import officer_alert, sms_mode
from ...core.db import get_db
from ...core.rbac import UserPrincipal, get_current_user
from ...core.sse import emit_event
from ...models.auth import AppUser, UserScope
from ...models.dynamic import Notification
from ...models.static import Station, Subdivision

router = APIRouter(prefix="/notices")
# Operational groups, not a numeric police-rank comparison.
STATION_TEAM = {"SW", "ASW", "PERSONNEL"}
AUDIENCES = {
    "SP": STATION_TEAM | {"DYSP", "DCRB", "SHO", "ACTING_PSI"},
    "DYSP": STATION_TEAM | {"SHO", "ACTING_PSI"},
    "SHO": STATION_TEAM | {"ACTING_PSI"},
    "ACTING_PSI": STATION_TEAM,
}


class Notice(BaseModel):
    sms: bool = False
    role: str
    recipient: Optional[str] = None
    priority: Literal["normal", "important"] = "normal"
    message: str = Field(min_length=1, max_length=360)


async def eligible(db: AsyncSession, user: UserPrincipal):
    roles = AUDIENCES.get(user.role)
    stations = user.acting_station_ids if user.role == "ACTING_PSI" else user.station_ids
    if not roles or (user.role == "ACTING_PSI" and not user.has_active_delegation):
        raise HTTPException(403, "No active command authority")
    subdivisions = set()
    if user.role == "SP":
        subdivisions = set(await db.scalars(select(Subdivision.id).where(
            Subdivision.district_id.in_(user.district_ids))))
        stations = set(await db.scalars(select(Station.id).where(Station.subdivision_id.in_(subdivisions))))
    query = (select(AppUser, UserScope, Station.name_en)
             .join(UserScope, UserScope.user_id == AppUser.id)
             .outerjoin(Station, Station.id == UserScope.station_id)
             .where(AppUser.disabled.is_(False), AppUser.id != user.user_id, AppUser.role.in_(roles))
             .order_by(AppUser.role, AppUser.username))
    result = {}
    for account, scope, station in await db.execute(query):
        if scope.station_id not in stations and not (
            user.role == "SP" and user.district_ids and (
                scope.district_id in user.district_ids or
                scope.subdivision_id in subdivisions
            )
        ):
            continue
        result[account.id] = {"id": account.id, "name": account.display_name or account.username,
                              "role": account.role, "station": station, "station_id": scope.station_id}
    return result


@router.get("/recipients")
async def recipients(user: UserPrincipal = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return list((await eligible(db, user)).values())


@router.post("", status_code=201)
async def send_notice(body: Notice, user: UserPrincipal = Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)):
    message = body.message.strip()
    if not message:
        raise HTTPException(422, "Enter a message")
    targets = [r for r in (await eligible(db, user)).values()
               if r["role"] == body.role and (body.recipient is None or r["id"] == body.recipient)]
    if not targets:
        raise HTTPException(403, "No eligible recipients for this selection")
    if body.sms and not sms_mode()["enabled"]:
        raise HTTPException(409, "Enable live SMS first or uncheck SMS to send in-app only.")
    queued = 0
    for target in targets:
        notification = Notification(to_user_id=target["id"], to_role=target["role"],
                            station_id=target["station_id"], kind="NOTICE",
                            payload={"title": f"{user.role} · {user.display_name or user.username}",
                                     "message": message, "priority": body.priority})
        db.add(notification)
        if body.sms:
            await db.flush()
            account = await db.get(AppUser, target["id"])
            if await officer_alert(db, account.personnel_id, target["station_id"],
                                   f"notice:{notification.id}", "", notice=True):
                queued += 1
    await append_audit(db, action="NOTICE_SENT", entity="notification", entity_id=user.user_id,
                       actor=user.user_id, actor_role=user.role, acting_for=user.acting_for,
                       after={"role": body.role, "recipients": [r["id"] for r in targets],
                              "priority": body.priority}, ip=user.ip)
    await db.commit()
    # Only an invalidation signal is shared. The inbox enforces the recipient's identity.
    for station_id in {r["station_id"] for r in targets}:
        await emit_event("notification.created", {}, station_id=station_id, target_role=body.role, db=db)
    return {"count": len(targets), "sms_queued": queued}
