"""Hard and soft constraint gates G1–G14 with per-gate reason strings."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Any, Mapping, Protocol, Sequence

from .pairing import (
    get_composition,
    is_dual_charge_pair,
    is_hg_barred,
    is_women_post,
    validate_pair,
)
from .rules import RuleConfig
from .strain import burden_delta
from .types import (
    GateResult,
    NON_AVAILABLE_STATUSES,
    Officer,
    OverrideValidation,
    SlotSpec,
)

GATE_IDS: tuple[str, ...] = tuple(f"G{i}" for i in range(1, 15))

# Confirmed policy: hard gates cannot be forced; soft rules may be flagged/forced
# with mandatory reason in the shell layer.
HARD_GATES: frozenset[str] = frozenset(
    {"G1", "G2", "G3", "G4", "G5", "G6", "G8", "G9", "G10", "G12"}
)
SOFT_GATES: frozenset[str] = frozenset({"G7", "G11", "G13", "G14"})


def gate_severity(gate_id: str) -> str:
    return "HARD" if gate_id in HARD_GATES else "SOFT"


def is_hard_gate(gate_id: str) -> bool:
    return gate_id in HARD_GATES


def is_forceable(gate_id: str) -> bool:
    return gate_id in SOFT_GATES


class OfficerRuntimeView(Protocol):
    """Optional dynamic runtime state passed during roster generation."""

    def last_shift_end(self, officer_id: str) -> datetime | None: ...
    def last_night_end(self, officer_id: str) -> datetime | None: ...
    def post_night_rest_until(self, officer_id: str) -> datetime | None: ...
    def consec_nights(self, officer_id: str) -> int: ...
    def nights_7d(self, officer_id: str) -> int: ...
    def assigned_windows(
        self, officer_id: str
    ) -> Sequence[tuple[datetime, datetime, str, str]]: ...
    def woffs_in_7d(self, officer_id: str) -> int: ...
    def coff_escrow(self, officer_id: str) -> int: ...
    def coff_earliest_expiry(self, officer_id: str) -> datetime | None: ...


@dataclass(frozen=True)
class _ExistingWindow:
    start: datetime
    end: datetime
    tpl_code: str
    slot_id: str


def _parse_hhmm(value: str) -> time:
    hh, mm = value.split(":", 1)
    return time(int(hh), int(mm))


def _get_last_shift_end(officer: Officer, state: Any | None) -> datetime | None:
    if state is not None and hasattr(state, "last_shift_end"):
        return state.last_shift_end(officer.id)
    return officer.history.last_shift_end


def _get_last_night_end(officer: Officer, state: Any | None) -> datetime | None:
    if state is not None and hasattr(state, "last_night_end"):
        return state.last_night_end(officer.id)
    return officer.history.last_night_end


def _get_post_night_rest_until(
    officer: Officer, cfg: RuleConfig, state: Any | None
) -> datetime | None:
    if state is not None and hasattr(state, "post_night_rest_until"):
        val = state.post_night_rest_until(officer.id)
        if val is not None:
            return val
    ln = _get_last_night_end(officer, state)
    if ln is not None:
        return ln + timedelta(hours=cfg.post_night_rest_hours)
    return None


def _get_consec_nights(officer: Officer, state: Any | None) -> int:
    if state is not None and hasattr(state, "consec_nights"):
        return int(state.consec_nights(officer.id))
    return int(officer.history.consec_nights)


def _get_nights_7d(officer: Officer, state: Any | None) -> int:
    if state is not None and hasattr(state, "nights_7d"):
        return int(state.nights_7d(officer.id))
    return int(officer.history.nights_7d)


def _get_existing_windows(
    officer: Officer,
    state: Any | None,
    existing_assignments: Sequence[Any],
) -> list[_ExistingWindow]:
    out: list[_ExistingWindow] = []
    if state is not None and hasattr(state, "assigned_windows"):
        for start, end, tpl_code, slot_id in state.assigned_windows(officer.id):
            out.append(_ExistingWindow(start, end, tpl_code, slot_id))
    for a in existing_assignments:
        if getattr(a, "officer_id", None) == officer.id:
            out.append(
                _ExistingWindow(
                    a.start,
                    a.end,
                    getattr(a, "tpl_code", ""),
                    getattr(a, "slot_id", ""),
                )
            )
    return out


def _member_spec(slot: SlotSpec, cfg: RuleConfig, member_role: str):
    comp = get_composition(slot, cfg)
    if not comp or member_role == "SOLO":
        return None
    for m in comp:
        if m.role == member_role:
            return m
    return None


def _eval_g1(officer: Officer, slot: SlotSpec) -> GateResult:
    for sp in officer.statuses:
        if sp.status in NON_AVAILABLE_STATUSES and sp.overlaps(slot.start, slot.end):
            loc = f" ({sp.location})" if sp.location else ""
            return GateResult(
                "G1",
                False,
                f"status {sp.status}{loc} overlaps {slot.start:%Y-%m-%d %H:%M}-{slot.end:%H:%M}",
                "HARD",
            )
    return GateResult("G1", True, "ok", "HARD")


def _eval_g2(
    officer: Officer, slot: SlotSpec, cfg: RuleConfig, member_role: str
) -> GateResult:
    mspec = _member_spec(slot, cfg, member_role)
    allowed = mspec.ranks if mspec is not None else slot.allowed_ranks
    if allowed and officer.rank not in allowed:
        return GateResult(
            "G2",
            False,
            f"rank {officer.rank} not in allowed {sorted(allowed)}",
            "HARD",
        )
    if slot.min_service_yrs > 0 and officer.service_yrs < slot.min_service_yrs:
        return GateResult(
            "G2",
            False,
            f"service {officer.service_yrs:.1f}y < min {slot.min_service_yrs:.1f}y",
            "HARD",
        )
    return GateResult("G2", True, f"rank {officer.rank} ok", "HARD")


def _eval_g3(officer: Officer, slot: SlotSpec, cfg: RuleConfig) -> GateResult:
    if is_women_post(slot, cfg) and officer.gender != "F":
        return GateResult(
            "G3",
            False,
            f"women post {slot.tpl_code} requires gender F (got {officer.gender})",
            "HARD",
        )
    if slot.gender_req and officer.gender != slot.gender_req:
        return GateResult(
            "G3",
            False,
            f"slot requires gender {slot.gender_req} (got {officer.gender})",
            "HARD",
        )
    return GateResult("G3", True, "ok", "HARD")


def _eval_g4(
    officer: Officer, slot: SlotSpec, cfg: RuleConfig, member_role: str
) -> GateResult:
    mspec = _member_spec(slot, cfg, member_role)
    req = mspec.skill_req if (mspec is not None and mspec.skill_req) else slot.skill_req
    if member_role == "PARTNER" and mspec is not None and not mspec.skill_req:
        req = frozenset()
    if req and not req.issubset(officer.skills):
        missing = sorted(req - officer.skills)
        return GateResult("G4", False, f"missing skills {missing}", "HARD")
    return GateResult("G4", True, "ok", "HARD")


def _eval_g5(
    officer: Officer, slot: SlotSpec, cfg: RuleConfig, state: Any | None
) -> GateResult:
    last_end = _get_last_shift_end(officer, state)
    if last_end is None or last_end > slot.start:
        # Active/future overlap is handled by G8; rest check applies after prior shift end.
        return GateResult("G5", True, "no prior shift", "HARD")
    rest_h = (slot.start - last_end).total_seconds() / 3600.0
    if rest_h < cfg.min_rest_hours - 1e-9:
        return GateResult(
            "G5",
            False,
            f"rest {rest_h:.1f}h < min {cfg.min_rest_hours}h",
            "HARD",
        )
    return GateResult("G5", True, f"rest {rest_h:.1f}h>={cfg.min_rest_hours}h", "HARD")


def _eval_g6(
    officer: Officer, slot: SlotSpec, cfg: RuleConfig, state: Any | None
) -> GateResult:
    pnr_until = _get_post_night_rest_until(officer, cfg, state)
    if pnr_until is not None and slot.start < pnr_until:
        ln = _get_last_night_end(officer, state)
        gap_h = (slot.start - ln).total_seconds() / 3600.0 if ln else 0.0
        # If the officer is actively starting before post-night rest ends (and not simultaneous)
        if ln is None or slot.start >= ln:
            return GateResult(
                "G6",
                False,
                f"post-night rest until {pnr_until:%Y-%m-%d %H:%M} (gap {gap_h:.1f}h < {cfg.post_night_rest_hours}h)",
                "HARD",
            )
    return GateResult("G6", True, "ok", "HARD")


def _eval_g7(
    officer: Officer, slot: SlotSpec, cfg: RuleConfig, state: Any | None
) -> GateResult:
    if not slot.is_night:
        return GateResult("G7", True, "day slot", "SOFT")
    consec = _get_consec_nights(officer, state)
    if consec >= cfg.max_consecutive_nights:
        return GateResult(
            "G7",
            False,
            f"consec nights {consec} >= cap {cfg.max_consecutive_nights}",
            "SOFT",
        )
    n7 = _get_nights_7d(officer, state)
    if n7 >= cfg.max_nights_per_week:
        return GateResult(
            "G7",
            False,
            f"nights/7d {n7} >= cap {cfg.max_nights_per_week}",
            "SOFT",
        )
    return GateResult("G7", True, f"consec {consec}<{cfg.max_consecutive_nights}", "SOFT")


def _eval_g8(
    officer: Officer,
    slot: SlotSpec,
    cfg: RuleConfig,
    state: Any | None,
    existing_assignments: Sequence[Any],
    dual_charge_allowed: frozenset[str],
) -> GateResult:
    windows = _get_existing_windows(officer, state, existing_assignments)
    for w in windows:
        if w.slot_id == slot.id:
            continue
        if w.start < slot.end and w.end > slot.start:
            if is_dual_charge_pair(w.tpl_code, slot.tpl_code, cfg) or (
                officer.id in dual_charge_allowed
            ):
                return GateResult(
                    "G8",
                    True,
                    f"dual_charge allowed ({w.tpl_code} + {slot.tpl_code})",
                    "HARD",
                )
            return GateResult(
                "G8",
                False,
                f"overlaps existing assignment {w.slot_id} ({w.tpl_code})",
                "HARD",
            )
    return GateResult("G8", True, "ok", "HARD")


def _eval_g9(
    officer: Officer, slot: SlotSpec, cfg: RuleConfig, member_role: str
) -> GateResult:
    if not officer.aux:
        return GateResult("G9", True, "regular rank", "HARD")
    if is_hg_barred(slot, cfg):
        return GateResult(
            "G9",
            False,
            f"HG/WHG barred from post {slot.tpl_code}",
            "HARD",
        )
    comp = get_composition(slot, cfg)
    if not comp and member_role == "SOLO" and not cfg.hg_solo_allowed:
        return GateResult(
            "G9",
            False,
            f"HG/WHG {officer.id} cannot hold SOLO post {slot.tpl_code}",
            "HARD",
        )
    if comp and member_role == "LEAD":
        return GateResult(
            "G9",
            False,
            f"HG/WHG {officer.id} cannot be LEAD on {slot.tpl_code}",
            "HARD",
        )
    return GateResult("G9", True, "HG partner ok", "HARD")


def _eval_g10(officer: Officer, slot: SlotSpec, cfg: RuleConfig) -> GateResult:
    for sp in officer.statuses:
        if not sp.out_station:
            continue
        if sp.status not in ("SPL_DUTY", "TRAINING", "OOD"):
            continue
        if sp.end <= slot.start:
            buf_h = cfg.transit_buffer_hours(sp.location)
            gap_h = (slot.start - sp.end).total_seconds() / 3600.0
            if gap_h < buf_h - 1e-9:
                loc = sp.location or "out-station"
                return GateResult(
                    "G10",
                    False,
                    f"transit buffer after {sp.status}({loc}): {gap_h:.1f}h < {buf_h}h",
                    "HARD",
                )
    return GateResult("G10", True, "ok", "HARD")


def _eval_g11(
    officer: Officer, slot: SlotSpec, cfg: RuleConfig, state: Any | None
) -> GateResult:
    if officer.history.weekly_off_due:
        woffs = (
            int(state.woffs_in_7d(officer.id))
            if state is not None and hasattr(state, "woffs_in_7d")
            else int(officer.history.woffs_in_7d)
        )
        if woffs < cfg.weekly_off_per_7d:
            return GateResult(
                "G11",
                False,
                f"weekly off due ({woffs} < {cfg.weekly_off_per_7d} in 7d)",
                "SOFT",
            )
    expiry = (
        state.coff_earliest_expiry(officer.id)
        if state is not None and hasattr(state, "coff_earliest_expiry")
        else officer.history.coff_earliest_expiry
    )
    escrow = (
        int(state.coff_escrow(officer.id))
        if state is not None and hasattr(state, "coff_escrow")
        else int(officer.history.coff_escrow)
    )
    if escrow > 0 and expiry is not None:
        days_left = (expiry - slot.start).total_seconds() / 86400.0
        if days_left <= 2.0 and slot.is_night:
            return GateResult(
                "G11",
                False,
                f"C-OFF escrow ({escrow}) expires in {max(0.0, days_left):.1f}d; avoid night",
                "SOFT",
            )
    return GateResult("G11", True, "ok", "SOFT")


def _eval_g12(
    officer: Officer,
    slot: SlotSpec,
    cfg: RuleConfig,
    member_role: str,
    partner: Officer | None,
) -> GateResult:
    comp = get_composition(slot, cfg)
    if not comp:
        if officer.aux and not cfg.hg_solo_allowed:
            return GateResult(
                "G12", False, f"HG/WHG {officer.id} cannot serve solo", "HARD"
            )
        return GateResult("G12", True, "ok", "HARD")

    if partner is not None:
        lead, part = (officer, partner) if member_role != "PARTNER" else (partner, officer)
        ok, msg = validate_pair(lead, part, slot, cfg)
        return GateResult("G12", ok, msg, "HARD")

    # Individual role check before pairing partner is picked
    mspec = _member_spec(slot, cfg, member_role)
    if mspec is None:
        if member_role == "SOLO":
            return GateResult(
                "G12",
                False,
                f"composite slot {slot.tpl_code} cannot be assigned SOLO",
                "HARD",
            )
        return GateResult("G12", False, f"unknown role {member_role}", "HARD")
    if mspec.aux and not officer.aux:
        return GateResult(
            "G12", False, f"{member_role} must be auxiliary HG", "HARD"
        )
    if not mspec.aux and officer.aux:
        return GateResult(
            "G12", False, f"{member_role} cannot be auxiliary HG", "HARD"
        )
    if officer.rank not in mspec.ranks:
        return GateResult(
            "G12",
            False,
            f"{member_role} rank {officer.rank} not in {sorted(mspec.ranks)}",
            "HARD",
        )
    return GateResult("G12", True, f"{member_role} role compatible", "HARD")


def _eval_g13(officer: Officer, slot: SlotSpec, cfg: RuleConfig) -> GateResult:
    if not slot.is_night or officer.gender != "F" or officer.aux:
        return GateResult("G13", True, "ok", "SOFT")
    if slot.tpl_code not in cfg.wpc_night_allowed_posts:
        return GateResult(
            "G13",
            False,
            f"WPC night norm: {slot.tpl_code} not in {sorted(cfg.wpc_night_allowed_posts)}",
            "SOFT",
        )
    # Check latest_end if configured on same day (skip full overnight shift end check if ERSS/allowed)
    latest = _parse_hhmm(cfg.wpc_night_latest_end)
    if slot.end.date() == slot.start.date() and slot.end.time() > latest:
        return GateResult(
            "G13",
            False,
            f"WPC night norm: end {slot.end:%H:%M} > latest {cfg.wpc_night_latest_end}",
            "SOFT",
        )
    if cfg.wpc_night_require_pair and not get_composition(slot, cfg):
        return GateResult(
            "G13",
            False,
            f"WPC night norm: {slot.tpl_code} requires paired duty",
            "SOFT",
        )
    return GateResult("G13", True, "WPC night ok", "SOFT")


def _eval_g14(
    officer: Officer, slot: SlotSpec, cfg: RuleConfig, *, in_anchor_pass: bool
) -> GateResult:
    if in_anchor_pass or cfg.anchor_release:
        return GateResult("G14", True, "ok", "SOFT")
    anchored_posts = [p for p, role in officer.pins.items() if role == "ANCHOR"]
    if not anchored_posts:
        return GateResult("G14", True, "not pinned", "SOFT")
    if slot.post_code in anchored_posts or slot.tpl_code in anchored_posts:
        return GateResult("G14", True, f"own anchor post {slot.post_code}", "SOFT")
    return GateResult(
        "G14",
        False,
        f"pinned anchor for {sorted(anchored_posts)} protected from {slot.tpl_code}",
        "SOFT",
    )


def check_gates(
    officer: Officer,
    slot: SlotSpec,
    cfg: RuleConfig,
    state: Any | None = None,
    *,
    member_role: str = "SOLO",
    partner: Officer | None = None,
    in_anchor_pass: bool = False,
    existing_assignments: Sequence[Any] = (),
    dual_charge_allowed: frozenset[str] = frozenset(),
    skip_gates: frozenset[str] = frozenset(),
) -> list[GateResult]:
    """Evaluate gates G1–G14 in order and return full list of GateResult."""
    evaluators = (
        ("G1", lambda: _eval_g1(officer, slot)),
        ("G2", lambda: _eval_g2(officer, slot, cfg, member_role)),
        ("G3", lambda: _eval_g3(officer, slot, cfg)),
        ("G4", lambda: _eval_g4(officer, slot, cfg, member_role)),
        ("G5", lambda: _eval_g5(officer, slot, cfg, state)),
        ("G6", lambda: _eval_g6(officer, slot, cfg, state)),
        ("G7", lambda: _eval_g7(officer, slot, cfg, state)),
        (
            "G8",
            lambda: _eval_g8(
                officer, slot, cfg, state, existing_assignments, dual_charge_allowed
            ),
        ),
        ("G9", lambda: _eval_g9(officer, slot, cfg, member_role)),
        ("G10", lambda: _eval_g10(officer, slot, cfg)),
        ("G11", lambda: _eval_g11(officer, slot, cfg, state)),
        ("G12", lambda: _eval_g12(officer, slot, cfg, member_role, partner)),
        ("G13", lambda: _eval_g13(officer, slot, cfg)),
        ("G14", lambda: _eval_g14(officer, slot, cfg, in_anchor_pass=in_anchor_pass)),
    )
    results: list[GateResult] = []
    for gid, fn in evaluators:
        if gid in skip_gates:
            results.append(GateResult(gid, True, "skipped", gate_severity(gid)))
        else:
            results.append(fn())
    return results


def first_failing_gate(
    officer: Officer,
    slot: SlotSpec,
    cfg: RuleConfig,
    state: Any | None = None,
    *,
    member_role: str = "SOLO",
    partner: Officer | None = None,
    in_anchor_pass: bool = False,
    existing_assignments: Sequence[Any] = (),
    dual_charge_allowed: frozenset[str] = frozenset(),
    skip_gates: frozenset[str] = frozenset(),
) -> GateResult | None:
    """Short-circuit evaluation returning the first failing GateResult, or None."""
    evaluators = (
        ("G1", lambda: _eval_g1(officer, slot)),
        ("G2", lambda: _eval_g2(officer, slot, cfg, member_role)),
        ("G3", lambda: _eval_g3(officer, slot, cfg)),
        ("G4", lambda: _eval_g4(officer, slot, cfg, member_role)),
        ("G5", lambda: _eval_g5(officer, slot, cfg, state)),
        ("G6", lambda: _eval_g6(officer, slot, cfg, state)),
        ("G7", lambda: _eval_g7(officer, slot, cfg, state)),
        (
            "G8",
            lambda: _eval_g8(
                officer, slot, cfg, state, existing_assignments, dual_charge_allowed
            ),
        ),
        ("G9", lambda: _eval_g9(officer, slot, cfg, member_role)),
        ("G10", lambda: _eval_g10(officer, slot, cfg)),
        ("G11", lambda: _eval_g11(officer, slot, cfg, state)),
        ("G12", lambda: _eval_g12(officer, slot, cfg, member_role, partner)),
        ("G13", lambda: _eval_g13(officer, slot, cfg)),
        ("G14", lambda: _eval_g14(officer, slot, cfg, in_anchor_pass=in_anchor_pass)),
    )
    for gid, fn in evaluators:
        if gid in skip_gates:
            continue
        res = fn()
        if not res.passed:
            return res
    return None


def validate_override(
    officer: Officer,
    slot: SlotSpec,
    cfg: RuleConfig,
    *,
    removed_slot: SlotSpec | None = None,
    member_role: str = "SOLO",
    partner: Officer | None = None,
    existing_assignments: Sequence[Any] = (),
    dual_charge_allowed: frozenset[str] = frozenset(),
) -> OverrideValidation:
    """Validate a manual override.

    Hard gate violations CANNOT be forced; soft rule violations may be forced
    with a mandatory reason in the shell layer.
    """
    results = check_gates(
        officer,
        slot,
        cfg,
        member_role=member_role,
        partner=partner,
        existing_assignments=existing_assignments,
        dual_charge_allowed=dual_charge_allowed,
    )
    hard = tuple(r for r in results if not r.passed and r.severity == "HARD")
    soft = tuple(r for r in results if not r.passed and r.severity == "SOFT")
    added_su, removed_su = burden_delta(removed_slot, slot, cfg)
    return OverrideValidation(
        ok=(not hard and not soft),
        hard_violations=hard,
        soft_violations=soft,
        forceable=(not hard and bool(soft)),
        burden_su_added=added_su,
        burden_su_removed=removed_su,
    )


def gates_summary_map(results: Sequence[GateResult]) -> Mapping[str, str]:
    """Compact dict for explain JSON (`gates` field)."""
    return {r.gate: r.reason for r in results}
