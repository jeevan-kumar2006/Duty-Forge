"""Deterministic rotation queue ordering and plain-language operational explanations.

Core Philosophy:
- Rotation determines whose turn it is.
- Availability determines whether they can serve.
- Workload determines the fairest eligible replacement when necessary.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Mapping, Sequence

from .types import Officer, RotationEntry, SlotSpec, StationSnapshot

_EPOCH = datetime(1970, 1, 1)


def _naive_dt(dt: datetime | None) -> datetime:
    if dt is None:
        return _EPOCH
    return dt.replace(tzinfo=None) if dt.tzinfo is not None else dt


def rotation_entry_map(
    snap: StationSnapshot,
    duty_code: str,
) -> dict[str, RotationEntry]:
    """Lookup persistent rotation queue entries for a given duty code."""
    raw = snap.rotation_queues.get(duty_code) or ()
    return {e.officer_id: e for e in raw}


def order_by_rotation(
    officers: Sequence[Officer],
    slot: SlotSpec,
    snap: StationSnapshot,
    state: Any | None = None,
) -> list[Officer]:
    """Order eligible officers deterministically by rotation turn, never randomness.

    Priority key:
    1. Fewer completed turns on this duty queue (or fewer 14d repeats if queue is empty)
    2. Earlier persistent queue position (for tie-breaking within same turn count)
    3. Longest time since last serving this duty (or never served)
    4. Lower recent workload (tie-break only)
    5. Belt number / officer ID (strict determinism)
    """
    qmap = rotation_entry_map(snap, slot.tpl_code)

    def _key(o: Officer) -> tuple[int, int, datetime, float, str, str]:
        entry = qmap.get(o.id)
        if entry is not None:
            turns = entry.completed_turns
            qpos = entry.queue_pos
            last_dt = _naive_dt(entry.last_served_at)
        else:
            turns = (
                int(state.repeats(o.id, slot.tpl_code))
                if state is not None and hasattr(state, "repeats")
                else int(o.history.repeats.get(slot.tpl_code, 0))
            )
            qpos = 0
            last_raw = (
                state.last_assigned_same_tpl(o.id, slot.tpl_code)
                if state is not None and hasattr(state, "last_assigned_same_tpl")
                else o.history.last_assigned_same_tpl.get(slot.tpl_code)
            )
            last_dt = _naive_dt(last_raw)
        wl = (
            float(state.su_28d(o.id))
            if state is not None and hasattr(state, "su_28d")
            else float(o.history.su_28d)
        )
        return (turns, qpos, last_dt, wl, o.belt_no, o.id)

    return sorted(officers, key=_key)


def order_replacements_by_workload(
    officers: Sequence[Officer],
    slot: SlotSpec,
    state: Any | None = None,
) -> list[Officer]:
    """Rank exceptional replacements by fairest recent workload, night balance, and rest."""
    def _key(o: Officer) -> tuple[float, int, int, str, str]:
        wl = (
            float(state.decayed_su(o.id))
            if state is not None and hasattr(state, "decayed_su")
            else float(o.history.decayed_su or o.history.su_28d)
        )
        nights = (
            int(state.nights_28d(o.id))
            if state is not None and hasattr(state, "nights_28d")
            else int(o.history.nights_28d)
        )
        repeats = (
            int(state.repeats(o.id, slot.tpl_code))
            if state is not None and hasattr(state, "repeats")
            else int(o.history.repeats.get(slot.tpl_code, 0))
        )
        return (wl, nights if slot.is_night else 0, repeats, o.belt_no, o.id)

    return sorted(officers, key=_key)


def operational_reason_label(
    *,
    source: str = "ENGINE",
    is_pinned: bool = False,
    disruption_kind: str | None = None,
) -> str:
    """Return concise plain-language operational justification (never jargon or 'stress')."""
    if is_pinned:
        return "Fixed specialist post"
    if disruption_kind == "LEAVE":
        return "Replacing approved leave"
    if disruption_kind == "ABSENCE":
        return "Replacing unscheduled absence"
    if disruption_kind == "WEEKLY_OFF":
        return "Weekly off relief rotation"
    if disruption_kind == "EMERGENCY":
        return "Emergency reinforcement"
    if disruption_kind == "OUT_OF_DISTRICT":
        return "Out-of-district coverage replacement"
    if source == "DOMINO":
        return "Minimal chain replacement"
    if source == "OVERRIDE":
        return "SHO authorized manual replacement"
    return "Regular rotation"
