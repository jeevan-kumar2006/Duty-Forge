"""Pure-Python per-officer × per-slot explainability narrator (plain English & Kannada, zero DB/HTTP)."""
from __future__ import annotations

from typing import Any, Dict, List, Sequence

from .fairness import score_candidates
from .gates import check_gates
from .pairing import get_composition
from .types import (
    Assign,
    GateResult,
    Officer,
    RosterProposal,
    SlotOfficerEvaluation,
    SlotSpec,
    StationSnapshot,
)

_GATE_PLAIN_EN: dict[str, str] = {
    "G1": "Unavailable (Leave / Training / Absent / Off)",
    "G2": "Rank does not match this post",
    "G3": "Missing required skill",
    "G4": "Women-only post requirement",
    "G5": "Needs minimum rest after previous shift",
    "G6": "Needs post-night recovery rest",
    "G7": "Consecutive night shift limit reached",
    "G8": "Already assigned to an overlapping duty",
    "G9": "Home Guard not permitted on this post",
    "G10": "Transit recovery buffer after out-station duty",
    "G11": "Weekly night shift cap reached",
    "G12": "Paired post role mismatch (Regular PC/HC vs Home Guard)",
    "G13": "Women constable night shift norm",
    "G14": "Reserved for Fixed Station Post (Continuity Anchor)",
}

_GATE_PLAIN_KN: dict[str, str] = {
    "G1": "ಲಭ್ಯವಿಲ್ಲ (ರಜೆ / ತರಬೇತಿ / ಗೈರು / ವಾರದ ರಜೆ)",
    "G2": "ಈ ಕರ್ತವ್ಯಕ್ಕೆ ಹುದ್ದೆ ಹೊಂದಿಕೆಯಾಗುತ್ತಿಲ್ಲ",
    "G3": "ಅಗತ್ಯ ಕೌಶಲ್ಯ ಲಭ್ಯವಿಲ್ಲ",
    "G4": "ಮಹಿಳಾ ಸಿಬ್ಬಂದಿ ಮೀಸಲು ಕರ್ತವ್ಯ",
    "G5": "ಹಿಂದಿನ ಪಾಳಿಯ ನಂತರ ಕನಿಷ್ಠ ವಿಶ್ರಾಂತಿ ಅಗತ್ಯ",
    "G6": "ರಾತ್ರಿ ಕರ್ತವ್ಯದ ನಂತರ ವಿಶ್ರಾಂತಿ ಅಗತ್ಯ",
    "G7": "ಸತತ ರಾತ್ರಿ ಪಾಳಿ ಮಿತಿ ತಲುಪಿದೆ",
    "G8": "ಇದೇ ಸಮಯದಲ್ಲಿ ಬೇರೆ ಕರ್ತವ್ಯಕ್ಕೆ ನಿಯೋಜಿತರಾಗಿದ್ದಾರೆ",
    "G9": "ಈ ಕರ್ತವ್ಯಕ್ಕೆ ಹೋಂ ಗಾರ್ಡ್ ಅವಕಾಶವಿಲ್ಲ",
    "G10": "ಹೊರಠಾಣೆ ಕರ್ತವ್ಯದ ನಂತರ ಪ್ರಯಾಣ ವಿಶ್ರಾಂತಿ",
    "G11": "ವಾರದ ರಾತ್ರಿ ಪಾಳಿ ಮಿತಿ ತಲುಪಿದೆ",
    "G12": "ಜೋಡಿ ಕರ್ತವ್ಯದ ಪಾತ್ರ ಹೊಂದಿಕೆಯಾಗುತ್ತಿಲ್ಲ",
    "G13": "ಮಹಿಳಾ ಪೇದೆ ರಾತ್ರಿ ಪಾಳಿ ನಿಯಮ",
    "G14": "ನಿಗದಿತ ಠಾಣಾ ಹುದ್ದೆಗೆ ಮೀಸಲಾಗಿದೆ",
}


def _plain_gate(gr: GateResult) -> dict[str, str]:
    return {
        "gate": gr.gate,
        "label": _GATE_PLAIN_EN.get(gr.gate, gr.gate),
        "label_kn": _GATE_PLAIN_KN.get(gr.gate, gr.gate),
        "detail": gr.reason,
        "severity": gr.severity,
    }


def _narrate_excluded(off: Officer, slot: SlotSpec, hard_fails: Sequence[GateResult]) -> tuple[str, str]:
    top = hard_fails[0]
    label_en = _GATE_PLAIN_EN.get(top.gate, top.gate)
    label_kn = _GATE_PLAIN_KN.get(top.gate, top.gate)
    en = f"Not eligible — {label_en}: {top.reason}."
    kn = f"ಅರ್ಹರಲ್ಲ — {label_kn} ({top.reason})."
    return en, kn


