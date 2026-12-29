"""District Safe-Harvest bandobast planner with Survival Skeleton hard lock (§4.11)."""

from __future__ import annotations

from datetime import timedelta
import time
from typing import Any, Mapping, Sequence

from .bitsets import BitsetIndex, build_bitset_index
from .types import (
    HarvestDraw,
    HarvestEvent,
    HarvestPlan,
    HarvestStationSlack,
    StationSnapshot,
)


def _station_window_state(
    snap: StationSnapshot,
    event: HarvestEvent,
    idx: BitsetIndex,
) -> dict[str, Any]:
    cfg = snap.cfg
    transit_h = (
        int(event.transit_hours)
        if event.transit_hours is not None
        else cfg.transit_buffer_hours(event.location)
    )
    win_start = event.start - timedelta(hours=transit_h)
    win_end = event.end + timedelta(hours=transit_h)
    win_blocks = [b for b in idx.blocks if b.start < win_end and b.end > win_start]

    # Free regular officers available across ALL blocks of W (excluding pinned anchors if protected)
    if win_blocks:
        free_mask = idx.non_aux_mask
        for blk in win_blocks:
            free_mask &= idx.avail_per_block.get(blk.id, 0)
    else:
        free_mask = idx.non_aux_mask

    if cfg.harvest_protect_pins:
        free_mask &= ~idx.anchor_mask

    # Worst-case Survival Skeleton requirement across blocks in W
    max_skeleton_need = 0
    skeleton_detail: dict[str, int] = {}
    for blk in win_blocks:
        blk_need = 0
        for tpl in cfg.survival_skeleton:
            req = idx.required_per_tpl_block.get((tpl, blk.id), 0)
            blk_need += req
        skeleton_detail[blk.id] = blk_need
        if blk_need > max_skeleton_need:
            max_skeleton_need = blk_need

    floor = int(cfg.min_general_floor)
    actual = idx.non_aux_mask.bit_count()
    free_count = free_mask.bit_count()
    surplus = free_count - max_skeleton_need - floor

    return {
        "snap": snap,
        "idx": idx,
        "station_id": snap.station_id,
        "actual": actual,
        "free_mask": free_mask,
        "free_before": free_count,
        "skeleton_required": max_skeleton_need,
        "skeleton_detail": skeleton_detail,
        "floor_reserved": floor,
        "surplus_before": surplus,
        "surplus": surplus,
        "drawn": 0,
        "drawn_mask": 0,
    }


