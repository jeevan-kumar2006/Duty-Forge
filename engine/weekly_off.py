"""Capacity-aware weekly-off staggering engine (e.g., 5 requests across 2/day capacity -> 2+2+1)."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Mapping, Sequence

from .gates import check_gates
from .types import (
    Officer,
    SlotSpec,
    StationSnapshot,
    WeeklyOffDayPlan,
    WeeklyOffPlan,
)


def _rank_sort_key(o: Officer, overdue_map: Mapping[str, int]) -> tuple[int, int, float, str, str]:
    """Order weekly-off priority: most overdue / deferred first, then highest recent workload."""
    deferred = int(overdue_map.get(o.id, 0))
    due_flag = 1 if o.history.weekly_off_due or o.history.woffs_in_7d == 0 else 0
    return (-deferred, -due_flag, -float(o.history.su_28d), o.belt_no, o.id)


def plan_capacity_aware_weekly_offs(
    snap: StationSnapshot,
    requesting_officer_ids: Sequence[str],
    *,
    start_date: date,
    days: int = 7,
    target_rank: str | None = None,
    deferred_off_counts: Mapping[str, int] | None = None,
    min_reserve_floor: int = 0,
) -> WeeklyOffPlan:
    """Compute feasible staggered weekly-off schedule respecting mandatory staffing and rest.

    Example: 7 available PCs covering 5 mandatory PC posts -> relief capacity = 2/day.
    If 5 PCs request weekly off simultaneously, proposes 2+2+1 across Days 1, 2, and 3.
    """
    officer_by_id = {o.id: o for o in snap.officers}
    req_officers = [officer_by_id[oid] for oid in requesting_officer_ids if oid in officer_by_id]
    if not req_officers:
        return WeeklyOffPlan(
            ok=True,
            pattern="0",
            requested_count=0,
            granted_count=0,
            deferred_officer_ids=(),
            escalated_reasons=(),
            days=(),
            unsafe_blocked=False,
            summary="No weekly-off requests to schedule.",
        )

    overdue_map = dict(deferred_off_counts or {})
    pending = sorted(req_officers, key=lambda o: _rank_sort_key(o, overdue_map))
    rank_filter = target_rank or (pending[0].rank if len({o.rank for o in pending}) == 1 else None)

    # Group slots by date_iso
    slots_by_day: dict[str, list[SlotSpec]] = {}
    for s in snap.slots:
        d_iso = s.start.date().isoformat()
        slots_by_day.setdefault(d_iso, []).append(s)

    day_plans: list[WeeklyOffDayPlan] = []
    granted_ids: set[str] = set()
    escalations: list[str] = []
    unsafe_blocked = False

    for offset in range(max(1, days)):
        cur_d = start_date + timedelta(days=offset)
        d_iso = cur_d.isoformat()
        day_start = datetime.combine(cur_d, time.min, tzinfo=timezone.utc)
        day_end = datetime.combine(cur_d, time.max, tzinfo=timezone.utc)

        day_slots = slots_by_day.get(d_iso, [])
        if rank_filter:
            relevant_slots = [s for s in day_slots if rank_filter in s.allowed_ranks]
            pool_officers = [o for o in snap.officers if not o.aux and o.rank == rank_filter]
        else:
            relevant_slots = day_slots
            pool_officers = [o for o in snap.officers if not o.aux]

        # Count officers actually available on this day (no overlapping leave/OOD/training/absent/rest)
        avail_officers: list[Officer] = []
        for o in pool_officers:
            unavailable = any(sp.overlaps(day_start, day_end) for sp in o.statuses)
            if not unavailable:
                avail_officers.append(o)

        mandatory_required = len(relevant_slots)
        # If no slots exist on this date in snapshot, infer mandatory baseline from first active day
        if mandatory_required == 0 and slots_by_day:
            first_day_slots = next(iter(slots_by_day.values()))
            mandatory_required = len(
                [s for s in first_day_slots if not rank_filter or rank_filter in s.allowed_ranks]
            )

        raw_capacity = len(avail_officers) - mandatory_required - min_reserve_floor
        relief_capacity = max(0, raw_capacity)
        if raw_capacity < 0:
            unsafe_blocked = True
            escalations.append(
                f"{d_iso}: Only {len(avail_officers)} available for {mandatory_required} mandatory post(s) — zero relief capacity."
            )

        avail_ids = {o.id for o in avail_officers}
        todays_grants: list[Officer] = []
        for o in list(pending):
            if len(todays_grants) >= relief_capacity:
                break
            if o.id in avail_ids:
                todays_grants.append(o)
                granted_ids.add(o.id)
                pending.remove(o)

        remaining_slack = max(0, relief_capacity - len(todays_grants))
        note = (
            f"Granted {len(todays_grants)} off(s); {len(avail_officers) - len(todays_grants)} remain to cover {mandatory_required} mandatory post(s)."
            if todays_grants
            else (
                f"All {mandatory_required} mandatory post(s) protected; no relief capacity."
                if relief_capacity == 0
                else "All requested weekly offs already staggered on earlier days."
            )
        )
        day_plans.append(
            WeeklyOffDayPlan(
                date_iso=d_iso,
                eligible_pool=len(avail_officers),
                mandatory_required=mandatory_required,
                relief_capacity=relief_capacity,
                granted_officer_ids=tuple(o.id for o in todays_grants),
                granted_labels=tuple(f"{o.rank}-{o.belt_no} {o.name}".strip() for o in todays_grants),
                remaining_slack=remaining_slack,
                safe=raw_capacity >= 0,
                note=note,
            )
        )

    counts = [len(d.granted_officer_ids) for d in day_plans if len(d.granted_officer_ids) > 0]
    pattern = "+".join(str(c) for c in counts) if counts else "0"
    deferred_ids = tuple(o.id for o in pending)
    if deferred_ids:
        escalations.append(
            f"{len(deferred_ids)} weekly-off request(s) could not be safely granted within {days} days without breaching mandatory station coverage."
        )

    ok = len(deferred_ids) == 0 and not unsafe_blocked
    summary = (
        f"Staggered {len(granted_ids)}/{len(req_officers)} weekly offs as {pattern} across feasible days while protecting mandatory station coverage."
        if granted_ids
        else "No weekly offs could be safely granted without breaching minimum staffing."
    )
    return WeeklyOffPlan(
        ok=ok,
        pattern=pattern,
        requested_count=len(req_officers),
        granted_count=len(granted_ids),
        deferred_officer_ids=deferred_ids,
        escalated_reasons=tuple(escalations),
        days=tuple(day_plans),
        unsafe_blocked=unsafe_blocked,
        summary=summary,
    )
