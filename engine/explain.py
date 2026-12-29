"""Explainability JSON builder (§4.8) and unfilled-slot root-cause funnel (§4.7)."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from .fairness import ScoredCandidate
from .gates import GATE_IDS, first_failing_gate, gates_summary_map, is_forceable
from .rules import RuleConfig
from .types import ENGINE_VERSION, GateResult, Officer, SlotSpec, Unfilled


def _why_lost(chosen: ScoredCandidate, runner: ScoredCandidate, delta: dict[str, float]) -> str:
    if not delta:
        return "lost deterministic tie-break"
    worst_term, worst_val = min(delta.items(), key=lambda kv: kv[1])
    if worst_term == "N":
        diff = int(round(runner.raw_terms["nights_28d"] - chosen.raw_terms["nights_28d"]))
        return f"{max(diff, 1)} more night(s) in 28d"
    if worst_term == "L":
        diff = runner.raw_terms["su"] - chosen.raw_terms["su"]
        return f"+{diff:.1f} higher strain load"
    if worst_term == "R":
        cnt = int(round(runner.raw_terms["repeats"]))
        return f"slot repeated {cnt}x in repeat window"
    if worst_term == "C":
        return "higher C-OFF escrow / rest debt"
    if worst_term == "K":
        return "lower skill match"
    if worst_term == "E":
        return "less relevant experience"
    return f"lower {worst_term} term ({worst_val:+.3f})"


def build_assign_explain(
    slot: SlotSpec,
    chosen: ScoredCandidate,
    runner_ups: Sequence[ScoredCandidate],
    gates: Sequence[GateResult],
    cfg: RuleConfig,
    pass_no: int,
    snapshot_hash: str,
    *,
    member_role: str = "SOLO",
    partner_id: str | None = None,
    anchor_note: str | None = None,
) -> dict[str, Any]:
    """Build §4.8-compliant explain JSON dict for an assignment."""
    gmap = dict(gates_summary_map(gates))
    if partner_id:
        gmap["G12"] = f"{member_role} {chosen.officer.rank}({chosen.officer.id}) + {partner_id}"
    if anchor_note:
        gmap["G14"] = anchor_note

    ru_list: list[dict[str, Any]] = []
    for ru in runner_ups[:2]:
        delta: dict[str, float] = {}
        for k in ("L", "N", "R", "C", "K", "E"):
            d = round(ru.terms.get(k, 0.0) - chosen.terms.get(k, 0.0), 4)
            if abs(d) >= 0.001:
                delta[k] = d
        ru_list.append(
            {
                "id": ru.officer.id,
                "score": round(ru.score, 4),
                "delta": delta,
                "why_lost": _why_lost(chosen, ru, delta),
            }
        )

    explain: dict[str, Any] = {
        "v": 1,
        "pass": pass_no,
        "slot": slot.tpl_code,
        "slot_id": slot.id,
        "member_role": member_role,
        "gates": gmap,
        "score": round(chosen.score, 4),
        "terms": {k: round(v, 4) for k, v in chosen.terms.items()},
        "features": {
            "su_28d": round(chosen.raw_terms.get("su", 0.0), 2),
            "nights_28d": int(round(chosen.raw_terms.get("nights_28d", 0.0))),
            "repeats_14d": int(round(chosen.raw_terms.get("repeats", 0.0))),
        },
        "runner_ups": ru_list,
        "rule_config_version": int(cfg.version),
        "engine_version": ENGINE_VERSION,
        "snapshot_hash": snapshot_hash,
    }
    if anchor_note:
        explain["anchor_note"] = anchor_note
    return explain


def build_unfilled_funnel(
    slot: SlotSpec,
    officers: Sequence[Officer],
    cfg: RuleConfig,
    state: Any | None,
    taken_ids: frozenset[str],
    *,
    member_role: str = "SOLO",
    in_anchor_pass: bool = False,
    anchor_status_note: str | None = None,
) -> Unfilled:
    """Build gate-by-gate drop funnel + actionable suggestions for an unfilled slot."""
    drops: dict[str, int] = {gid: 0 for gid in GATE_IDS}
    drops["taken_earlier_pass"] = 0

    remaining = len(officers)
    for o in officers:
        fail = first_failing_gate(
            o,
            slot,
            cfg,
            state=state,
            member_role=member_role,
            in_anchor_pass=in_anchor_pass,
        )
        if fail is not None:
            drops[fail.gate] += 1
        elif o.id in taken_ids:
            drops["taken_earlier_pass"] += 1

    # Construct cumulative funnel list matching §4.7
    funnel: list[tuple[str, int]] = [("station_actual", remaining)]
    cur = remaining
    for gid in GATE_IDS:
        cur -= drops[gid]
        funnel.append((gid, max(0, cur)))
    cur -= drops["taken_earlier_pass"]
    funnel.append(("taken_earlier_pass", max(0, cur)))

    dominant_gate = max(drops.items(), key=lambda kv: (kv[1], kv[0]))[0]
    if drops[dominant_gate] == 0:
        dominant_gate = "NO_ELIGIBLE_CANDIDATE"

    suggestions: list[str] = []
    if anchor_status_note:
        suggestions.append(f"assign understudy ({anchor_status_note})")
    if dominant_gate in ("G1", "G2", "G3", "G4", "G5", "G6", "G9", "G10", "G12"):
        suggestions.append("harvest_candidates from nearby surplus station")
    if is_forceable(dominant_gate):
        relax_map = {
            "G7": "max_consecutive_nights / max_nights_per_week",
            "G11": "weekly_off_per_7d / coff_expiry_days",
            "G13": "wpc_night",
            "G14": "anchor_release",
        }
        suggestions.append(
            f"soft-rule override with reason (key: {relax_map.get(dominant_gate, dominant_gate)})"
        )
    if dominant_gate == "taken_earlier_pass":
        suggestions.append("run 2-hop domino relief or reprioritize lower-criticality slot")
    if not suggestions:
        suggestions.append("harvest_candidates from nearby surplus station")

    root_cause: Mapping[str, Any] = {
        "funnel": funnel,
        "drops": {k: v for k, v in drops.items() if v > 0},
        "dominant": dominant_gate,
        "member_role": member_role,
    }
    return Unfilled(
        slot_id=slot.id,
        tpl_code=slot.tpl_code,
        block_id=slot.block_id,
        start=slot.start,
        end=slot.end,
        criticality=slot.criticality,
        root_cause=root_cause,
        dominant_gate=dominant_gate,
        suggestions=tuple(suggestions),
        member_role=member_role,
    )