def _narrate_selected(
    off: Officer,
    slot: SlotSpec,
    score: float,
    su_28d: float,
    station_avg_su: float,
    nights_28d: int,
    assign: Assign,
) -> tuple[str, str]:
    if assign.source == "UNDERSTUDY":
        en = f"Selected (Fixed Post Backup): Designated understudy for {slot.tpl_code} while primary anchor is unavailable."
        kn = f"ಆಯ್ಕೆಯಾಗಿದೆ (ನಿಗದಿತ ಹುದ್ದೆ ಬದಲಿ): ಮುಖ್ಯ ಅಧಿಕಾರಿ ಲಭ್ಯವಿಲ್ಲದ ಕಾರಣ {slot.tpl_code} ಕರ್ತವ್ಯಕ್ಕೆ ನಿಯೋಜಿಸಲಾಗಿದೆ."
        return en, kn
    if assign.pass_no == 1:
        en = f"Selected (Fixed Station Post): Designated continuity anchor for {slot.tpl_code}."
        kn = f"ಆಯ್ಕೆಯಾಗಿದೆ (ನಿಗದಿತ ಠಾಣಾ ಹುದ್ದೆ): {slot.tpl_code} ಕರ್ತವ್ಯದ ನಿಗದಿತ ಅಧಿಕಾರಿ."
        return en, kn

    load_cmp = (
        f"lower 28-day workload ({su_28d:.1f} vs station avg {station_avg_su:.1f})"
        if su_28d <= station_avg_su
        else f"28-day workload {su_28d:.1f} (station avg {station_avg_su:.1f})"
    )
    en = f"Selected (#1, score {score:.2f}): Eligible, rested, {load_cmp}, and {nights_28d} night shift(s) in 28 days."
    kn = f"ಆಯ್ಕೆಯಾಗಿದೆ (#1, ಅಂಕ {score:.2f}): ಅರ್ಹರು, ವಿಶ್ರಾಂತಿ ಪಡೆದಿದ್ದಾರೆ, 28 ದಿನದ ಕಾರ್ಯಭಾರ {su_28d:.1f} (ಠಾಣೆ ಸರಾಸರಿ {station_avg_su:.1f}), ರಾತ್ರಿ ಪಾಳಿ {nights_28d}."
    return en, kn


def _narrate_eligible_other(
    verdict: str,
    rank_pos: int,
    score: float,
    winner_score: float | None,
    su_28d: float,
    winner_su: float | None,
    nights_28d: int,
    soft_warns: Sequence[GateResult],
) -> tuple[str, str]:
    if verdict == "RECOMMENDED":
        diff_parts: List[str] = []
        if winner_su is not None and su_28d > winner_su + 0.1:
            diff_parts.append(f"higher 28-day workload ({su_28d:.1f} vs {winner_su:.1f})")
        if winner_score is not None and winner_score > score:
            diff_parts.append(f"score {score:.2f} vs winner {winner_score:.2f}")
        if soft_warns:
            diff_parts.append(_GATE_PLAIN_EN.get(soft_warns[0].gate, soft_warns[0].reason))
        detail = ", ".join(diff_parts) if diff_parts else f"28-day load {su_28d:.1f}, {nights_28d} nights"
        en = f"Recommended Backup (#{rank_pos}): Eligible and available; ranked behind #1 due to {detail}."
        kn = f"ಶಿಫಾರಸು ಮಾಡಿದ ಬದಲಿ (#{rank_pos}): ಅರ್ಹರು ಮತ್ತು ಲಭ್ಯವಿದ್ದಾರೆ; 28 ದಿನದ ಕಾರ್ಯಭಾರ {su_28d:.1f}, ಅಂಕ {score:.2f}."
        return en, kn

    reason_tail = (
        _GATE_PLAIN_EN.get(soft_warns[0].gate, soft_warns[0].reason)
        if soft_warns
        else f"higher 28-day workload ({su_28d:.1f}) and lower fairness priority"
    )
    en = f"Not Recommended (#{rank_pos}, score {score:.2f}): Eligible, but {reason_tail}."
    kn = f"ಶಿಫಾರಸು ಮಾಡಿಲ್ಲ (#{rank_pos}, ಅಂಕ {score:.2f}): ಅರ್ಹರಿದ್ದರೂ ಹೆಚ್ಚಿನ ಕಾರ್ಯಭಾರ ({su_28d:.1f}) ಅಥವಾ ನಿಯಮ ಎಚ್ಚರಿಕೆ ಇದೆ."
    return en, kn


