"""Tests for engine.fairness and engine.pairing."""

from __future__ import annotations

from datetime import date, timedelta

from engine.fairness import gini, score_candidates
from engine.pairing import (
    dow_tag,
    is_dual_charge_pair,
    is_hg_barred,
    is_paired_slot,
    is_women_post,
    scale_court_headcount,
    validate_pair,
)
from engine.rules import RuleConfig
from engine.types import SlotSpec

from .conftest import BASE_DT, make_officer


def test_fairness_score_escrow_and_no_override_burden_leak() -> None:
    cfg = RuleConfig()
    a = make_officer("PC-A", su_28d=10.0, nights_28d=1, coff_escrow=0, override_burden=-50.0)
    b = make_officer("PC-B", su_28d=10.0, nights_28d=1, coff_escrow=3, override_burden=99.0)
    slot = SlotSpec(
        id="n1",
        tpl_code="SENTRY_N",
        start=BASE_DT + timedelta(hours=12),
        end=BASE_DT + timedelta(hours=24),
        is_night=True,
    )
    ranked = score_candidates([b, a], slot, cfg)
    assert ranked[0].officer.id == "PC-A"
    assert ranked[0].terms["C"] > ranked[1].terms["C"]

    # Mutating override_burden must produce IDENTICAL scores and order
    a2 = make_officer("PC-A", su_28d=10.0, nights_28d=1, coff_escrow=0, override_burden=999.0)
    b2 = make_officer("PC-B", su_28d=10.0, nights_28d=1, coff_escrow=3, override_burden=-999.0)
    ranked2 = score_candidates([b2, a2], slot, cfg)
    assert [r.officer.id for r in ranked2] == [r.officer.id for r in ranked]
    assert [r.score for r in ranked2] == [r.score for r in ranked]


def test_gini_metric() -> None:
    assert gini([]) == 0.0
    assert gini([0.0, 0.0, 0.0]) == 0.0
    assert gini([10.0, 10.0, 10.0, 10.0]) == 0.0
    assert 0.4 < gini([0.0, 0.0, 0.0, 100.0]) <= 0.76


def test_pairing_physics_and_bars() -> None:
    cfg = RuleConfig()
    nb = SlotSpec(
        id="nb1",
        tpl_code="NB1",
        start=BASE_DT + timedelta(hours=12),
        end=BASE_DT + timedelta(hours=24),
        is_night=True,
    )
    assert is_paired_slot(nb, cfg)
    assert is_women_post("AKKA_PADE", cfg)
    assert is_hg_barred("SENTRY_N", cfg)
    assert is_dual_charge_pair("GM_BEAT", "LO_ASST", cfg)

    pc = make_officer("PC-1823", rank="PC")
    hg1 = make_officer("HG-196", rank="HG", aux=True)
    hg2 = make_officer("HG-62", rank="HG", aux=True)

    assert validate_pair(pc, hg1, nb, cfg)[0] is True
    assert validate_pair(pc, None, nb, cfg)[0] is False  # never solo
    assert validate_pair(hg1, hg2, nb, cfg)[0] is False  # never 2 HG
    assert validate_pair(hg1, pc, nb, cfg)[0] is False  # wrong order

    erss = SlotSpec(
        id="erss1",
        tpl_code="ERSS",
        start=BASE_DT,
        end=BASE_DT + timedelta(hours=12),
    )
    drv = make_officer("PC-1729", rank="PC", skills=frozenset({"DRIVER"}))
    nodrv = make_officer("PC-1871", rank="PC")
    hc = make_officer("HC-409", rank="HC")
    assert validate_pair(drv, hc, erss, cfg)[0] is True
    assert validate_pair(nodrv, hc, erss, cfg)[0] is False


def test_court_scaling_confirmed_defaults() -> None:
    cfg = RuleConfig()
    # August 2026: Sat 1st=SAT1, Sun 2nd=SUN, Sat 8th=SAT2, Sat 15th=SAT3(holiday), Sat 22nd=SAT4
    assert dow_tag(date(2026, 8, 2)) == "SUN"
    assert dow_tag(date(2026, 8, 8)) == "SAT2"
    assert dow_tag(date(2026, 8, 22)) == "SAT4"
    assert dow_tag(date(2026, 8, 15), {"2026-08-15"}) == "HOLIDAY"

    assert scale_court_headcount(2, date(2026, 8, 2), cfg) == 0  # SUN=0
    assert scale_court_headcount(2, date(2026, 8, 8), cfg) == 0  # SAT2=0
    assert scale_court_headcount(2, date(2026, 8, 22), cfg) == 2  # SAT4=1
    assert scale_court_headcount(2, date(2026, 8, 15), cfg, is_holiday=True) == 0  # HOLIDAY=0
    assert scale_court_headcount(2, date(2026, 8, 4), cfg) == 2  # weekday=1
