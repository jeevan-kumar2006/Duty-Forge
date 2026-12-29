"""Shared emergency reservation checks for dispatch and roster writers."""
from datetime import timedelta, timezone
from fastapi import HTTPException
from sqlalchemy import select
from ..models.dynamic import Assignment, StatusPeriod, LeaveRequest
from ..models.incidents import Incident, ACTIVE
from ..models.static import Personnel, PersonnelSkill
from ..models.auth import AppUser

IST = timezone(timedelta(hours=5, minutes=30))


def reserved(start, end):
    return select(Incident.responder_id).where(
        Incident.status.in_(ACTIVE), Incident.starts < end, Incident.ends > start)


async def guard_roster(db, pid, start, end):
    await db.scalar(select(Personnel.id).where(Personnel.id == pid).with_for_update())
    if await db.scalar(reserved(start, end).where(Incident.responder_id == pid)):
        raise HTTPException(409, "Officer reserved for an emergency response")


async def candidates(db, station, start, end, skill):
    people = (await db.scalars(select(Personnel).where(
        Personnel.station_id == station, Personnel.active.is_(True)
    ).order_by(Personnel.rank, Personnel.belt_no))).all()
    ids = [p.id for p in people]

    async def matches(column, *conditions):
        return set(await db.scalars(select(column).where(column.in_(ids), *conditions)))

    blocked = {
        "Existing emergency": set(await db.scalars(reserved(start, end).where(Incident.responder_id.in_(ids)))),
        "Overlapping duty": await matches(Assignment.personnel_id, Assignment.voided.is_(False),
                                          Assignment.during_start < end, Assignment.during_end > start),
        "Unavailable": await matches(StatusPeriod.personnel_id, StatusPeriod.during_start < end,
                                     StatusPeriod.during_end > start),
        "Approved leave": await matches(LeaveRequest.personnel_id, LeaveRequest.state == "APPROVED",
                                        LeaveRequest.start_date <= (end.astimezone(IST) - timedelta(microseconds=1)).date(),
                                        LeaveRequest.end_date >= start.astimezone(IST).date()),
    }
    if skill:
        blocked["Skill required"] = set(ids) - await matches(PersonnelSkill.personnel_id, PersonnelSkill.skill == skill)
    blocked["No responder login"] = set(ids) - await matches(AppUser.personnel_id, AppUser.disabled.is_(False),
                                                             AppUser.role == "PERSONNEL")
    return [dict(id=p.id, name=f"{p.rank} {p.belt_no} · {p.name_en}",
                 conflict=next((reason for reason, group in blocked.items() if p.id in group), None))
            for p in people]
