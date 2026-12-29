"""72-h Leave Pre-Flight shockwave dry-run using integer bitsets (<20ms p95)."""

from __future__ import annotations

from datetime import timedelta
import time
from typing import Sequence

from .bitsets import BitsetIndex, build_bitset_index
from .domino import domino_preview
from .types import Cliff, NON_AVAILABLE_STATUSES, ShockReport, StationSnapshot, StatusDelta

_CRITICAL_LEVELS = frozenset({"CRITICAL_HANDOVER", "STATUTORY", "PAIRED", "PINNED"})


def shockwave(
    snap: StationSnapshot,
    hypothetical: Sequence[StatusDelta],
    horizon_hours: int | None = None,
    *,
    base_index: BitsetIndex | None = None,
) -> ShockReport:
    """Dry-run hypothetical status changes over the next 72h using bitset popcounts.

    Detects direct availability drops as well as delayed post-night rest cliffs.
    """
    t0 = time.perf_counter()
    cfg = snap.cfg
    horizon_h = (
        int(cfg.leave_preflight_horizon_h)
        if horizon_hours is None
        else int(horizon_hours)
    )
    horizon_end = snap.as_of + timedelta(hours=horizon_h)
    idx = base_index if base_index is not None else build_bitset_index(snap)

    # Precompute delta block mask per block in horizon
    delta_masks: dict[str, int] = {}
    delta_causes: dict[str, list[str]] = {}
    horizon_blocks = [
        b for b in idx.blocks if b.end > snap.as_of and b.start < horizon_end
    ]

    for blk in horizon_blocks:
        dmask = 0
        causes: list[str] = []
        for d in hypothetical:
            bit = idx.bit_for(d.officer_id)
            if not bit:
                continue
            blocked = False
            if d.status in NON_AVAILABLE_STATUSES and d.start < blk.end and d.end > blk.start:
                blocked = True
            elif d.out_station and d.end <= blk.start:
                buf_h = cfg.transit_buffer_hours(d.location)
                if (blk.start - d.end).total_seconds() / 3600.0 < buf_h - 1e-9:
                    blocked = True
            if blocked:
                dmask |= bit
                causes.append(f"{d.officer_id}:{d.status}")
        delta_masks[blk.id] = dmask
        delta_causes[blk.id] = causes

    cliffs: list[Cliff] = []
    per_block_slack: dict[str, dict[str, int]] = {}
    prev_night_tight = False

    # Pre-group required templates per block
    tpls_by_block: dict[str, list[tuple[str, int]]] = {}
    for (tpl_code, bid), req in idx.required_per_tpl_block.items():
        if req > 0:
            tpls_by_block.setdefault(bid, []).append((tpl_code, req))

    for blk in horizon_blocks:
        base_avail = idx.avail_per_block.get(blk.id, 0)
        dmask = delta_masks.get(blk.id, 0)
        new_avail = base_avail & ~dmask
        blk_slack_map: dict[str, int] = {}
        night_cliff_triggered = False

        for tpl_code, req in tpls_by_block.get(blk.id, ()):
            elig = idx.elig_per_tpl_block.get((tpl_code, blk.id), 0)
            base_free_n = (elig & base_avail).bit_count()
            new_free_n = (elig & new_avail).bit_count()
            # Post-night propagation: if the previous night block tightened to zero slack,
            # covering it pushes 1 officer into POST_NIGHT_REST on the following day block.
            propagated_penalty = (
                1 if (prev_night_tight and not blk.is_night and new_free_n > 0 and dmask != 0) else 0
            )
            eff_new_free = new_free_n - propagated_penalty
            base_slack = base_free_n - req
            new_slack = eff_new_free - req
            blk_slack_map[tpl_code] = new_slack

            crit = idx.tpl_criticality.get(tpl_code, "GENERAL")
            if new_slack < 0 and (crit in _CRITICAL_LEVELS or new_slack < base_slack):
                cause_bits = delta_causes.get(blk.id, [])
                cause = (
                    "post-night rest cascade"
                    if propagated_penalty and new_free_n >= req
                    else (", ".join(cause_bits) or "existing shortage")
                )
                cliffs.append(
                    Cliff(
                        block_id=blk.id,
                        tpl_code=tpl_code,
                        start=blk.start,
                        end=blk.end,
                        base_slack=base_slack,
                        new_slack=new_slack,
                        required=req,
                        eligible_free=eff_new_free,
                        criticality=crit,
                        cause=cause,
                    )
                )
                if blk.is_night and crit in ("CRITICAL_HANDOVER", "STATUTORY"):
                    night_cliff_triggered = True
            elif blk.is_night and crit in ("CRITICAL_HANDOVER", "STATUTORY") and new_slack == 0 and base_slack > 0:
                night_cliff_triggered = True

        per_block_slack[blk.id] = blk_slack_map
        prev_night_tight = night_cliff_triggered if blk.is_night else False

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 4)
    first_cliff = cliffs[0] if cliffs else None
    suggestions = domino_preview(cliffs)
    return ShockReport(
        ok=(len(cliffs) == 0),
        cliffs=tuple(cliffs),
        first_cliff=first_cliff,
        horizon_hours=horizon_h,
        elapsed_ms=elapsed_ms,
        suggestions=suggestions,
        per_block_slack=per_block_slack,
    )
