"""Unit tests for every single gate G1–G14 and hard vs soft override validation."""

from __future__ import annotations

from datetime import datetime, timedelta

from engine.gates import (
    HARD_GATES,
    SOFT_GATES,
    check_gates,
    first_failing_gate,
    is_forceable,
    is_hard_gate,
    validate_override,
)
from engine.rules import RuleConfig
from engine.types import Assign, SlotSpec, StatusSpan

from .conftest import BASE_DT, make_officer


def _day_slot(**kwargs) -> SlotSpec:
    defaults = dict(
        id="slot-1",
        tpl_code="DAY_DUTY",
        block_id="B1",
        start=BASE_DT,
        end=BASE_DT + timedelta(hours=12),
        is_night=False,
        allowed_ranks=frozenset({"PC", "HC"}),
    )
    defaults.update(kwargs)
    return SlotSpec(**defaults)


def _night_slot(**kwargs) -> SlotSpec:
    defaults = dict(
        id="slot-n",
        tpl_code="NB1",
        block_id="BN",
        start=BASE_DT + timedelta(hours=12),
        end=BASE_DT + timedelta(hours=24),
        is_night=True,
        allowed_ranks=frozenset({"PC", "HC", "HG"}),
    )
    defaults.update(kwargs)
    return SlotSpec(**defaults)


def test_hard_vs_soft_classification() -> None:
    assert "G1" in HARD_GATES and not is_forceable("G1")
    assert "G5" in HARD_GATES and is_hard_gate("G5")
    assert "G6" in HARD_GATES and not is_forceable("G6")
    assert "G12" in HARD_GATES and not is_forceable("G12")
    assert SOFT_GATES == frozenset({"G7", "G11", "G13", "G14"})
    for g in SOFT_GATES:
        assert is_forceable(g)


def test_g1_status_overlap() -> None:
    cfg = RuleConfig()
    o = make_officer(
        "PC-1",
        statuses=(StatusSpan("CL", BASE_DT, BASE_DT + timedelta(hours=24)),),
    )
    fail = first_failing_gate(o, _day_slot(), cfg)
    assert fail is not None and fail.gate == "G1" and "CL" in fail.reason


def test_g2_rank_and_service_years() -> None:
    cfg = RuleConfig()
    o = make_officer("PC-1", rank="PC", service_yrs=2.0)
    slot = _day_slot(allowed_ranks=frozenset({"ASI", "PSI"}))
    fail = first_failing_gate(o, slot, cfg)
    assert fail is not None and fail.gate == "G2"

    slot2 = _day_slot(min_service_yrs=5.0)
    fail2 = first_failing_gate(o, slot2, cfg)
    assert fail2 is not None and fail2.gate == "G2"


def test_g3_women_post() -> None:
    cfg = RuleConfig()
    m = make_officer("PC-M", gender="M")
    f = make_officer("WPC-F", gender="F")
    slot = _day_slot(tpl_code="AKKA_PADE")
    fail = first_failing_gate(m, slot, cfg)
    assert fail is not None and fail.gate == "G3"
    assert first_failing_gate(f, slot, cfg) is None


def test_g4_skill_requirement() -> None:
    cfg = RuleConfig()
    o = make_officer("PC-1", skills=frozenset())
    slot = _day_slot(tpl_code="COMPUTER", skill_req=frozenset({"CCTNS"}))
    fail = first_failing_gate(o, slot, cfg)
    assert fail is not None and fail.gate == "G4" and "CCTNS" in fail.reason


def test_g5_min_rest_hours() -> None:
    cfg = RuleConfig()
    o = make_officer("PC-1", last_shift_end=BASE_DT - timedelta(hours=6))
    fail = first_failing_gate(o, _day_slot(), cfg)
    assert fail is not None and fail.gate == "G5"


def test_g6_post_night_rest() -> None:
    cfg = RuleConfig()
    o = make_officer("PC-1", last_night_end=BASE_DT - timedelta(hours=2))
    # G5 would also fail at 2h; configure min_rest_hours=1 to isolate G6
    cfg2 = RuleConfig(min_rest_hours=1, post_night_rest_hours=12)
    fail = first_failing_gate(o, _day_slot(), cfg2)
    assert fail is not None and fail.gate == "G6"


def test_g7_consecutive_nights_and_weekly_cap() -> None:
    cfg = RuleConfig()
    o = make_officer("PC-1", consec_nights=3)
    slot = _night_slot(tpl_code="SENTRY_N", allowed_ranks=frozenset({"PC"}))
    fail = first_failing_gate(o, slot, cfg)
    assert fail is not None and fail.gate == "G7" and fail.severity == "SOFT"

    o2 = make_officer("PC-2", consec_nights=1, nights_7d=3)
    fail2 = first_failing_gate(o2, slot, cfg)
    assert fail2 is not None and fail2.gate == "G7"


