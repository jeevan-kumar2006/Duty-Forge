"""Bilingual Page 6 (ಬಲಾಬಲ) board builder with conservation Δ and drift flags."""
from __future__ import annotations

from datetime import date, datetime, time, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from engine import REGULAR_RANKS, bucket_for_status

from ..models.dynamic import (
    Assignment,
    Attendance,
    DayStatus,
    DriftFlag,
    Roster,
    RosterSlot,
    StatusPeriod,
)
from ..models.static import (
    CaseHeadCount,
    ContinuityPin,
    DutyTemplate,
    Personnel,
    Station,
    StationCharge,
    StationSanction,
)


from .availability import compute_station_availability, ist_day_bounds_utc


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


async def build_station_board(
    db: AsyncSession,
    station_id: int,
    on_date: date,
) -> Dict[str, Any]:
    """Return bilingual station board mirroring PESITM-ps1.pdf Page 6."""
    st_res = await db.execute(select(Station).where(Station.id == station_id))
    station = st_res.scalar_one_or_none()
    if station is None:
        raise ValueError(f"Station {station_id} not found")

    # Sanctioned strength (HG excluded)
    sanc_res = await db.execute(select(StationSanction).where(StationSanction.station_id == station_id))
    sanctioned = {r: 0 for r in REGULAR_RANKS}
    for s in sanc_res.scalars().all():
        sanctioned[s.rank] = int(s.sanctioned)

    # Personnel
    p_res = await db.execute(
        select(Personnel).where(Personnel.station_id == station_id, Personnel.active.is_(True))
    )
    all_people = list(p_res.scalars().all())
    regular = [p for p in all_people if not p.is_auxiliary and p.rank != "HG"]
    aux_hg = [p for p in all_people if p.is_auxiliary or p.rank == "HG"]
    people_by_id = {p.id: p for p in all_people}

    actual = {r: 0 for r in REGULAR_RANKS}
    for p in regular:
        actual[p.rank] = actual.get(p.rank, 0) + 1
    vacant = {r: sanctioned.get(r, 0) - actual.get(r, 0) for r in REGULAR_RANKS}

    # Case heads
    case_res = await db.execute(
        select(CaseHeadCount).where(
            CaseHeadCount.station_id == station_id,
            CaseHeadCount.on_date == on_date,
        )
    )
    cases = {"FIR": 0, "UDR": 0, "KP_ACT": 0, "DP": 0, "FA": 0}
    for c in case_res.scalars().all():
        cases[c.head] = int(c.n)

    # Supervision / Station charge
    ch_res = await db.execute(
        select(StationCharge).where(StationCharge.station_id == station_id).order_by(StationCharge.during_start.desc())
    )
    supervision: Dict[str, Any] = {"pi": None, "acting_psi": None, "note": None}
    for p in regular:
        if p.rank == "PI":
            supervision["pi"] = {"id": p.id, "label": p.label, "name_en": p.name_en, "name_kn": p.name_kn}
    for ch in ch_res.scalars().all():
        p = people_by_id.get(ch.personnel_id)
        if p and ch.acting:
            supervision["acting_psi"] = {
                "id": p.id,
                "label": p.label,
                "name_en": p.name_en,
                "name_kn": p.name_kn,
                "note": ch.note,
            }
            supervision["note"] = ch.note
            break

    # Pinned posts
    pin_res = await db.execute(select(ContinuityPin).where(ContinuityPin.station_id == station_id))
    pins_by_post: Dict[str, List[Dict[str, Any]]] = {}
    for pin in pin_res.scalars().all():
        p = people_by_id.get(pin.personnel_id)
        if p:
            pins_by_post.setdefault(pin.post_code, []).append(
                {"id": p.id, "label": p.label, "belt_no": p.belt_no, "rank": p.rank, "role": pin.role}
            )

    # Statuses overlapping on_date
    day_start = datetime.combine(on_date, time.min, tzinfo=timezone.utc)
    day_end = datetime.combine(on_date, time.max, tzinfo=timezone.utc)
    p_ids = [p.id for p in all_people]
    status_by_pid: Dict[str, StatusPeriod] = {}
    if p_ids:
        sp_res = await db.execute(
            select(StatusPeriod).where(
                StatusPeriod.personnel_id.in_(p_ids),
                StatusPeriod.cancelled.is_(False),
                StatusPeriod.during_start <= day_end,
                StatusPeriod.during_end >= day_start,
            )
        )
        for sp in sp_res.scalars().all():
            status_by_pid[sp.personnel_id] = sp

    # Published assignments overlapping on_date
    tpl_res = await db.execute(
        select(DutyTemplate).where(
            (DutyTemplate.station_id == station_id) | (DutyTemplate.station_id.is_(None))
        )
    )
    tpl_by_id = {t.id: t for t in tpl_res.scalars().all()}
    assign_by_pid: Dict[str, List[Dict[str, Any]]] = {}
    if p_ids:
        as_res = await db.execute(
            select(Assignment, RosterSlot, Roster)
            .join(RosterSlot, RosterSlot.id == Assignment.slot_id)
            .join(Roster, Roster.id == RosterSlot.roster_id)
            .where(
                Roster.station_id == station_id,
                Roster.state == "PUBLISHED",
                Assignment.voided.is_(False),
                Assignment.during_start <= day_end,
                Assignment.during_end >= day_start,
            )
        )
        for a, rs, _r in as_res.all():
            tpl = tpl_by_id.get(rs.template_id)
            assign_by_pid.setdefault(a.personnel_id, []).append(
                {
                    "assignment_id": a.id,
                    "slot_key": rs.slot_key,
                    "tpl_code": tpl.code if tpl else "DUTY",
                    "tpl_name_en": tpl.name_en if tpl else "Duty",
                    "tpl_name_kn": tpl.name_kn if tpl else None,
                    "is_night": bool(tpl.is_night) if tpl else False,
                    "member_role": a.member_role,
                    "dual_charge": a.dual_charge,
                }
            )

    # Attendance / rollcall pool
    rc_res = await db.execute(
        select(Attendance).where(
            Attendance.on_date == on_date,
            Attendance.personnel_id.in_(p_ids) if p_ids else False,
        )
    )
    attendance_map = {att.personnel_id: att for att in rc_res.scalars().all()}

    # Build board buckets
    leave_buckets: Dict[str, List[Dict[str, Any]]] = {
        "W_OFF": [],
        "CL": [],
        "EL": [],
        "C_OFF": [],
        "COM_LEAVE": [],
        "ABSENT": [],
    }
    away_list: List[Dict[str, Any]] = []
    night_duty: List[Dict[str, Any]] = []
    day_duty: List[Dict[str, Any]] = []
    rollcall_pool: List[Dict[str, Any]] = []
    ood_by_rank = {r: 0 for r in REGULAR_RANKS}
    present_by_rank = {r: 0 for r in REGULAR_RANKS}
    bucket_counts = {"ACTIVE": 0, "REST": 0, "LEAVE_WOFF": 0, "ABSENT": 0, "AWAY": 0, "RESERVE": 0}

    def chip(p: Personnel, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        d = {
            "id": p.id,
            "belt_no": p.belt_no,
            "rank": p.rank,
            "gender": p.gender,
            "cadre": p.cadre,
            "label": p.label,
            "name_en": p.name_en,
            "name_kn": p.name_kn,
            "is_auxiliary": bool(p.is_auxiliary or p.rank == "HG"),
        }
        if extra:
            d.update(extra)
        return d

    for p in regular:
        sp = status_by_pid.get(p.id)
        asns = assign_by_pid.get(p.id, [])
        att = attendance_map.get(p.id)
        if sp:
            b = bucket_for_status(sp.status)
            bucket_counts[b] = bucket_counts.get(b, 0) + 1
            if sp.status in leave_buckets:
                leave_buckets[sp.status].append(chip(p, {"status": sp.status, "location": sp.location}))
            elif sp.status in {"TRAINING", "OOD", "OUT_OF_DISTRICT", "SPL_DUTY", "POST_NIGHT_REST", "DUE_FROM_LEAVE"}:
                away_list.append(
                    chip(p, {"status": sp.status, "location": sp.location, "out_station": sp.out_station})
                )
                if sp.status in {"OOD", "OUT_OF_DISTRICT"}:
                    ood_by_rank[p.rank] = ood_by_rank.get(p.rank, 0) + 1
            if sp.status not in {"OOD", "OUT_OF_DISTRICT", "ABSENT", "W_OFF", "CL", "EL", "C_OFF", "COM_LEAVE", "TRAINING", "SPL_DUTY"}:
                present_by_rank[p.rank] = present_by_rank.get(p.rank, 0) + 1
        elif asns:
            bucket_counts["ACTIVE"] = bucket_counts.get("ACTIVE", 0) + 1
            present_by_rank[p.rank] = present_by_rank.get(p.rank, 0) + 1
            for a_info in asns:
                if a_info["is_night"]:
                    night_duty.append(chip(p, a_info))
                else:
                    day_duty.append(chip(p, a_info))
        else:
            bucket_counts["RESERVE"] = bucket_counts.get("RESERVE", 0) + 1
            present_by_rank[p.rank] = present_by_rank.get(p.rank, 0) + 1

        if att and att.present:
            rollcall_pool.append(chip(p, {"reported_from": att.reported_from}))
        elif not att and (not sp or sp.status == "DUE_FROM_LEAVE") and not any(a["is_night"] for a in asns):
            rollcall_pool.append(chip(p))

    # Open drift flags for this station
    dr_res = await db.execute(
        select(DriftFlag).where(DriftFlag.station_id == station_id).order_by(DriftFlag.code.asc(), DriftFlag.id.asc())
    )
    drifts_all = list(dr_res.scalars().all())
    open_drifts = [
        {
            "id": d.id,
            "code": d.code,
            "kind": d.kind,
            "personnel_id": d.personnel_id,
            "detail": d.detail,
            "resolved": d.resolved_by is not None,
            "resolution_note": d.resolution_note,
        }
        for d in drifts_all
    ]
    unresolved_count = sum(1 for d in drifts_all if d.resolved_by is None)

    total_actual = len(regular)
    total_bucketed = sum(bucket_counts.values())
    delta = total_actual - total_bucketed
    # Unresolved drift flags keep the twin banner red and block publish
    if unresolved_count > 0 and delta == 0:
        effective_delta = unresolved_count
    else:
        effective_delta = delta

    win_start, win_end = ist_day_bounds_utc(on_date)
    avail = await compute_station_availability(db, station_id, win_start, win_end)

    return {
        "station": {
            "id": station.id,
            "code": station.code,
            "name_en": station.name_en,
            "name_kn": station.name_kn,
            "rule_config_version": station.rule_config_version,
        },
        "on_date": on_date.isoformat(),
        "ranks": list(REGULAR_RANKS),
        "strength": {
            "sanctioned": sanctioned,
            "actual": actual,
            "ood": ood_by_rank,
            "vacant": vacant,
            "present": present_by_rank,
            "available": {r: avail.by_rank[r]["available"] for r in REGULAR_RANKS},
            "deployed": {r: avail.by_rank[r]["deployed"] for r in REGULAR_RANKS},
        },
        "cases": cases,
        "supervision": supervision,
        "pinned_posts": pins_by_post,
        "rollcall_pool": rollcall_pool,
        "leave": leave_buckets,
        "away_and_night_status": away_list,
        "night_duty": night_duty,
        "day_duty": day_duty,
        "auxiliary_hg": [chip(p) for p in aux_hg],
        "buckets": bucket_counts,
        "conservation": {
            "actual_total": total_actual,
            "bucketed_total": total_bucketed,
            "delta": delta,
            "unresolved_drifts": unresolved_count,
            "publish_blocked": unresolved_count > 0 or delta != 0,
            "effective_delta": effective_delta,
        },
        "drifts": open_drifts,
    }
