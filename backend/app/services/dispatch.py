"""Shared emergency reservation checks for dispatch and roster writers."""
from datetime import timedelta, timezone
from fastapi import HTTPException
from sqlalchemy import select
from ..models.dynamic import Assignment, Attendance, StatusPeriod, LeaveRequest, Roster, RosterSlot
from ..models.incidents import Incident, ACTIVE
from ..models.static import Personnel, PersonnelSkill
from ..models.auth import AppUser
from .availability import IST, compute_station_availability


def reserved(start, end):
    return select(Incident.responder_id).where(
        Incident.status.in_(ACTIVE), Incident.starts < end, Incident.ends > start)


async def guard_roster(db, pid, start, end):
    await db.scalar(select(Personnel.id).where(Personnel.id == pid).with_for_update())
    if await db.scalar(reserved(start, end).where(Incident.responder_id == pid)):
        raise HTTPException(409, "Officer reserved for an emergency response")


async def candidates(db, station, start, end, skill):
    avail = await compute_station_availability(db, station, start, end)
    people = sorted(avail.officers_by_id.values(), key=lambda p: (p.rank, p.belt_no))
    ids = [p.id for p in people]

    async def matches(column, *conditions):
        if not ids:
            return set()
        return set(await db.scalars(select(column).where(column.in_(ids), *conditions)))

    blocked = {
        "Existing emergency": avail.emergency_ids,
        "Overlapping duty": await matches(
            Assignment.personnel_id,
            Assignment.voided.is_(False),
            Assignment.during_start < end,
            Assignment.during_end > start,
        ),
        "Post-night rest": avail.rest_ids,
        "Training / away": avail.training_ids | avail.away_ids,
        "Absent at roll call": avail.absent_ids,
        "Approved leave": avail.leave_ids,
    }
    if skill:
        blocked["Skill required"] = {p.id for p in people if skill not in p.skills}
    blocked["No responder login"] = set(ids) - await matches(
        AppUser.personnel_id, AppUser.disabled.is_(False), AppUser.role == "PERSONNEL"
    )
    return [
        dict(
            id=p.id,
            name=f"{p.rank} {p.belt_no} · {p.name_en}",
            conflict=next((reason for reason, group in blocked.items() if p.id in group), None),
        )
        for p in people
    ]