def harvest(
    district_snaps: Sequence[StationSnapshot],
    event: HarvestEvent,
    *,
    indexes: Mapping[int, BitsetIndex] | None = None,
) -> HarvestPlan:
    """Plan cross-station bandobast draws without breaching any station's Survival Skeleton."""
    t0 = time.perf_counter()

    states: list[dict[str, Any]] = []
    for snap in sorted(district_snaps, key=lambda s: s.station_id):
        idx = (
            indexes[snap.station_id]
            if (indexes is not None and snap.station_id in indexes)
            else build_bitset_index(snap)
        )
        states.append(_station_window_state(snap, event, idx))

    # Pre-sort officers inside each station by least strained first (deterministic tie-break)
    sorted_candidates: dict[int, list[tuple[float, str, str, int, frozenset[str]]]] = {}
    for st in states:
        idx: BitsetIndex = st["idx"]
        items: list[tuple[float, str, str, int, frozenset[str]]] = []
        fm = st["free_mask"]
        for i, o in enumerate(idx.officers):
            bit = 1 << i
            if fm & bit:
                items.append((float(o.history.su_28d), o.belt_no, o.id, bit, o.skills))
        items.sort(key=lambda x: (x[0], x[1], x[2]))
        sorted_candidates[st["station_id"]] = items

    # Order quota scarce rank first (fewest total district free candidates first)
    def rank_scarcity(item) -> tuple[int, str, str]:
        total = 0
        for st in states:
            idx = st["idx"]
            mask = st["free_mask"] & idx.rank_bits.get(item.rank, 0)
            if item.skill:
                mask &= idx.skill_bits.get(item.skill, 0)
            total += mask.bit_count()
        return (total, item.rank, item.skill or "")

    draws: list[HarvestDraw] = []
    unmet: dict[str, int] = {}
    unmet_reasons: dict[str, str] = {}

    for q in sorted(event.quota, key=rank_scarcity):
        needed = int(q.count)
        key_label = f"{q.rank}:{q.skill}" if q.skill else q.rank
        while needed > 0:
            # Eligible stations: surplus > 0 and at least one free officer matching rank/skill
            best_st = None
            best_key = None
            for st in states:
                if st["surplus"] <= 0:
                    continue
                idx = st["idx"]
                cand_mask = st["free_mask"] & ~st["drawn_mask"] & idx.rank_bits.get(q.rank, 0)
                if q.skill:
                    cand_mask &= idx.skill_bits.get(q.skill, 0)
                if cand_mask == 0:
                    continue
                ratio = st["surplus"] / max(st["actual"], 1)
                k = (-ratio, st["station_id"])
                if best_key is None or k < best_key:
                    best_key = k
                    best_st = st

            if best_st is None:
                unmet[key_label] = unmet.get(key_label, 0) + needed
                exhausted = all(st["surplus"] <= 0 for st in states)
                if exhausted:
                    unmet_reasons[key_label] = (
                        f"all stations reached Survival Skeleton + min_general_floor lock ({needed} unmet)"
                    )
                else:
                    unmet_reasons[key_label] = (
                        f"insufficient surplus {key_label} officers across district ({needed} unmet)"
                    )
                break

            sid = best_st["station_id"]
            idx = best_st["idx"]
            rmask = idx.rank_bits.get(q.rank, 0)
            smask = idx.skill_bits.get(q.skill, 0) if q.skill else ~0
            picked = None
            for su, belt, oid, bit, skills in sorted_candidates[sid]:
                if (best_st["drawn_mask"] & bit) == 0 and (rmask & bit) and (smask & bit):
                    picked = (su, oid, bit)
                    break
            if picked is None:
                unmet[key_label] = unmet.get(key_label, 0) + needed
                break

            su, oid, bit = picked
            best_st["drawn_mask"] |= bit
            best_st["drawn"] += 1
            best_st["surplus"] -= 1
            needed -= 1
            draws.append(
                HarvestDraw(
                    station_id=sid,
                    officer_id=oid,
                    rank=q.rank,
                    su_28d=round(su, 2),
                    skill_matched=q.skill,
                    reason=f"lowest SU in highest-surplus station {sid}",
                )
            )

    # Hard lock verification + proof per station
    station_slack: list[HarvestStationSlack] = []
    skeleton_proof: dict[int, dict[str, Any]] = {}
    for st in states:
        remaining_free = st["free_before"] - st["drawn"]
        required_lock = st["skeleton_required"] + st["floor_reserved"]
        skeleton_ok = (remaining_free >= required_lock) or (st["drawn"] == 0)
        assert skeleton_ok, (
            f"Survival Skeleton hard lock violated at station {st['station_id']}: "
            f"remaining={remaining_free} < required_lock={required_lock}"
        )
        sid = st["station_id"]
        station_slack.append(
            HarvestStationSlack(
                station_id=sid,
                actual=st["actual"],
                free_before=st["free_before"],
                drawn=st["drawn"],
                skeleton_required=st["skeleton_required"],
                floor_reserved=st["floor_reserved"],
                surplus_before=st["surplus_before"],
                surplus_after=st["surplus"],
                skeleton_ok=skeleton_ok,
            )
        )
        skeleton_proof[sid] = {
            "skeleton_ok": skeleton_ok,
            "skeleton_required": st["skeleton_required"],
            "floor_reserved": st["floor_reserved"],
            "free_before": st["free_before"],
            "drawn": st["drawn"],
            "remaining_free": remaining_free,
            "per_block_need": dict(st["skeleton_detail"]),
        }

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 4)
    return HarvestPlan(
        ok=(len(unmet) == 0),
        draws=tuple(draws),
        unmet=unmet,
        unmet_reasons=unmet_reasons,
        station_slack=tuple(station_slack),
        skeleton_proof=skeleton_proof,
        elapsed_ms=elapsed_ms,
    )