def test_g8_overlap_and_dual_charge_exception() -> None:
    cfg = RuleConfig()
    o = make_officer("HC-120", rank="HC")
    existing = [
        Assign(
            slot_id="existing-1",
            officer_id="HC-120",
            block_id="B1",
            start=BASE_DT,
            end=BASE_DT + timedelta(hours=12),
            tpl_code="GM_BEAT",
        )
    ]
    blocked = first_failing_gate(
        o, _day_slot(tpl_code="COURT"), cfg, existing_assignments=existing
    )
    assert blocked is not None and blocked.gate == "G8"

    allowed = first_failing_gate(
        o, _day_slot(tpl_code="LO_ASST"), cfg, existing_assignments=existing
    )
    assert allowed is None


def test_g9_hg_barred_and_no_solo() -> None:
    cfg = RuleConfig()
    hg = make_officer("HG-196", rank="HG", aux=True)
    sentry = _day_slot(tpl_code="SENTRY_D", allowed_ranks=frozenset({"PC", "HG"}))
    fail = first_failing_gate(hg, sentry, cfg)
    assert fail is not None and fail.gate == "G9"

    general = _day_slot(tpl_code="DAY_DUTY", allowed_ranks=frozenset({"PC", "HG"}))
    fail2 = first_failing_gate(hg, general, cfg, member_role="SOLO")
    assert fail2 is not None and fail2.gate == "G9"


def test_g10_out_station_transit_buffer() -> None:
    cfg = RuleConfig()
    o = make_officer(
        "PC-1073",
        statuses=(
            StatusSpan(
                "SPL_DUTY",
                BASE_DT - timedelta(hours=24),
                BASE_DT - timedelta(hours=10),
                out_station=True,
                location="Kundapura",
            ),
        ),
    )
    # Kundapura buffer is 16h; gap is 10h
    cfg2 = RuleConfig(min_rest_hours=1)
    fail = first_failing_gate(o, _day_slot(), cfg2)
    assert fail is not None and fail.gate == "G10" and "Kundapura" in fail.reason


def test_g11_weekly_off_due() -> None:
    cfg = RuleConfig()
    o = make_officer("PC-1", woffs_in_7d=0, weekly_off_due=True)
    fail = first_failing_gate(o, _day_slot(), cfg)
    assert fail is not None and fail.gate == "G11" and fail.severity == "SOFT"


def test_g12_composition_never_2hg_never_solo() -> None:
    cfg = RuleConfig()
    hg1 = make_officer("HG-1", rank="HG", aux=True)
    hg2 = make_officer("HG-2", rank="HG", aux=True)
    pc = make_officer("PC-1", rank="PC")
    nb = _night_slot(tpl_code="NB1")

    res_solo = check_gates(pc, nb, cfg, member_role="SOLO")
    assert any(r.gate == "G12" and not r.passed for r in res_solo)

    res_2hg = check_gates(hg1, nb, cfg, member_role="PARTNER", partner=hg2)
    assert any(r.gate == "G12" and not r.passed for r in res_2hg)

    res_ok = check_gates(pc, nb, cfg, member_role="LEAD", partner=hg1)
    assert all(r.passed for r in res_ok if r.gate == "G12")


def test_g13_wpc_night_norms() -> None:
    cfg = RuleConfig()
    wpc = make_officer("WPC-1582", rank="PC", gender="F")
    slot = _night_slot(tpl_code="SENTRY_N", allowed_ranks=frozenset({"PC"}))
    fail = first_failing_gate(wpc, slot, cfg)
    assert fail is not None and fail.gate == "G13" and fail.severity == "SOFT"


def test_g14_anchor_shield() -> None:
    cfg = RuleConfig()
    hc = make_officer("HC-06", rank="HC", pins={"SW_ASW": "ANCHOR"})
    fail = first_failing_gate(hc, _day_slot(tpl_code="COURT"), cfg)
    assert fail is not None and fail.gate == "G14" and fail.severity == "SOFT"
    assert first_failing_gate(hc, _day_slot(tpl_code="SW_ASW"), cfg) is None


def test_validate_override_hard_block_vs_soft_force() -> None:
    cfg = RuleConfig()
    hg1 = make_officer("HG-1", rank="HG", aux=True)
    hg2 = make_officer("HG-2", rank="HG", aux=True)
    nb = _night_slot(tpl_code="NB1")
    ov_hard = validate_override(hg1, nb, cfg, member_role="PARTNER", partner=hg2)
    assert not ov_hard.ok
    assert not ov_hard.forceable
    assert any(v.gate == "G12" for v in ov_hard.hard_violations)

    pc_tired = make_officer("PC-1", consec_nights=3)
    sentry_n = _night_slot(tpl_code="SENTRY_N", allowed_ranks=frozenset({"PC"}))
    ov_soft = validate_override(pc_tired, sentry_n, cfg)
    assert not ov_soft.ok
    assert ov_soft.forceable
    assert any(v.gate == "G7" for v in ov_soft.soft_violations)
    assert not ov_soft.hard_violations