def build_proposal_evaluations(
    snap: StationSnapshot,
    proposal: RosterProposal,
    *,
    state: Any = None,
) -> tuple[SlotOfficerEvaluation, ...]:
    """Compute a complete, officer-specific evaluation matrix across all slots and officers."""
    cfg = snap.cfg
    non_aux = [o for o in snap.officers if not o.aux]
    station_avg_su = (
        round(sum(float(o.history.su_28d) for o in non_aux) / len(non_aux), 2)
        if non_aux
        else 0.0
    )

    assigns_by_slot: Dict[str, List[Assign]] = {}
    for a in proposal.assignments:
        assigns_by_slot.setdefault(a.slot_id, []).append(a)

    all_assigns = list(proposal.assignments)
    evaluations: List[SlotOfficerEvaluation] = []

    for slot in snap.slots:
        slot_assigns = assigns_by_slot.get(slot.id, [])
        comp = get_composition(slot, cfg)
        roles_to_eval = [cm.role for cm in comp] if comp else ["SOLO"]
        other_assigns = [a for a in all_assigns if a.slot_id != slot.id]

        for role in roles_to_eval:
            chosen = next((a for a in slot_assigns if (a.member_role or "SOLO") == role), None)
            chosen_id = chosen.officer_id if chosen else None

            elig_officers: List[Officer] = []
            soft_by_oid: Dict[str, List[GateResult]] = {}
            excluded_rows: List[tuple[Officer, List[GateResult], List[GateResult]]] = []

            for off in snap.officers:
                if off.id == chosen_id:
                    elig_officers.append(off)
                    soft_by_oid[off.id] = []
                    continue
                gates = check_gates(
                    off,
                    slot,
                    cfg,
                    state=None,
                    member_role=role,
                    existing_assignments=other_assigns,
                )
                hard_fails = [g for g in gates if not g.passed and g.severity == "HARD"]
                soft_warns = [g for g in gates if not g.passed and g.severity == "SOFT"]
                if hard_fails:
                    excluded_rows.append((off, hard_fails, soft_warns))
                else:
                    elig_officers.append(off)
                    soft_by_oid[off.id] = soft_warns

            ranked = score_candidates(elig_officers, slot, cfg, state=None) if elig_officers else []
            # Ensure chosen officer is placed at rank #1 if selected (e.g., via Pass 1 Anchor)
            winner_sc = next((sc for sc in ranked if sc.officer.id == chosen_id), None)
            ordered = ([winner_sc] if winner_sc else []) + [sc for sc in ranked if sc.officer.id != chosen_id]
            winner_score = float(winner_sc.score) if winner_sc else (float(ordered[0].score) if ordered else None)
            winner_su = float(winner_sc.raw_terms.get("su", 0.0)) if winner_sc else None

            for idx, sc in enumerate(ordered, start=1):
                off = sc.officer
                su_val = round(float(sc.raw_terms.get("su", off.history.su_28d)), 2)
                nights_val = int(round(float(sc.raw_terms.get("nights_28d", off.history.nights_28d))))
                soft_w = soft_by_oid.get(off.id, [])

                if chosen is not None and off.id == chosen_id:
                    verdict = "SELECTED"
                    en, kn = _narrate_selected(
                        off, slot, float(sc.score), su_val, station_avg_su, nights_val, chosen
                    )
                elif idx <= 4 and not soft_w:
                    verdict = "RECOMMENDED"
                    en, kn = _narrate_eligible_other(
                        verdict, idx, float(sc.score), winner_score, su_val, winner_su, nights_val, soft_w
                    )
                else:
                    verdict = "NOT_RECOMMENDED"
                    en, kn = _narrate_eligible_other(
                        verdict, idx, float(sc.score), winner_score, su_val, winner_su, nights_val, soft_w
                    )

                evaluations.append(
                    SlotOfficerEvaluation(
                        slot_id=slot.id,
                        officer_id=off.id,
                        member_role=role,
                        verdict=verdict,
                        rank_position=idx,
                        total_score=round(float(sc.score), 4),
                        primary_reason_en=en,
                        primary_reason_kn=kn,
                        failed_hard_gates=(),
                        soft_warnings=tuple(_plain_gate(g) for g in soft_w),
                        score_factors={
                            "su_28d": su_val,
                            "station_avg_su": station_avg_su,
                            "nights_28d": nights_val,
                            "terms": {k: round(float(v), 4) for k, v in sc.terms.items()},
                        },
                    )
                )

            for off, hard_fails, soft_warns in excluded_rows:
                en, kn = _narrate_excluded(off, slot, hard_fails)
                evaluations.append(
                    SlotOfficerEvaluation(
                        slot_id=slot.id,
                        officer_id=off.id,
                        member_role=role,
                        verdict="EXCLUDED",
                        rank_position=None,
                        total_score=None,
                        primary_reason_en=en,
                        primary_reason_kn=kn,
                        failed_hard_gates=tuple(_plain_gate(g) for g in hard_fails),
                        soft_warnings=tuple(_plain_gate(g) for g in soft_warns),
                        score_factors={
                            "su_28d": round(float(off.history.su_28d), 2),
                            "station_avg_su": station_avg_su,
                            "nights_28d": int(off.history.nights_28d),
                        },
                    )
                )

    return tuple(evaluations)
