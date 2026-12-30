"""Single source of truth for interval-based personnel availability across station, district, and dispatch views."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, Iterable, List, Optional, Sequence, Set

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from engine import REGULAR_RANKS

from ..models.dynamic import (
    Assignment,
    Attendance,
    LeaveRequest,
    Roster,
    RosterSlot,
    StatusPeriod,
)
from ..models.incidents import ACTIVE as ACTIVE_INCIDENT_STATUSES, Incident
from ..models.static import Personnel, PersonnelSkill, ServiceEvent

IST = timezone(timedelta(hours=5, minutes=30))


def as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def ist_day_bounds_utc(on_date: date) -> tuple[datetime, datetime]:
    """Return UTC [start, end) bounds for a calendar day in IST."""
    start_ist = datetime.combine(on_date, time(0, 0), tzinfo=IST)
    end_ist = start_ist + timedelta(days=1)
    return start_ist.astimezone(timezone.utc), end_ist.astimezone(timezone.utc)


@dataclass(frozen=True)
class EffectiveOfficer:
    id: str
    station_id: int
    rank: str
    belt_no: str
    label: str
    name_en: str
    gender: str
    cadre: str
    is_auxiliary: bool
    skills: frozenset[str] = field(default_factory=frozenset)


@dataclass
class StationAvailability:
    station_id: int
    interval_start: datetime
    interval_end: datetime
    active_regular_ids: Set[str]
    auxiliary_ids: Set[str]
    leave_ids: Set[str]
    training_ids: Set[str]
    rest_ids: Set[str]
    away_ids: Set[str]
    absent_ids: Set[str]
    emergency_ids: Set[str]
    deployed_ids: Set[str]
    available_ids: Set[str]
    by_rank: Dict[str, Dict[str, int]]
    officers_by_id: Dict[str, EffectiveOfficer]

    @property
    def actual_total(self) -> int:
        return len(self.active_regular_ids)

    @property
    def available_total(self) -> int:
        return len(self.available_ids)

    @property
    def deployed_total(self) -> int:
        # Distinct officers actively deployed on published duties or active emergencies
        return len(self.deployed_ids | self.emergency_ids)


LEAVE_STATUSES = frozenset({"W_OFF", "CL", "EL", "C_OFF", "COM_LEAVE"})
TRAINING_STATUSES = frozenset({"TRAINING"})
REST_STATUSES = frozenset({"POST_NIGHT_REST"})
AWAY_STATUSES = frozenset({"OOD", "OUT_OF_DISTRICT", "SPL_DUTY", "DUE_FROM_LEAVE"})
ABSENT_STATUSES = frozenset({"ABSENT"})


async def resolve_effective_officers(
    db: AsyncSession,
    station_ids: Sequence[int],
    on_date: date,
    *,
    include_auxiliary: bool = True,
) -> Dict[int, List[EffectiveOfficer]]:
    """Resolve effective station posting and rank for active personnel on `on_date`, honoring ServiceEvents."""
    st_set = set(station_ids)
    if not st_set:
        return {}

    # Load all active personnel currently in these stations OR with a ServiceEvent targeting them
    ev_rows = (
        await db.execute(
            select(ServiceEvent)
            .where(ServiceEvent.effective_start <= on_date)
            .order_by(ServiceEvent.effective_start.asc(), ServiceEvent.id.asc())
        )
    ).scalars().all()

    events_by_pid: Dict[str, List[ServiceEvent]] = {}
    extra_pids: Set[str] = set()
    for ev in ev_rows:
        if ev.effective_end is not None and ev.effective_end < on_date:
            continue
        events_by_pid.setdefault(ev.personnel_id, []).append(ev)
        if ev.to_station in st_set or ev.from_station in st_set:
            extra_pids.add(ev.personnel_id)

    p_q = select(Personnel).where(Personnel.active.is_(True))
    if extra_pids:
        p_q = p_q.where((Personnel.station_id.in_(st_set)) | (Personnel.id.in_(extra_pids)))
    else:
        p_q = p_q.where(Personnel.station_id.in_(st_set))
    people = list((await db.execute(p_q)).scalars().all())
    p_ids = [p.id for p in people]

    skills_map: Dict[str, Set[str]] = {pid: set() for pid in p_ids}
    if p_ids:
        for sk in (
            await db.execute(select(PersonnelSkill).where(PersonnelSkill.personnel_id.in_(p_ids)))
        ).scalars().all():
            skills_map.setdefault(sk.personnel_id, set()).add(sk.skill)

    # Also check future-dated TRANSFER events whose `from_station` still holds the officer before effective_start
    future_transfers = (
        await db.execute(
            select(ServiceEvent)
            .where(
                ServiceEvent.kind == "TRANSFER",
                ServiceEvent.effective_start > on_date,
                ServiceEvent.personnel_id.in_(p_ids) if p_ids else False,
            )
            .order_by(ServiceEvent.effective_start.asc())
        )
    ).scalars().all()
    future_by_pid: Dict[str, ServiceEvent] = {}
    for fev in future_transfers:
        future_by_pid.setdefault(fev.personnel_id, fev)

    by_station: Dict[int, List[EffectiveOfficer]] = {sid: [] for sid in st_set}
    for p in people:
        eff_station = p.station_id
        eff_rank = p.rank
        for ev in events_by_pid.get(p.id, ()):
            if ev.kind == "TRANSFER" and ev.to_station is not None:
                eff_station = ev.to_station
            elif ev.kind == "PROMOTION" and ev.to_rank:
                eff_rank = ev.to_rank
            elif ev.kind == "REVERSION" and ev.to_rank:
                eff_rank = ev.to_rank
        # If the officer has a future transfer that already mutated station_id in legacy data,
        # keep them at from_station prior to effective_start when no earlier effective transfer exists.
        if p.id not in events_by_pid and p.id in future_by_pid:
            fev = future_by_pid[p.id]
            if fev.from_station is not None and fev.to_station == p.station_id:
                eff_station = fev.from_station

        if eff_station not in st_set:
            continue
        is_aux = bool(p.is_auxiliary or eff_rank == "HG")
        if is_aux and not include_auxiliary:
            continue
        by_station[eff_station].append(
            EffectiveOfficer(
                id=p.id,
                station_id=eff_station,
                rank=eff_rank,
                belt_no=p.belt_no,
                label=p.label,
                name_en=p.name_en,
                gender=p.gender,
                cadre=p.cadre,
                is_auxiliary=is_aux,
                skills=frozenset(skills_map.get(p.id, ())),
            )
        )
    return by_station


async def compute_stations_availability(
    db: AsyncSession,
    station_ids: Sequence[int],
    interval_start: datetime,
    interval_end: datetime,
    *,
    include_unpublished_roster_id: Optional[int] = None,
) -> Dict[int, StationAvailability]:
    """Calculate distinct officer availability per station for [interval_start, interval_end)."""
    start_utc = as_utc(interval_start)
    end_utc = as_utc(interval_end)
    on_date = start_utc.astimezone(IST).date()
    end_date_ist = (end_utc - timedelta(microseconds=1)).astimezone(IST).date()

    eff_by_st = await resolve_effective_officers(db, station_ids, on_date, include_auxiliary=True)
    all_officers: List[EffectiveOfficer] = [o for lst in eff_by_st.values() for o in lst]
    all_pids = [o.id for o in all_officers]

    leave_all: Set[str] = set()
    training_all: Set[str] = set()
    rest_all: Set[str] = set()
    away_all: Set[str] = set()
    absent_all: Set[str] = set()
    emergency_all: Set[str] = set()
    deployed_all: Set[str] = set()

    if all_pids:
        # 1. StatusPeriods overlapping interval
        sp_rows = (
            await db.execute(
                select(StatusPeriod).where(
                    StatusPeriod.personnel_id.in_(all_pids),
                    StatusPeriod.cancelled.is_(False),
                    StatusPeriod.during_start < end_utc,
                    StatusPeriod.during_end > start_utc,
                )
            )
        ).scalars().all()
        for sp in sp_rows:
            if sp.status in LEAVE_STATUSES:
                leave_all.add(sp.personnel_id)
            elif sp.status in TRAINING_STATUSES:
                training_all.add(sp.personnel_id)
            elif sp.status in REST_STATUSES:
                rest_all.add(sp.personnel_id)
            elif sp.status in AWAY_STATUSES:
                away_all.add(sp.personnel_id)
            elif sp.status in ABSENT_STATUSES:
                absent_all.add(sp.personnel_id)

        # 2. Approved LeaveRequests overlapping IST date bounds
        lv_rows = (
            await db.execute(
                select(LeaveRequest.personnel_id).where(
                    LeaveRequest.personnel_id.in_(all_pids),
                    LeaveRequest.state == "APPROVED",
                    LeaveRequest.start_date <= end_date_ist,
                    LeaveRequest.end_date >= on_date,
                )
            )
        ).scalars().all()
        leave_all.update(lv_rows)

        # 3. Roll-call absences on date
        att_absent = (
            await db.execute(
                select(Attendance.personnel_id).where(
                    Attendance.personnel_id.in_(all_pids),
                    Attendance.on_date >= on_date,
                    Attendance.on_date <= end_date_ist,
                    Attendance.present.is_(False),
                )
            )
        ).scalars().all()
        absent_all.update(att_absent)

        # 4. Active emergency incident reservations
        inc_pids = (
            await db.execute(
                select(Incident.responder_id).where(
                    Incident.responder_id.in_(all_pids),
                    Incident.status.in_(ACTIVE_INCIDENT_STATUSES),
                    Incident.starts < end_utc,
                    Incident.ends > start_utc,
                )
            )
        ).scalars().all()
        emergency_all.update(pid for pid in inc_pids if pid)

        # 5. Published roster duties overlapping interval
        roster_filter = Roster.state == "PUBLISHED"
        if include_unpublished_roster_id is not None:
            roster_filter = (Roster.state == "PUBLISHED") | (Roster.id == include_unpublished_roster_id)
        asn_pids = (
            await db.execute(
                select(Assignment.personnel_id)
                .join(RosterSlot, RosterSlot.id == Assignment.slot_id)
                .join(Roster, Roster.id == RosterSlot.roster_id)
                .where(
                    Assignment.personnel_id.in_(all_pids),
                    Assignment.voided.is_(False),
                    roster_filter,
                    Assignment.during_start < end_utc,
                    Assignment.during_end > start_utc,
                )
            )
        ).scalars().all()
        deployed_all.update(asn_pids)

    results: Dict[int, StationAvailability] = {}
    for sid in station_ids:
        officers = eff_by_st.get(sid, [])
        reg = [o for o in officers if not o.is_auxiliary]
        aux = [o for o in officers if o.is_auxiliary]
        reg_ids = {o.id for o in reg}
        aux_ids = {o.id for o in aux}

        st_leave = reg_ids & leave_all
        st_training = reg_ids & training_all
        st_rest = reg_ids & rest_all
        st_away = reg_ids & away_all
        st_absent = reg_ids & absent_all
        st_emergency = reg_ids & emergency_all
        st_deployed = reg_ids & deployed_all

        # Distinct union ensures an officer with overlapping statuses is only subtracted once
        unavailable = (
            st_leave | st_training | st_rest | st_away | st_absent | st_emergency | st_deployed
        )
        st_available = reg_ids - unavailable

        by_rank: Dict[str, Dict[str, int]] = {}
        for r in REGULAR_RANKS:
            r_ids = {o.id for o in reg if o.rank == r}
            r_dep = r_ids & (st_deployed | st_emergency)
            r_avail = r_ids & st_available
            r_ood = r_ids & st_away
            by_rank[r] = {
                "actual": len(r_ids),
                "available": len(r_avail),
                "deployed": len(r_dep),
                "ood": len(r_ood),
            }

        results[sid] = StationAvailability(
            station_id=sid,
            interval_start=start_utc,
            interval_end=end_utc,
            active_regular_ids=reg_ids,
            auxiliary_ids=aux_ids,
            leave_ids=st_leave,
            training_ids=st_training,
            rest_ids=st_rest,
            away_ids=st_away,
            absent_ids=st_absent,
            emergency_ids=st_emergency,
            deployed_ids=st_deployed,
            available_ids=st_available,
            by_rank=by_rank,
            officers_by_id={o.id: o for o in officers},
        )
    return results


async def compute_station_availability(
    db: AsyncSession,
    station_id: int,
    interval_start: datetime,
    interval_end: datetime,
    *,
    include_unpublished_roster_id: Optional[int] = None,
) -> StationAvailability:
    res = await compute_stations_availability(
        db,
        [station_id],
        interval_start,
        interval_end,
        include_unpublished_roster_id=include_unpublished_roster_id,
    )
    return res[station_id]
