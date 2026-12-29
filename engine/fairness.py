"""Normalized fairness scoring, deterministic tie-breaking, and Gini metric.

Formula (§4.4):
    S(o, s) = w_L*(1 - L_hat) + w_N*(1 - N_hat)*[s.is_night]
              + w_R*(1 - R_hat) + w_C*(1 - C_hat)
              + w_K*K + w_E*E

IMPORTANT: override_burden is NEVER a score input (forensics/radar only).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Sequence

from .rules import RuleConfig
from .strain import effective_su
from .types import Officer, SlotSpec

_EPS = 1e-9
_EPOCH_MIN = datetime(1970, 1, 1)


@dataclass(frozen=True)
class ScoredCandidate:
    """Eligibility-filtered officer with normalized fairness score and term breakdown."""

    officer: Officer
    score: float
    terms: dict[str, float]  # weighted contribution per term L,N,R,C,K,E
    raw_terms: dict[str, float]  # raw unnormalized features
    tie_break: tuple[datetime, float, str, str]


def _normalize(values: Sequence[float]) -> list[float]:
    if not values:
        return []
    lo = min(values)
    hi = max(values)
    denom = (hi - lo) + _EPS
    if hi - lo <= _EPS:
        return [0.0 for _ in values]
    return [(v - lo) / denom for v in values]


def _jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not b:
        return 0.0
    union = a | b
    if not union:
        return 0.0
    return len(a & b) / len(union)


def _get_su(officer: Officer, cfg: RuleConfig, state: Any | None) -> float:
    if state is not None and hasattr(state, "decayed_su"):
        val = float(state.decayed_su(officer.id))
        if val > 0.0:
            return val
    return effective_su(officer.history, cfg)


def _get_su_28d(officer: Officer, state: Any | None) -> float:
    if state is not None and hasattr(state, "su_28d"):
        return float(state.su_28d(officer.id))
    return float(officer.history.su_28d)


def _get_nights(officer: Officer, state: Any | None) -> float:
    if state is not None and hasattr(state, "nights_28d"):
        return float(state.nights_28d(officer.id))
    return float(officer.history.nights_28d)


def _get_repeats(officer: Officer, tpl_code: str, state: Any | None) -> float:
    if state is not None and hasattr(state, "repeats"):
        return float(state.repeats(officer.id, tpl_code))
    return float(officer.history.repeats.get(tpl_code, 0))


def _get_coff_escrow(officer: Officer, state: Any | None) -> float:
    if state is not None and hasattr(state, "coff_escrow"):
        return float(state.coff_escrow(officer.id))
    return float(officer.history.coff_escrow)


def _get_last_assigned(officer: Officer, tpl_code: str, state: Any | None) -> datetime:
    if state is not None and hasattr(state, "last_assigned_same_tpl"):
        dt = state.last_assigned_same_tpl(officer.id, tpl_code)
        if dt is not None:
            return dt.replace(tzinfo=None) if dt.tzinfo else dt
    dt = officer.history.last_assigned_same_tpl.get(tpl_code)
    if dt is not None:
        return dt.replace(tzinfo=None) if dt.tzinfo else dt
    return _EPOCH_MIN


def score_candidates(
    candidates: Sequence[Officer],
    slot: SlotSpec,
    cfg: RuleConfig,
    state: Any | None = None,
) -> list[ScoredCandidate]:
    """Score and deterministically sort eligible candidates (best first)."""
    if not candidates:
        return []

    w = cfg.weights
    w_l = float(w.get("L", 0.30))
    w_n = float(w.get("N", 0.25))
    w_r = float(w.get("R", 0.20))
    w_c = float(w.get("C", 0.10))
    w_k = float(w.get("K", 0.10))
    w_e = float(w.get("E", 0.05))

    raw_l = [_get_su(o, cfg, state) for o in candidates]
    raw_n = [_get_nights(o, state) for o in candidates]
    raw_r = [_get_repeats(o, slot.tpl_code, state) for o in candidates]
    # Higher C-OFF escrow / rest debt => higher C_hat => lower (1 - C_hat) => less likely to be rostered
    raw_c = [_get_coff_escrow(o, state) for o in candidates]

    hat_l = _normalize(raw_l)
    hat_n = _normalize(raw_n)
    hat_r = _normalize(raw_r)
    hat_c = _normalize(raw_c)

    pref_skills = slot.preferred_skills or slot.skill_req
    exp_cap = max(float(cfg.exp_cap_years), _EPS)

    scored: list[ScoredCandidate] = []
    for idx, o in enumerate(candidates):
        t_l = round(w_l * (1.0 - hat_l[idx]), 6)
        t_n = round(w_n * (1.0 - hat_n[idx]), 6) if slot.is_night else 0.0
        t_r = round(w_r * (1.0 - hat_r[idx]), 6)
        t_c = round(w_c * (1.0 - hat_c[idx]), 6)
        k_val = _jaccard(o.skills, pref_skills)
        t_k = round(w_k * k_val, 6)
        e_val = min(o.service_yrs / exp_cap, 1.0) if slot.wants_experience else 0.0
        t_e = round(w_e * e_val, 6)

        total = round(t_l + t_n + t_r + t_c + t_k + t_e, 6)
        tb = (
            _get_last_assigned(o, slot.tpl_code, state),
            _get_su_28d(o, state),
            o.belt_no,
            o.id,
        )
        scored.append(
            ScoredCandidate(
                officer=o,
                score=total,
                terms={"L": t_l, "N": t_n, "R": t_r, "C": t_c, "K": t_k, "E": t_e},
                raw_terms={
                    "su": raw_l[idx],
                    "nights_28d": raw_n[idx],
                    "repeats": raw_r[idx],
                    "coff_escrow": raw_c[idx],
                    "skill_fit": round(k_val, 4),
                    "exp_fit": round(e_val, 4),
                },
                tie_break=tb,
            )
        )

    scored.sort(key=lambda sc: (-sc.score, sc.tie_break))
    return scored


def gini(values: Sequence[float]) -> float:
    """Compute standard non-negative Gini coefficient in [0, 1]."""
    non_neg = sorted(max(0.0, float(v)) for v in values)
    n = len(non_neg)
    if n == 0:
        return 0.0
    total = sum(non_neg)
    if total <= _EPS:
        return 0.0
    weighted_sum = sum((i + 1) * v for i, v in enumerate(non_neg))
    g = (2.0 * weighted_sum) / (n * total) - (n + 1.0) / n
    return round(max(0.0, min(1.0, g)), 6)
