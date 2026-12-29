"""Integer bitset eligibility index per (template, block) for <20ms dry-runs."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta

from .gates import first_failing_gate
from .pairing import scale_court_headcount
from .types import Block, NON_AVAILABLE_STATUSES, Officer, SlotSpec, StationSnapshot

_DEFAULT_BITSET_SKIP_GATES = frozenset({"G7", "G8", "G11", "G12", "G14"})


@dataclass(frozen=True)
class BitsetIndex:
    """Precomputed arbitrary-precision integer masks for fast popcount dry-runs."""

    station_id: int
    officer_ids: tuple[str, ...]
    id_to_bit: dict[str, int]
    officers: tuple[Officer, ...]
    blocks: tuple[Block, ...]
    rank_bits: dict[str, int]
    skill_bits: dict[str, int]
    aux_mask: int
    non_aux_mask: int
    anchor_mask: int
    avail_per_block: dict[str, int]
    elig_per_tpl_block: dict[tuple[str, str], int]
    required_per_tpl_block: dict[tuple[str, str], int]
    tpl_criticality: dict[str, str]
    tpl_is_night: dict[str, bool]

    def bit_for(self, officer_id: str) -> int:
        idx = self.id_to_bit.get(officer_id)
        return (1 << idx) if idx is not None else 0

    def iter_ids(self, mask: int) -> list[str]:
        out: list[str] = []
        m = mask
        while m:
            lsb = m & -m
            idx = lsb.bit_length() - 1
            out.append(self.officer_ids[idx])
            m ^= lsb
        return out


def build_bitset_index(
    snap: StationSnapshot,
    *,
    skip_gates: frozenset[str] = _DEFAULT_BITSET_SKIP_GATES,
) -> BitsetIndex:
    """Precompute officer, rank, skill, availability, and template eligibility bitsets."""
    cfg = snap.cfg
    officers = tuple(sorted(snap.officers, key=lambda o: o.id))
    blocks = tuple(sorted(snap.blocks, key=lambda b: (b.start, b.end, b.id)))
    officer_ids = tuple(o.id for o in officers)
    id_to_bit = {o.id: idx for idx, o in enumerate(officers)}

    rank_bits: dict[str, int] = defaultdict(int)
    skill_bits: dict[str, int] = defaultdict(int)
    aux_mask = 0
    non_aux_mask = 0
    anchor_mask = 0

    for idx, o in enumerate(officers):
        bit = 1 << idx
        rank_bits[o.rank] |= bit
        for sk in o.skills:
            skill_bits[sk] |= bit
        if o.aux:
            aux_mask |= bit
        else:
            non_aux_mask |= bit
        if any(role == "ANCHOR" for role in o.pins.values()):
            anchor_mask |= bit

    avail_per_block: dict[str, int] = {}
    for blk in blocks:
        mask = 0
        for idx, o in enumerate(officers):
            blocked = False
            for sp in o.statuses:
                if sp.status in NON_AVAILABLE_STATUSES and sp.overlaps(blk.start, blk.end):
                    blocked = True
                    break
                if (
                    sp.out_station
                    and sp.status in ("SPL_DUTY", "TRAINING", "OOD")
                    and sp.end <= blk.start
                ):
                    buf_h = cfg.transit_buffer_hours(sp.location)
                    if (blk.start - sp.end).total_seconds() / 3600.0 < buf_h - 1e-9:
                        blocked = True
                        break
            if not blocked and o.history.last_night_end is not None:
                pnr = o.history.last_night_end + timedelta(hours=cfg.post_night_rest_hours)
                if o.history.last_night_end <= blk.start < pnr:
                    blocked = True
            if not blocked:
                mask |= 1 << idx
        avail_per_block[blk.id] = mask

    # Group representative slot per (tpl_code, block_id) and count required headcount
    rep_slot: dict[tuple[str, str], SlotSpec] = {}
    required: dict[tuple[str, str], int] = defaultdict(int)
    tpl_criticality: dict[str, str] = {}
    tpl_is_night: dict[str, bool] = {}

    for s in snap.slots:
        bid = s.block_id
        if not bid:
            for b in blocks:
                if b.start <= s.start < b.end:
                    bid = b.id
                    break
        if not bid:
            continue
        if s.court_scaling:
            factor = scale_court_headcount(
                1,
                s.start.date(),
                cfg,
                is_holiday=s.is_holiday,
                holidays=snap.holidays,
            )
            if factor <= 0:
                continue
        key = (s.tpl_code, bid)
        required[key] += 1
        if key not in rep_slot:
            rep_slot[key] = s
        tpl_criticality[s.tpl_code] = s.criticality
        tpl_is_night[s.tpl_code] = tpl_is_night.get(s.tpl_code, False) or s.is_night

    # Compute eligibility bitset once per unique (tpl_code, block_id)
    # Use static gates (G2, G3, G4, G9) intersected with avail_per_block for speed
    static_skip = skip_gates | frozenset({"G1", "G5", "G6", "G10"})
    elig_per_tpl_block: dict[tuple[str, str], int] = {}
    for key, slot in rep_slot.items():
        mask = 0
        for idx, o in enumerate(officers):
            if first_failing_gate(o, slot, cfg, skip_gates=static_skip) is None:
                mask |= 1 << idx
        elig_per_tpl_block[key] = mask

    return BitsetIndex(
        station_id=snap.station_id,
        officer_ids=officer_ids,
        id_to_bit=id_to_bit,
        officers=officers,
        blocks=blocks,
        rank_bits=dict(rank_bits),
        skill_bits=dict(skill_bits),
        aux_mask=aux_mask,
        non_aux_mask=non_aux_mask,
        anchor_mask=anchor_mask,
        avail_per_block=avail_per_block,
        elig_per_tpl_block=elig_per_tpl_block,
        required_per_tpl_block=dict(required),
        tpl_criticality=tpl_criticality,
        tpl_is_night=tpl_is_night,
    )
