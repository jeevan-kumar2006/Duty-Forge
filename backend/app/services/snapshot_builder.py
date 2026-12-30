"""SnapshotBuilder: translates DB rows into pure engine.StationSnapshot."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from engine import (
    Block,
    CompositionMember,
    HistoryFeatures,
    Officer,
    RotationEntry,
    RuleConfig,
    SlotSpec,
    StationSnapshot,
    StatusSpan,
    compute_snapshot_hash,
    dow_tag,
    scale_court_headcount,
)

from ..models.dynamic import (
    Assignment,
    Attendance,
    CoffCredit,
    DutyRequirement,
    Roster,
    RosterSlot,
    RotationQueueState,
    StatusPeriod,
    StrainLedger,
)
from ..models.static import ContinuityPin, DutyTemplate, Personnel, PersonnelSkill, Station
from .availability import IST, resolve_effective_officers


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_hhmm(val: str) -> time:
    hh, mm = val.split(":", 1)
    return time(int(hh), int(mm))


def _block_times(on_date: date, start_str: str, end_str: str) -> Tuple[datetime, datetime, bool]:
    """Interpret shift times in IST (Asia/Kolkata) and store/return UTC datetimes."""
    st_t = _parse_hhmm(start_str)
    en_t = _parse_hhmm(end_str)
    start_ist = datetime.combine(on_date, st_t, tzinfo=IST)
    is_night = en_t <= st_t
    end_date = on_date + timedelta(days=1) if is_night else on_date
    end_ist = datetime.combine(end_date, en_t, tzinfo=IST)
    return start_ist.astimezone(timezone.utc), end_ist.astimezone(timezone.utc), is_night


def _build_composition(raw: Any) -> Optional[Tuple[CompositionMember, ...]]:
    if not raw:
        return None
    members_raw = raw.get("members", raw) if isinstance(raw, dict) else raw
    if not isinstance(members_raw, list) or not members_raw:
        return None
    out: List[CompositionMember] = []
    for m in members_raw:
        out.append(
            CompositionMember(
                role=str(m.get("role", "LEAD")),
                ranks=frozenset(m.get("ranks", ())),
                aux=bool(m.get("aux", False)),
                skill_req=frozenset(m.get("skills", m.get("skill_req", ()))),
            )
        )
    return tuple(out)


async def build_station_snapshot(
    db: AsyncSession,
    station_id: int,
    start_date: date,
    end_date: date,
    *,
    as_of: Optional[datetime] = None,
    holidays: Optional[Sequence[date]] = None,
    extra_statuses: Optional[Dict[str, List[StatusSpan]]] = None,
    include_templates: Optional[Sequence[str]] = None,
    rule_overrides: Optional[Dict[str, Any]] = None,
    template_headcount_overrides: Optional[Dict[str, int]] = None,
    excluded_officer_ids: Optional[Sequence[str]] = None,
) -> StationSnapshot:
    """Load station state from DB and construct an immutable StationSnapshot."""
    st_res = await db.execute(select(Station).where(Station.id == station_id))
    station = st_res.scalar_one_or_none()
    if station is None:
        raise ValueError(f"Station {station_id} not found")

    merged_rule_dict = dict(station.rule_config_json or {})
    if rule_overrides:
        for k, v in rule_overrides.items():
            if v is not None:
                if k == "weights" and isinstance(v, dict):
                    merged_rule_dict["weights"] = {**(merged_rule_dict.get("weights") or {}), **v}
                elif k == "court_scaling" and isinstance(v, dict):
                    merged_rule_dict["court_scaling"] = {**(merged_rule_dict.get("court_scaling") or {}), **v}
                else:
                    merged_rule_dict[k] = v
    cfg = RuleConfig.from_dict(merged_rule_dict, version=station.rule_config_version or 1)
    holiday_set: Set[str] = {d.isoformat() for d in (holidays or ())}
    as_of_dt = _as_utc(as_of) if as_of else datetime.combine(start_date, time(8, 0), tzinfo=timezone.utc)

    # Personnel + skills (honoring effective-dated transfers & promotions on start_date)
    eff_by_st = await resolve_effective_officers(db, [station_id], start_date, include_auxiliary=True)
    eff_officers = eff_by_st.get(station_id, [])
    eff_map = {o.id: o for o in eff_officers}
    p_ids = list(eff_map.keys())
    people = (
        list((await db.execute(select(Personnel).where(Personnel.id.in_(p_ids)))).scalars().all())
        if p_ids
        else []
    )

    skills_map: Dict[str, Set[str]] = {pid: set(eff_map[pid].skills) for pid in p_ids}

    # Continuity pins
    pins_map: Dict[str, Dict[str, str]] = {pid: {} for pid in p_ids}
    pin_ord_map: Dict[str, Dict[str, int]] = {pid: {} for pid in p_ids}
    pin_res = await db.execute(select(ContinuityPin).where(ContinuityPin.station_id == station_id))
    for pin in pin_res.scalars().all():
        pins_map.setdefault(pin.personnel_id, {})[pin.post_code] = pin.role
        pin_ord_map.setdefault(pin.personnel_id, {})[pin.post_code] = int(pin.ord or 1)

    # Status spans overlapping [start_date - 2d, end_date + 2d]
    win_start = datetime.combine(start_date - timedelta(days=2), time.min, tzinfo=timezone.utc)
    win_end = datetime.combine(end_date + timedelta(days=2), time.max, tzinfo=timezone.utc)
    status_map: Dict[str, List[StatusSpan]] = {pid: [] for pid in p_ids}
    if p_ids:
        sp_res = await db.execute(
            select(StatusPeriod).where(
                StatusPeriod.personnel_id.in_(p_ids),
                StatusPeriod.cancelled.is_(False),
                StatusPeriod.during_start < win_end,
                StatusPeriod.during_end > win_start,
            )
        )
        for sp in sp_res.scalars().all():
            status_map.setdefault(sp.personnel_id, []).append(
                StatusSpan(
                    status=sp.status,
                    start=_as_utc(sp.during_start),
                    end=_as_utc(sp.during_end),
                    out_station=bool(sp.out_station),
                    location=sp.location or "",
                    reason=sp.reason or "",
                )
            )
    if extra_statuses:
        for pid, spans in extra_statuses.items():
            status_map.setdefault(pid, []).extend(spans)
    if excluded_officer_ids:
        ex_start = datetime.combine(start_date, time.min, tzinfo=timezone.utc)
        ex_end = datetime.combine(end_date, time.max, tzinfo=timezone.utc)
        for ex_pid in excluded_officer_ids:
            status_map.setdefault(str(ex_pid), []).append(
                StatusSpan(
                    status="OOD",
                    start=ex_start,
                    end=ex_end,
                    out_station=False,
                    location="Excluded by SHO for this roster run",
                    reason="Excluded in Roster Generation Studio",
                )
            )

    # Strain & history features (28d window prior to start_date)
    hist_28_start = start_date - timedelta(days=cfg.fairness_window_days)
    hist_14_start = start_date - timedelta(days=cfg.repeat_window_days)
    su_28_map: Dict[str, float] = {pid: 0.0 for pid in p_ids}
    decayed_map: Dict[str, float] = {pid: 0.0 for pid in p_ids}
    nights_28_map: Dict[str, int] = {pid: 0 for pid in p_ids}
    nights_7_map: Dict[str, int] = {pid: 0 for pid in p_ids}
    if p_ids:
        sl_res = await db.execute(
            select(StrainLedger).where(
                StrainLedger.personnel_id.in_(p_ids),
                StrainLedger.on_date >= hist_28_start,
                StrainLedger.on_date < start_date,
            )
        )
        for sl in sl_res.scalars().all():
            su_28_map[sl.personnel_id] = su_28_map.get(sl.personnel_id, 0.0) + float(sl.su or 0)
            decayed_map[sl.personnel_id] = float(sl.decayed or decayed_map.get(sl.personnel_id, 0.0))
            nights_28_map[sl.personnel_id] = nights_28_map.get(sl.personnel_id, 0) + int(sl.nights or 0)
            if sl.on_date >= start_date - timedelta(days=7):
                nights_7_map[sl.personnel_id] = nights_7_map.get(sl.personnel_id, 0) + int(sl.nights or 0)

    # C-OFF escrow
    coff_count: Dict[str, int] = {pid: 0 for pid in p_ids}
    coff_expiry: Dict[str, Optional[datetime]] = {pid: None for pid in p_ids}
    if p_ids:
        cf_res = await db.execute(
            select(CoffCredit).where(
                CoffCredit.personnel_id.in_(p_ids),
                CoffCredit.state == "ESCROW",
            )
        )
        for cf in cf_res.scalars().all():
            coff_count[cf.personnel_id] = coff_count.get(cf.personnel_id, 0) + 1
            exp_dt = datetime.combine(cf.expires_on, time.max, tzinfo=timezone.utc)
            prev = coff_expiry.get(cf.personnel_id)
            if prev is None or exp_dt < prev:
                coff_expiry[cf.personnel_id] = exp_dt

    # Recent assignment repeats & last shift/night end
    repeats_map: Dict[str, Dict[str, int]] = {pid: {} for pid in p_ids}
    last_tpl_map: Dict[str, Dict[str, datetime]] = {pid: {} for pid in p_ids}
    last_shift_end: Dict[str, Optional[datetime]] = {pid: None for pid in p_ids}
    last_night_end: Dict[str, Optional[datetime]] = {pid: None for pid in p_ids}
    tpl_all_res = await db.execute(
        select(DutyTemplate).where(
            (DutyTemplate.station_id == station_id) | (DutyTemplate.station_id.is_(None))
        )
    )
    tpls_by_id = {t.id: t for t in tpl_all_res.scalars().all()}
    if p_ids:
        as_res = await db.execute(
            select(Assignment, RosterSlot)
            .join(RosterSlot, RosterSlot.id == Assignment.slot_id)
            .join(Roster, Roster.id == RosterSlot.roster_id)
            .where(
                Assignment.personnel_id.in_(p_ids),
                Assignment.voided.is_(False),
                Roster.state == "PUBLISHED",
                Assignment.during_end >= datetime.combine(hist_14_start, time.min, tzinfo=timezone.utc),
                Assignment.during_start < datetime.combine(start_date, time.min, tzinfo=timezone.utc),
            )
        )
        for a, rs in as_res.all():
            tpl = tpls_by_id.get(rs.template_id)
            end_utc = _as_utc(a.during_end)
            st_utc = _as_utc(a.during_start)
            if last_shift_end.get(a.personnel_id) is None or end_utc > last_shift_end[a.personnel_id]:  # type: ignore[operator]
                last_shift_end[a.personnel_id] = end_utc
            if tpl:
                if tpl.is_night and (
                    last_night_end.get(a.personnel_id) is None
                    or end_utc > last_night_end[a.personnel_id]  # type: ignore[operator]
                ):
                    last_night_end[a.personnel_id] = end_utc
                rep = repeats_map.setdefault(a.personnel_id, {})
                rep[tpl.code] = rep.get(tpl.code, 0) + 1
                lt = last_tpl_map.setdefault(a.personnel_id, {})
                if tpl.code not in lt or st_utc > lt[tpl.code]:
                    lt[tpl.code] = st_utc

    # Roll-call IDs for start_date (if recorded)
    rc_res = await db.execute(
        select(Attendance.personnel_id).where(
            Attendance.on_date == start_date,
            Attendance.present.is_(True),
            Attendance.personnel_id.in_(p_ids) if p_ids else False,
        )
    )
    rc_ids = set(rc_res.scalars().all())
    rollcall_ids = frozenset(rc_ids) if rc_ids else None

    officers: List[Officer] = []
    for p in sorted(people, key=lambda x: (eff_map[x.id].rank, x.belt_no, x.id)):
        eff = eff_map[p.id]
        service_yrs = max(0.0, (start_date - p.doj).days / 365.25)
        officers.append(
            Officer(
                id=p.id,
                rank=eff.rank,
                gender=p.gender,
                cadre=p.cadre,
                aux=eff.is_auxiliary,
                skills=frozenset(skills_map.get(p.id, ())),
                service_yrs=round(service_yrs, 2),
                pins=pins_map.get(p.id, {}),
                pin_order=pin_ord_map.get(p.id, {}),
                history=HistoryFeatures(
                    su_28d=round(su_28_map.get(p.id, 0.0), 2),
                    decayed_su=round(decayed_map.get(p.id, su_28_map.get(p.id, 0.0)), 2),
                    nights_28d=nights_28_map.get(p.id, 0),
                    last_shift_end=last_shift_end.get(p.id),
                    last_night_end=last_night_end.get(p.id),
                    consec_nights=0,
                    nights_7d=nights_7_map.get(p.id, 0),
                    repeats=repeats_map.get(p.id, {}),
                    override_burden=0.0,  # Radar ONLY, never passed into engine score
                    coff_escrow=coff_count.get(p.id, 0),
                    coff_earliest_expiry=coff_expiry.get(p.id),
                    last_assigned_same_tpl=last_tpl_map.get(p.id, {}),
                ),
                statuses=tuple(status_map.get(p.id, ())),
                belt_no=p.belt_no,
                name=p.label,
                station_id=station_id,
            )
        )

    # Blocks
    blocks: List[Block] = []
    cur = start_date
    while cur <= end_date:
        is_hol = cur.isoformat() in holiday_set
        dtag = dow_tag(cur, holiday_set)
        for code, s_str, e_str in cfg.shift_blocks:
            b_start, b_end, is_night = _block_times(cur, s_str, e_str)
            bid = f"{cur.isoformat()}_{code}"
            blocks.append(
                Block(
                    id=bid,
                    code=code,
                    start=b_start,
                    end=b_end,
                    is_night=is_night,
                    date_iso=cur.isoformat(),
                    is_holiday=is_hol,
                    dow_tag=dtag,
                )
            )
        cur += timedelta(days=1)

    # Duty requirements -> SlotSpec list (excluding cancelled requirements)
    req_res = await db.execute(
        select(DutyRequirement).where(
            DutyRequirement.station_id == station_id,
            DutyRequirement.cancelled.is_(False),
            DutyRequirement.start_date <= end_date,
            DutyRequirement.end_date >= start_date,
        )
    )
    reqs = list(req_res.scalars().all())
    tpl_filter = set(include_templates) if include_templates else None

    slots: List[SlotSpec] = []
    seen_slot_ids: Set[str] = set()
    for req in reqs:
        tpl = tpls_by_id.get(req.template_id)
        if tpl is None:
            continue
        if tpl_filter is not None and tpl.code not in tpl_filter:
            continue
        req_dow = set(req.dow if isinstance(req.dow, list) else [0, 1, 2, 3, 4, 5, 6])
        req_holidays = holiday_set | {str(h) for h in (req.holidays or ())}
        default_ranks = frozenset(tpl.allowed_ranks or ("PC", "HC"))
        per_seat_ranks: Optional[List[frozenset[str]]] = None
        if isinstance(req.rank_mix, dict) and req.rank_mix:
            expanded: List[frozenset[str]] = []
            for rk, cnt in req.rank_mix.items():
                n_rk = max(0, int(cnt or 0))
                for _ in range(n_rk):
                    expanded.append(frozenset((str(rk).upper(),)))
            per_seat_ranks = expanded
            allowed_ranks = frozenset(str(k).upper() for k in req.rank_mix.keys()) or default_ranks
        elif isinstance(req.rank_mix, list) and req.rank_mix and isinstance(req.rank_mix[0], dict):
            expanded = []
            keys: Set[str] = set()
            for item in req.rank_mix:
                rk = str(item.get("rank", "")).upper()
                n_rk = max(0, int(item.get("count", 1) or 0))
                if rk:
                    keys.add(rk)
                    for _ in range(n_rk):
                        expanded.append(frozenset((rk,)))
            per_seat_ranks = expanded
            allowed_ranks = frozenset(keys) or default_ranks
        else:
            allowed_ranks = frozenset(req.rank_mix or tpl.allowed_ranks or ("PC", "HC"))
        skill_req = frozenset(req.skill_overrides if req.skill_overrides is not None else (tpl.skill_req or ()))
        cur = max(start_date, req.start_date)
        last = min(end_date, req.end_date)
        while cur <= last:
            if cur.weekday() in req_dow:
                is_hol = cur.isoformat() in req_holidays
                headcount = max(int(req.headcount), len(per_seat_ranks)) if per_seat_ranks else int(req.headcount)
                if template_headcount_overrides and tpl.code in template_headcount_overrides:
                    headcount = max(0, int(template_headcount_overrides[tpl.code]))
                if tpl.court_scaling:
                    headcount = scale_court_headcount(headcount, cur, cfg, is_holiday=is_hol)
                if headcount > 0:
                    s_str = tpl.start_t.strftime("%H:%M")
                    e_str = tpl.end_t.strftime("%H:%M")
                    s_start, s_end, tpl_night = _block_times(cur, s_str, e_str)
                    is_night = bool(tpl.is_night or tpl_night)
                    block_code = "NIGHT" if is_night else "DAY"
                    bid = f"{cur.isoformat()}_{block_code}"
                    comp = _build_composition(tpl.composition)
                    if comp is None and tpl.code in cfg.composition:
                        comp = cfg.composition[tpl.code]
                    for ix in range(headcount):
                        slot_id = f"{cur.isoformat()}:{tpl.code}:{req.id}:{ix}"
                        if slot_id in seen_slot_ids:
                            raise ValueError(f"Duplicate slot key generated: '{slot_id}'")
                        seen_slot_ids.add(slot_id)
                        seat_allowed_ranks = (
                            per_seat_ranks[ix]
                            if (per_seat_ranks and ix < len(per_seat_ranks))
                            else allowed_ranks
                        )
                        slots.append(
                            SlotSpec(
                                id=slot_id,
                                tpl_code=tpl.code,
                                start=s_start,
                                end=s_end,
                                is_night=is_night,
                                criticality=tpl.criticality,
                                strain_su=float(tpl.strain_su),
                                allowed_ranks=seat_allowed_ranks,
                                skill_req=skill_req,
                                preferred_skills=skill_req,
                                gender_req=tpl.gender_req,
                                min_service_yrs=float(tpl.min_service_yrs or 0),
                                composition=comp,
                                handover_chain=tpl.handover_chain,
                                priority=int(req.priority or tpl.priority or 50),
                                category=tpl.category,
                                court_scaling=bool(tpl.court_scaling),
                                is_holiday=is_hol,
                                block_id=bid,
                                post_code=tpl.code,
                                slot_index=ix,
                                requirement_id=req.id,
                                location=req.location,
                            )
                        )
            cur += timedelta(days=1)

    # Persistent rotation queues per duty_code for this station
    rq_rows = (
        await db.execute(
            select(RotationQueueState)
            .where(RotationQueueState.station_id == station_id)
            .order_by(RotationQueueState.completed_turns.asc(), RotationQueueState.queue_pos.asc())
        )
    ).scalars().all()
    rot_queues: Dict[str, List[RotationEntry]] = {}
    for rq in rq_rows:
        rot_queues.setdefault(rq.duty_code, []).append(
            RotationEntry(
                officer_id=rq.personnel_id,
                duty_code=rq.duty_code,
                rank=rq.rank,
                queue_pos=int(rq.queue_pos or 0),
                completed_turns=int(rq.completed_turns or 0),
                skipped_turns=int(rq.skipped_turns or 0),
                deferred_offs=int(rq.deferred_offs or 0),
                last_served_at=_as_utc(rq.last_served_at) if rq.last_served_at else None,
            )
        )
    frozen_rot = {k: tuple(v) for k, v in rot_queues.items()}

    base_snap = StationSnapshot(
        station_id=station_id,
        blocks=tuple(blocks),
        officers=tuple(officers),
        slots=tuple(slots),
        cfg=cfg,
        as_of=as_of_dt,
        rule_config_version=station.rule_config_version or 1,
        rollcall_ids=rollcall_ids,
        holidays=frozenset(holiday_set),
        station_name=station.name_en,
        rotation_queues=frozen_rot,
    )
    snap_hash = compute_snapshot_hash(base_snap)
    return StationSnapshot(
        station_id=base_snap.station_id,
        blocks=base_snap.blocks,
        officers=base_snap.officers,
        slots=base_snap.slots,
        cfg=base_snap.cfg,
        as_of=base_snap.as_of,
        rule_config_version=base_snap.rule_config_version,
        snapshot_hash=snap_hash,
        rollcall_ids=base_snap.rollcall_ids,
        holidays=base_snap.holidays,
        station_name=base_snap.station_name,
        rotation_queues=frozen_rot,
    )
