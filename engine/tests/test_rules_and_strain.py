"""Tests for engine.rules and engine.strain."""

from __future__ import annotations

from datetime import datetime

from engine.rules import RuleConfig
from engine.strain import burden_delta, decay_strain, effective_su, slot_strain_su
from engine.types import HistoryFeatures, SlotSpec


def test_rule_config_confirmed_defaults() -> None:
    cfg = RuleConfig()
    assert cfg.court_scaling == {"SUN": 0, "SAT2": 0, "SAT4": 1, "HOLIDAY": 0}
    assert cfg.min_rest_hours == 12
    assert cfg.post_night_rest_hours == 12
    assert cfg.max_consecutive_nights == 3
    assert cfg.max_nights_per_week == 3
    assert cfg.night_mult == 1.25
    assert cfg.holiday_mult == 1.15
    assert cfg.strain_decay == 0.9
    assert cfg.hg_solo_allowed is False
    assert cfg.override_reason_min_chars == 10
    assert abs(sum(cfg.weights.values()) - 1.0) < 1e-9


def test_rule_config_from_dict_roundtrip() -> None:
    cfg = RuleConfig.from_dict(
        {
            "min_rest_hours": 14,
            "court_scaling": {"SUN": 0, "SAT2": 0, "SAT4": 2, "HOLIDAY": 0},
            "transit_buffer_hours": {"default": 12, "by_location": {"Kundapura": 16, "Sagara": 14}},
            "wpc_night": {"allowed_posts": ["ERSS"], "latest_end": "21:30", "require_pair": True},
            "domino": {"max_hops": 2, "alpha": 1.5, "beta": 2.5, "gamma": 0.1},
        },
        version=4,
    )
    assert cfg.version == 4
    assert cfg.min_rest_hours == 14
    assert cfg.court_scaling["SAT4"] == 2
    assert cfg.court_scaling["SAT2"] == 0
    assert cfg.transit_buffer_hours("Kundapura") == 16
    assert cfg.transit_buffer_hours("Sagara") == 14
    assert cfg.transit_buffer_hours("Other") == 12
    assert cfg.wpc_night_latest_end == "21:30"
    assert cfg.domino_alpha == 1.5

    as_dict = cfg.to_dict()
    rebuilt = RuleConfig.from_dict(as_dict, version=4)
    assert rebuilt.to_dict() == as_dict


def test_strain_multipliers_and_decay() -> None:
    cfg = RuleConfig()
    s_day = SlotSpec(
        id="s1",
        tpl_code="COURT",
        start=datetime(2026, 7, 28, 8, 0),
        end=datetime(2026, 7, 28, 20, 0),
        is_night=False,
        is_holiday=False,
        strain_su=1.0,
    )
    s_night = SlotSpec(
        id="s2",
        tpl_code="NB1",
        start=datetime(2026, 7, 28, 20, 0),
        end=datetime(2026, 7, 29, 8, 0),
        is_night=True,
        is_holiday=False,
        strain_su=3.0,
    )
    s_night_hol = SlotSpec(
        id="s3",
        tpl_code="NB1",
        start=datetime(2026, 8, 15, 20, 0),
        end=datetime(2026, 8, 16, 8, 0),
        is_night=True,
        is_holiday=True,
        strain_su=3.0,
    )
    assert slot_strain_su(s_day, cfg) == 1.0
    assert slot_strain_su(s_night, cfg) == 3.75
    assert slot_strain_su(s_night_hol, cfg) == round(3.0 * 1.25 * 1.15, 4)

    assert decay_strain(10.0, 2.0, cfg, days_elapsed=1.0) == 11.0
    assert decay_strain(10.0, 0.0, cfg, days_elapsed=2.0) == 8.1

    h1 = HistoryFeatures(su_28d=20.0, decayed_su=0.0)
    h2 = HistoryFeatures(su_28d=20.0, decayed_su=14.5)
    assert effective_su(h1, cfg) == 20.0
    assert effective_su(h2, cfg) == 14.5

    added, removed = burden_delta(s_day, s_night, cfg)
    assert added == 3.75
    assert removed == 1.0
