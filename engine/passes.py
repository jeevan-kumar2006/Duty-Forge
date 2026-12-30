"""5-pass deterministic roster generator (Pass 0 → Pass 4) with MRV ordering."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
import hashlib
import json
from typing import Any, Mapping, Sequence

from .conservation import bucket_for_status, check_conservation
from .explain import build_assign_explain, build_unfilled_funnel
from .narrator import build_proposal_evaluations
from .fairness import ScoredCandidate, gini, score_candidates
from .rotation import order_by_rotation
from .gates import check_gates, first_failing_gate
from .pairing import (
    get_composition,
    is_paired_slot,
    scale_court_headcount,
    validate_pair,
)
from .rules import RuleConfig
from .strain import decay_strain, slot_strain_su
from .types import (
    Assign,
    BUCKET_ACTIVE,
    BUCKET_RESERVE,
    BUCKET_REST,
    Block,
    CRITICALITY_ORDER,
    ENGINE_VERSION,
    Officer,
    RosterMetrics,
    RosterProposal,
    SlotSpec,
    StationSnapshot,
    Unfilled,
)


class EngineState:
    """Mutable internal runtime state tracked across chronological blocks."""

    def __init__(self, snap: StationSnapshot) -> None:
        self.cfg: RuleConfig = snap.cfg
        self._su_28d: dict[str, float] = {}
        self._decayed_su: dict[str, float] = {}
        self._nights_28d: dict[str, int] = {}
        self._consec_nights: dict[str, int] = {}
        self._nights_7d: dict[str, int] = {}
        self._last_shift_end: dict[str, datetime | None] = {}
        self._last_night_end: dict[str, datetime | None] = {}
        self._post_night_rest_until: dict[str, datetime | None] = {}
        self._repeats: dict[str, dict[str, int]] = {}
        self._last_assigned_same_tpl: dict[str, dict[str, datetime]] = {}
        self._assigned_windows: dict[str, list[tuple[datetime, datetime, str, str]]] = {}
        self._woffs_in_7d: dict[str, int] = {}
        self._coff_escrow: dict[str, int] = {}
        self._coff_earliest_expiry: dict[str, datetime | None] = {}
        self._max_consec_seen: int = 0
        self._last_day_iso: str | None = None

        for o in snap.officers:
            h = o.history
            self._su_28d[o.id] = float(h.su_28d)
            self._decayed_su[o.id] = float(h.decayed_su if h.decayed_su > 0 else h.su_28d)
            self._nights_28d[o.id] = int(h.nights_28d)
            self._consec_nights[o.id] = int(h.consec_nights)
            self._nights_7d[o.id] = int(h.nights_7d)
            self._last_shift_end[o.id] = h.last_shift_end
            self._last_night_end[o.id] = h.last_night_end
            if h.last_night_end is not None:
                self._post_night_rest_until[o.id] = h.last_night_end + timedelta(
                    hours=self.cfg.post_night_rest_hours
                )
            else:
                self._post_night_rest_until[o.id] = None
            self._repeats[o.id] = dict(h.repeats)
            self._last_assigned_same_tpl[o.id] = dict(h.last_assigned_same_tpl)
            self._assigned_windows[o.id] = []
            self._woffs_in_7d[o.id] = int(h.woffs_in_7d)
            self._coff_escrow[o.id] = int(h.coff_escrow)
            self._coff_earliest_expiry[o.id] = h.coff_earliest_expiry
            if h.consec_nights > self._max_consec_seen:
                self._max_consec_seen = int(h.consec_nights)

    # Read views (used by gates.py and fairness.py)
    def su_28d(self, oid: str) -> float:
        return self._su_28d.get(oid, 0.0)

    def decayed_su(self, oid: str) -> float:
        return self._decayed_su.get(oid, 0.0)

    def nights_28d(self, oid: str) -> int:
        return self._nights_28d.get(oid, 0)

    def consec_nights(self, oid: str) -> int:
        return self._consec_nights.get(oid, 0)

    def nights_7d(self, oid: str) -> int:
        return self._nights_7d.get(oid, 0)

    def last_shift_end(self, oid: str) -> datetime | None:
        return self._last_shift_end.get(oid)

    def last_night_end(self, oid: str) -> datetime | None:
        return self._last_night_end.get(oid)

    def post_night_rest_until(self, oid: str) -> datetime | None:
        return self._post_night_rest_until.get(oid)

    def repeats(self, oid: str, tpl_code: str) -> int:
        return self._repeats.get(oid, {}).get(tpl_code, 0)

    def last_assigned_same_tpl(self, oid: str, tpl_code: str) -> datetime | None:
        return self._last_assigned_same_tpl.get(oid, {}).get(tpl_code)

    def assigned_windows(
        self, oid: str
    ) -> Sequence[tuple[datetime, datetime, str, str]]:
        return self._assigned_windows.get(oid, ())

    def woffs_in_7d(self, oid: str) -> int:
        return self._woffs_in_7d.get(oid, 1)

    def coff_escrow(self, oid: str) -> int:
        return self._coff_escrow.get(oid, 0)

    def coff_earliest_expiry(self, oid: str) -> datetime | None:
        return self._coff_earliest_expiry.get(oid)

    @property
    def max_consec_nights(self) -> int:
        return self._max_consec_seen

    def record_assignment(self, officer_id: str, slot: SlotSpec, su: float) -> None:
        self._assigned_windows[officer_id].append(
            (slot.start, slot.end, slot.tpl_code, slot.id)
        )
        self._su_28d[officer_id] = round(self._su_28d.get(officer_id, 0.0) + su, 4)
        self._decayed_su[officer_id] = round(
            self._decayed_su.get(officer_id, 0.0) + su, 4
        )
        rep = self._repeats.setdefault(officer_id, {})
        rep[slot.tpl_code] = rep.get(slot.tpl_code, 0) + 1
        la = self._last_assigned_same_tpl.setdefault(officer_id, {})
        la[slot.tpl_code] = slot.start

    def advance_block(
        self,
        blk: Block,
        officers: Sequence[Officer],
        block_assigns: Sequence[Assign],
    ) -> None:
        """Advance decay, rest clocks, and consecutive night counters after a block."""
        if self._last_day_iso is not None and blk.date_iso != self._last_day_iso:
            for o in officers:
                self._decayed_su[o.id] = decay_strain(
                    self._decayed_su.get(o.id, 0.0), 0.0, self.cfg, days_elapsed=1.0
                )
        self._last_day_iso = blk.date_iso

        worked_night: set[str] = set()
        for a in block_assigns:
            prev_end = self._last_shift_end.get(a.officer_id)
            if prev_end is None or a.end > prev_end:
                self._last_shift_end[a.officer_id] = a.end
            if a.is_night:
                worked_night.add(a.officer_id)
                prev_n = self._last_night_end.get(a.officer_id)
                if prev_n is None or a.end > prev_n:
                    self._last_night_end[a.officer_id] = a.end
                    self._post_night_rest_until[a.officer_id] = a.end + timedelta(
                        hours=self.cfg.post_night_rest_hours
                    )

        if blk.is_night:
            for o in officers:
                if o.id in worked_night:
                    self._nights_28d[o.id] = self._nights_28d.get(o.id, 0) + 1
                    self._nights_7d[o.id] = self._nights_7d.get(o.id, 0) + 1
                    cn = self._consec_nights.get(o.id, 0) + 1
                    self._consec_nights[o.id] = cn
                    if cn > self._max_consec_seen:
                        self._max_consec_seen = cn
                else:
                    self._consec_nights[o.id] = 0


def compute_snapshot_hash(snap: StationSnapshot) -> str:
    """Deterministic SHA-256 hash of a StationSnapshot when caller omitted one."""
    if snap.snapshot_hash:
        return snap.snapshot_hash
    payload = {
        "station_id": snap.station_id,
        "as_of": snap.as_of.isoformat(),
        "rule_config_version": int(snap.rule_config_version),
        "blocks": [
            (b.id, b.code, b.start.isoformat(), b.end.isoformat(), b.is_night, b.is_holiday)
            for b in sorted(snap.blocks, key=lambda x: (x.start, x.id))
        ],
        "officers": [
            (
                o.id,
                o.rank,
                o.gender,
                o.aux,
                sorted(o.skills),
                sorted(o.pins.items()),
                round(o.history.su_28d, 3),
                o.history.nights_28d,
                o.history.consec_nights,
                [(s.status, s.start.isoformat(), s.end.isoformat(), s.out_station) for s in o.statuses],
            )
            for o in sorted(snap.officers, key=lambda x: x.id)
        ],
        "slots": [
            (s.id, s.tpl_code, s.block_id, s.start.isoformat(), s.end.isoformat(), s.is_night, s.criticality, s.priority)
            for s in sorted(snap.slots, key=lambda x: x.id)
        ],
        "cfg": snap.cfg.to_dict(),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _compute_proposal_hash(
    assignments: Sequence[Assign],
    unfilled: Sequence[Unfilled],
    buckets: Mapping[tuple[str, str], str],
    snapshot_hash: str,
    rule_config_version: int,
) -> str:
    payload = {
        "engine_version": ENGINE_VERSION,
        "rule_config_version": int(rule_config_version),
        "snapshot_hash": snapshot_hash,
        "assignments": [
            (a.slot_id, a.officer_id, a.block_id, a.member_role, a.source, a.dual_charge)
            for a in sorted(assignments, key=lambda x: (x.block_id, x.slot_id, x.member_role, x.officer_id))
        ],
        "unfilled": [
            (u.slot_id, u.block_id, u.member_role, u.dominant_gate)
            for u in sorted(unfilled, key=lambda x: (x.block_id, x.slot_id, x.member_role))
        ],
        "buckets": [
            (oid, bid, b)
            for (oid, bid), b in sorted(buckets.items(), key=lambda kv: (kv[0][1], kv[0][0]))
        ],
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _group_slots_by_block(
    blocks: Sequence[Block], slots: Sequence[SlotSpec]
) -> dict[str, list[SlotSpec]]:
    by_block: dict[str, list[SlotSpec]] = {b.id: [] for b in blocks}
    for s in slots:
        if s.block_id and s.block_id in by_block:
            by_block[s.block_id].append(s)
            continue
        matched = False
        for b in blocks:
            if b.start <= s.start < b.end:
                by_block[b.id].append(s)
                matched = True
                break
        if not matched and blocks:
            by_block[blocks[0].id].append(s)
    return by_block


def _is_pinned_slot(slot: SlotSpec, cfg: RuleConfig) -> bool:
    return (
        slot.criticality == "PINNED"
        or slot.tpl_code in cfg.pinned_posts
        or slot.post_code in cfg.pinned_posts
    )


def _eligible_for(
    pool: Sequence[Officer],
    slot: SlotSpec,
    cfg: RuleConfig,
    state: EngineState,
    taken: set[str],
    *,
    member_role: str = "SOLO",
    in_anchor_pass: bool = False,
) -> list[Officer]:
    out: list[Officer] = []
    for o in pool:
        if o.id in taken:
            continue
        fail = first_failing_gate(
            o,
            slot,
            cfg,
            state=state,
            member_role=member_role,
            in_anchor_pass=in_anchor_pass,
        )
        if fail is None:
            out.append(o)
    return out


def _mrv_order(
    slots: Sequence[SlotSpec],
    pool: Sequence[Officer],
    cfg: RuleConfig,
    state: EngineState,
    taken: set[str],
    *,
    in_anchor_pass: bool = False,
) -> list[SlotSpec]:
    def key(s: SlotSpec) -> tuple[int, int, int, str]:
        role = "LEAD" if is_paired_slot(s, cfg) else "SOLO"
        ecnt = len(
            _eligible_for(pool, s, cfg, state, taken, member_role=role, in_anchor_pass=in_anchor_pass)
        )
        return (-CRITICALITY_ORDER.get(s.criticality, 1), ecnt, -s.priority, s.id)

    return sorted(slots, key=key)


def _pass0_hard_block(
    snap: StationSnapshot,
    state: EngineState,
    blk: Block,
    buckets: dict[tuple[str, str], str],
) -> list[Officer]:
    """Classify officers unavailable for this block; return available pool."""
    pool: list[Officer] = []
    for o in snap.officers:
        # Check explicit non-available status overlapping block
        status_hit = None
        for sp in o.statuses:
            if sp.status not in ("AVAILABLE", "ACTIVE_DUTY", "DUE_FROM_LEAVE") and sp.overlaps(
                blk.start, blk.end
            ):
                status_hit = sp
                break
        if status_hit is not None:
            if not o.aux:
                buckets[(o.id, blk.id)] = bucket_for_status(status_hit.status)
            continue

        # Check post-night rest clock (G6)
        pnr = state.post_night_rest_until(o.id)
        if pnr is not None and blk.start < pnr:
            ln = state.last_night_end(o.id)
            if ln is None or blk.start >= ln:
                if not o.aux:
                    buckets[(o.id, blk.id)] = BUCKET_REST
                continue

        # Check out-station transit buffer (G10) covering whole block
        transit_blocked = False
        for sp in o.statuses:
            if sp.out_station and sp.status in ("SPL_DUTY", "TRAINING", "OOD", "OUT_OF_DISTRICT") and sp.end <= blk.start:
                buf_h = snap.cfg.transit_buffer_hours(sp.location)
                if (blk.start - sp.end).total_seconds() / 3600.0 < buf_h - 1e-9:
                    transit_blocked = True
                    break
        if transit_blocked:
            if not o.aux:
                buckets[(o.id, blk.id)] = BUCKET_REST
            continue

        pool.append(o)
    return pool


def _commit_solo_assign(
    slot: SlotSpec,
    blk: Block,
    scored: ScoredCandidate,
    runner_ups: Sequence[ScoredCandidate],
    cfg: RuleConfig,
    state: EngineState,
    pass_no: int,
    snapshot_hash: str,
    *,
    source: str = "ENGINE",
    member_role: str = "SOLO",
    in_anchor_pass: bool = False,
    partner_id: str | None = None,
    anchor_note: str | None = None,
    taken: set[str],
    assignments: list[Assign],
    block_assigns: list[Assign],
    buckets: dict[tuple[str, str], str],
) -> None:
    o = scored.officer
    gates = check_gates(
        o,
        slot,
        cfg,
        state=state,
        member_role=member_role,
        in_anchor_pass=in_anchor_pass,
    )
    su = slot_strain_su(slot, cfg, is_holiday=slot.is_holiday or blk.is_holiday)
    explain = build_assign_explain(
        slot,
        scored,
        runner_ups,
        gates,
        cfg,
        pass_no,
        snapshot_hash,
        member_role=member_role,
        partner_id=partner_id,
        anchor_note=anchor_note,
    )
    assign = Assign(
        slot_id=slot.id,
        officer_id=o.id,
        block_id=blk.id,
        start=slot.start,
        end=slot.end,
        member_role=member_role,
        source=source,
        explain=explain,
        tpl_code=slot.tpl_code,
        strain_su=su,
        is_night=slot.is_night or blk.is_night,
        handover_chain=slot.handover_chain,
        pass_no=pass_no,
    )
    assignments.append(assign)
    block_assigns.append(assign)
    taken.add(o.id)
    state.record_assignment(o.id, slot, su)
    if not o.aux:
        buckets[(o.id, blk.id)] = BUCKET_ACTIVE


def generate(snap: StationSnapshot, *, include_evaluations: bool = False) -> RosterProposal:
    """Generate a deterministic, explainable RosterProposal for a StationSnapshot.

    Pass order per chronological block:
      Pass 0: hard-block (G1/G5/G6/G10/G11) -> non-reserve buckets
      Pass 1: Continuity Anchor Shield (anchor -> understudy by skill overlap)
      Pass 2: CRITICAL_HANDOVER then STATUTORY (court scaling respected)
      Pass 3: Composite paired beats (atomic LEAD + PARTNER; never 2 HG or solo)
      Pass 4: General pool
    """
    cfg: RuleConfig = snap.cfg
    snapshot_hash = compute_snapshot_hash(snap)
    state = EngineState(snap)
    blocks = sorted(snap.blocks, key=lambda b: (b.start, b.end, b.id))
    slots_by_block = _group_slots_by_block(blocks, snap.slots)

    assignments: list[Assign] = []
    unfilled: list[Unfilled] = []
    buckets: dict[tuple[str, str], str] = {}
    total_active_slots = 0

    for blk in blocks:
        pool = _pass0_hard_block(snap, state, blk, buckets)
        taken: set[str] = set()
        block_assigns: list[Assign] = []

        blk_slots = list(slots_by_block.get(blk.id, ()))
        # Apply statutory court scaling (default: SUN=0, SAT2=0, SAT4=1, HOLIDAY=0)
        active_slots: list[SlotSpec] = []
        for s in blk_slots:
            if s.court_scaling:
                factor = scale_court_headcount(
                    1,
                    s.start.date(),
                    cfg,
                    is_holiday=s.is_holiday or blk.is_holiday,
                    holidays=snap.holidays,
                )
                if factor <= 0:
                    continue
            active_slots.append(s)

        total_active_slots += len(active_slots)

        p1_slots: list[SlotSpec] = []
        p2_slots: list[SlotSpec] = []
        p3_slots: list[SlotSpec] = []
        p4_slots: list[SlotSpec] = []
        for s in active_slots:
            if _is_pinned_slot(s, cfg):
                p1_slots.append(s)
            elif is_paired_slot(s, cfg) or s.criticality == "PAIRED":
                p3_slots.append(s)
            elif s.criticality in ("CRITICAL_HANDOVER", "STATUTORY"):
                p2_slots.append(s)
            else:
                p4_slots.append(s)

        # ---- Pass 1: Continuity Anchor Shield ----
        for slot in _mrv_order(p1_slots, pool, cfg, state, taken, in_anchor_pass=True):
            post = slot.post_code or slot.tpl_code
            anchors = [
                o
                for o in pool
                if o.id not in taken
                and (o.pins.get(post) == "ANCHOR" or o.pins.get(slot.tpl_code) == "ANCHOR")
            ]
            anchors.sort(
                key=lambda o: (
                    o.pin_order.get(post, o.pin_order.get(slot.tpl_code, 99)),
                    o.id,
                )
            )
            eligible_anchors = [
                o
                for o in anchors
                if first_failing_gate(o, slot, cfg, state=state, in_anchor_pass=True) is None
            ]
            if eligible_anchors:
                ranked = score_candidates(eligible_anchors, slot, cfg, state=state)
                _commit_solo_assign(
                    slot,
                    blk,
                    ranked[0],
                    ranked[1:3],
                    cfg,
                    state,
                    pass_no=1,
                    snapshot_hash=snapshot_hash,
                    source="ENGINE",
                    in_anchor_pass=True,
                    anchor_note=f"continuity anchor retained for {post}",
                    taken=taken,
                    assignments=assignments,
                    block_assigns=block_assigns,
                    buckets=buckets,
                )
                continue

            # Determine why anchors were unavailable for explain JSON
            all_anchors = [
                o
                for o in snap.officers
                if o.pins.get(post) == "ANCHOR" or o.pins.get(slot.tpl_code) == "ANCHOR"
            ]
            anchor_reason = "no anchor configured"
            if all_anchors:
                a0 = all_anchors[0]
                fail = first_failing_gate(a0, slot, cfg, state=state, in_anchor_pass=True)
                anchor_reason = (
                    f"anchor {a0.id} unavailable ({fail.reason})"
                    if fail
                    else f"anchor {a0.id} already taken"
                )

            # Understudy fallback: designated UNDERSTUDY first, then skill-matched pool
            req_skills = slot.skill_req or slot.preferred_skills
            understudy_pin = [
                o
                for o in pool
                if o.id not in taken
                and (
                    o.pins.get(post) == "UNDERSTUDY"
                    or o.pins.get(slot.tpl_code) == "UNDERSTUDY"
                )
                and first_failing_gate(o, slot, cfg, state=state, in_anchor_pass=True) is None
            ]
            understudy_candidates = understudy_pin or [
                o
                for o in pool
                if o.id not in taken
                and first_failing_gate(o, slot, cfg, state=state, in_anchor_pass=False) is None
            ]
            if understudy_candidates:
                scored_all = score_candidates(understudy_candidates, slot, cfg, state=state)
                by_id = {sc.officer.id: sc for sc in scored_all}
                understudy_candidates.sort(
                    key=lambda o: (
                        -len(o.skills & req_skills),
                        o.pin_order.get(post, o.pin_order.get(slot.tpl_code, 99)),
                        -by_id[o.id].score,
                        o.id,
                    )
                )
                chosen_sc = by_id[understudy_candidates[0].id]
                runner_sc = [by_id[o.id] for o in understudy_candidates[1:3]]
                _commit_solo_assign(
                    slot,
                    blk,
                    chosen_sc,
                    runner_sc,
                    cfg,
                    state,
                    pass_no=1,
                    snapshot_hash=snapshot_hash,
                    source="UNDERSTUDY",
                    in_anchor_pass=True,
                    anchor_note=f"understudy covering {post}; {anchor_reason}",
                    taken=taken,
                    assignments=assignments,
                    block_assigns=block_assigns,
                    buckets=buckets,
                )
            else:
                unfilled.append(
                    build_unfilled_funnel(
                        slot,
                        snap.officers,
                        cfg,
                        state=state,
                        taken_ids=frozenset(taken),
                        in_anchor_pass=True,
                        anchor_status_note=anchor_reason,
                    )
                )

        # ---- Pass 2: CRITICAL_HANDOVER & STATUTORY ----
        for slot in _mrv_order(p2_slots, pool, cfg, state, taken):
            elig = _eligible_for(pool, slot, cfg, state, taken, member_role="SOLO")
            if not elig:
                unfilled.append(
                    build_unfilled_funnel(
                        slot, snap.officers, cfg, state=state, taken_ids=frozenset(taken)
                    )
                )
                continue
            scored = score_candidates(elig, slot, cfg, state=state)
            if snap.rotation_queues.get(slot.tpl_code):
                by_id = {sc.officer.id: sc for sc in scored}
                ranked = [by_id[o.id] for o in order_by_rotation(elig, slot, snap, state) if o.id in by_id]
            else:
                ranked = scored
            _commit_solo_assign(
                slot,
                blk,
                ranked[0],
                ranked[1:3],
                cfg,
                state,
                pass_no=2,
                snapshot_hash=snapshot_hash,
                source="ENGINE",
                taken=taken,
                assignments=assignments,
                block_assigns=block_assigns,
                buckets=buckets,
            )

        # ---- Pass 3: Composite Paired Beats (atomic LEAD + PARTNER) ----
        for slot in _mrv_order(p3_slots, pool, cfg, state, taken):
            comp = get_composition(slot, cfg)
            if not comp or len(comp) < 2:
                # Misconfigured non-composite marked PAIRED -> handle cleanly as solo
                elig = _eligible_for(pool, slot, cfg, state, taken, member_role="SOLO")
                if not elig:
                    unfilled.append(
                        build_unfilled_funnel(
                            slot, snap.officers, cfg, state=state, taken_ids=frozenset(taken)
                        )
                    )
                else:
                    ranked = score_candidates(elig, slot, cfg, state=state)
                    _commit_solo_assign(
                        slot,
                        blk,
                        ranked[0],
                        ranked[1:3],
                        cfg,
                        state,
                        pass_no=3,
                        snapshot_hash=snapshot_hash,
                        taken=taken,
                        assignments=assignments,
                        block_assigns=block_assigns,
                        buckets=buckets,
                    )
                continue

            lead_elig = _eligible_for(pool, slot, cfg, state, taken, member_role="LEAD")
            partner_elig = _eligible_for(pool, slot, cfg, state, taken, member_role="PARTNER")
            if not lead_elig:
                unfilled.append(
                    build_unfilled_funnel(
                        slot,
                        snap.officers,
                        cfg,
                        state=state,
                        taken_ids=frozenset(taken),
                        member_role="LEAD",
                    )
                )
                continue
            if not partner_elig:
                # Never assign Night Beat solo!
                unfilled.append(
                    build_unfilled_funnel(
                        slot,
                        snap.officers,
                        cfg,
                        state=state,
                        taken_ids=frozenset(taken),
                        member_role="PARTNER",
                    )
                )
                continue

            lead_ranked = score_candidates(lead_elig, slot, cfg, state=state)
            partner_ranked = score_candidates(partner_elig, slot, cfg, state=state)

            chosen_lead: ScoredCandidate | None = None
            chosen_partner: ScoredCandidate | None = None
            for lsc in lead_ranked:
                for psc in partner_ranked:
                    if lsc.officer.id == psc.officer.id:
                        continue
                    ok, _ = validate_pair(lsc.officer, psc.officer, slot, cfg)
                    if ok:
                        chosen_lead = lsc
                        chosen_partner = psc
                        break
                if chosen_lead is not None:
                    break

            if chosen_lead is None or chosen_partner is None:
                unfilled.append(
                    build_unfilled_funnel(
                        slot,
                        snap.officers,
                        cfg,
                        state=state,
                        taken_ids=frozenset(taken),
                        member_role="PARTNER",
                    )
                )
                continue

            lead_ru = [r for r in lead_ranked if r.officer.id != chosen_lead.officer.id][:2]
            part_ru = [
                r
                for r in partner_ranked
                if r.officer.id not in (chosen_partner.officer.id, chosen_lead.officer.id)
            ][:2]
            _commit_solo_assign(
                slot,
                blk,
                chosen_lead,
                lead_ru,
                cfg,
                state,
                pass_no=3,
                snapshot_hash=snapshot_hash,
                source="ENGINE",
                member_role="LEAD",
                partner_id=chosen_partner.officer.id,
                taken=taken,
                assignments=assignments,
                block_assigns=block_assigns,
                buckets=buckets,
            )
            _commit_solo_assign(
                slot,
                blk,
                chosen_partner,
                part_ru,
                cfg,
                state,
                pass_no=3,
                snapshot_hash=snapshot_hash,
                source="ENGINE",
                member_role="PARTNER",
                partner_id=chosen_lead.officer.id,
                taken=taken,
                assignments=assignments,
                block_assigns=block_assigns,
                buckets=buckets,
            )

        # ---- Pass 4: General Pool ----
        for slot in _mrv_order(p4_slots, pool, cfg, state, taken):
            elig = _eligible_for(pool, slot, cfg, state, taken, member_role="SOLO")
            if not elig:
                unfilled.append(
                    build_unfilled_funnel(
                        slot, snap.officers, cfg, state=state, taken_ids=frozenset(taken)
                    )
                )
                continue
            ranked = score_candidates(elig, slot, cfg, state=state)
            _commit_solo_assign(
                slot,
                blk,
                ranked[0],
                ranked[1:3],
                cfg,
                state,
                pass_no=4,
                snapshot_hash=snapshot_hash,
                source="ENGINE",
                taken=taken,
                assignments=assignments,
                block_assigns=block_assigns,
                buckets=buckets,
            )

        # Remaining unbucketed regular officers -> RESERVE bucket
        for o in snap.officers:
            if not o.aux and (o.id, blk.id) not in buckets:
                buckets[(o.id, blk.id)] = BUCKET_RESERVE

        state.advance_block(blk, snap.officers, block_assigns)

    conservation = check_conservation(snap, assignments, buckets)

    non_aux_sus = [state.su_28d(o.id) for o in snap.officers if not o.aux]
    total_su = round(sum(a.strain_su for a in assignments), 4)
    mean_su = round(sum(non_aux_sus) / len(non_aux_sus), 4) if non_aux_sus else 0.0
    filled_slot_ids = {a.slot_id for a in assignments}
    metrics = RosterMetrics(
        gini=gini(non_aux_sus),
        max_consec_nights=state.max_consec_nights,
        total_slots=total_active_slots,
        filled_slots=len(filled_slot_ids),
        unfilled_slots=len(unfilled),
        total_su=total_su,
        mean_su=mean_su,
    )

    proposal_hash = _compute_proposal_hash(
        assignments, unfilled, buckets, snapshot_hash, snap.rule_config_version
    )
    proposal = RosterProposal(
        station_id=snap.station_id,
        assignments=tuple(assignments),
        unfilled=tuple(unfilled),
        buckets=buckets,
        conservation=conservation,
        metrics=metrics,
        hash=proposal_hash,
        engine_version=ENGINE_VERSION,
        rule_config_version=snap.rule_config_version,
        snapshot_hash=snapshot_hash,
        publishable=conservation.ok,
    )
    if include_evaluations:
        evals = build_proposal_evaluations(snap, proposal, state=state)
        return RosterProposal(
            station_id=proposal.station_id,
            assignments=proposal.assignments,
            unfilled=proposal.unfilled,
            buckets=proposal.buckets,
            conservation=proposal.conservation,
            metrics=proposal.metrics,
            hash=proposal.hash,
            engine_version=proposal.engine_version,
            rule_config_version=proposal.rule_config_version,
            snapshot_hash=proposal.snapshot_hash,
            publishable=proposal.publishable,
            evaluations=evals,
        )
    return proposal


def replacements(
    snap: StationSnapshot,
    proposal: RosterProposal,
    slot_id: str,
    *,
    exclude_ids: frozenset[str] = frozenset(),
    member_role: str = "SOLO",
) -> list[dict[str, Any]]:
    """Ranked replacement candidates for a slot (supports FR-28 /slots/{id}/candidates)."""
    slot = next((s for s in snap.slots if s.id == slot_id), None)
    if slot is None:
        return []
    state = EngineState(snap)
    existing = [a for a in proposal.assignments if a.slot_id != slot_id]
    elig: list[Officer] = []
    for o in snap.officers:
        if o.id in exclude_ids:
            continue
        fail = first_failing_gate(
            o,
            slot,
            snap.cfg,
            state=state,
            member_role=member_role,
            existing_assignments=existing,
        )
        if fail is None:
            elig.append(o)
    ranked = score_candidates(elig, slot, snap.cfg, state=state)
    return [
        {
            "officer_id": sc.officer.id,
            "rank": sc.officer.rank,
            "belt_no": sc.officer.belt_no,
            "score": round(sc.score, 4),
            "terms": {k: round(v, 4) for k, v in sc.terms.items()},
            "su_28d": round(sc.raw_terms["su"], 2),
            "nights_28d": int(round(sc.raw_terms["nights_28d"])),
        }
        for sc in ranked
    ]
