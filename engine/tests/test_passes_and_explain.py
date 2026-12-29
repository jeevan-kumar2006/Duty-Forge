"""Tests for engine.passes and engine.explain (Passes 0–4, anchor shield, explain JSON, funnel, determinism)."""

from __future__ import annotations

from datetime import datetime, timedelta

from engine.passes import generate, replacements
from engine.rules import RuleConfig
from engine.types import Block, ENGINE_VERSION, SlotSpec, StationSnapshot, StatusSpan

from .conftest import BASE_DT, make_blocks, make_officer, make_station_60


def test_generate_determinism_and_conservation(station_60: StationSnapshot) -> None:
    p1 = generate(station_60)
    p2 = generate(station_60)
    assert p1.hash == p2.hash
    assert p1.engine_version == ENGINE_VERSION
    assert p1.conservation.ok
    assert p1.conservation.delta == 0
    assert p1.publishable is True
    assert p1.metrics.filled_slots > 0

    # Shuffled officer/slot order must produce identical proposal hash
    shuffled = StationSnapshot(
        station_id=station_60.station_id,
        blocks=tuple(reversed(station_60.blocks)),
        officers=tuple(reversed(station_60.officers)),
        slots=tuple(reversed(station_60.slots)),
        cfg=station_60.cfg,
        as_of=station_60.as_of,
        rule_config_version=station_60.rule_config_version,
    )
    p3 = generate(shuffled)
    assert p3.hash == p1.hash


def test_pass1_anchor_retained_and_understudy_fallback() -> None:
    cfg = RuleConfig()
    blk = make_blocks(BASE_DT, days=1)[0]
    anchor = make_officer("HC-06", rank="HC", skills=frozenset({"SW"}), pins={"SW_ASW": "ANCHOR"})
    under = make_officer("PC-1266", rank="PC", skills=frozenset({"SW"}), pins={"SW_ASW": "UNDERSTUDY"})
    other = make_officer("PC-999", rank="PC")
    slot = SlotSpec(
        id="sw1",
        tpl_code="SW_ASW",
        block_id=blk.id,
        start=blk.start,
        end=blk.end,
        criticality="PINNED",
        allowed_ranks=frozenset({"HC", "PC"}),
        skill_req=frozenset({"SW"}),
    )

    snap1 = StationSnapshot(1, (blk,), (anchor, under, other), (slot,), cfg, BASE_DT)
    prop1 = generate(snap1)
    assert len(prop1.assignments) == 1
    assert prop1.assignments[0].officer_id == "HC-06"
    assert prop1.assignments[0].source == "ENGINE"
    assert prop1.assignments[0].pass_no == 1

    # Put anchor on CL -> understudy covers
    anchor_leave = make_officer(
        "HC-06",
        rank="HC",
        skills=frozenset({"SW"}),
        pins={"SW_ASW": "ANCHOR"},
        statuses=(StatusSpan("CL", blk.start, blk.end),),
    )
    snap2 = StationSnapshot(1, (blk,), (anchor_leave, under, other), (slot,), cfg, BASE_DT)
    prop2 = generate(snap2)
    assert len(prop2.assignments) == 1
    assert prop2.assignments[0].officer_id == "PC-1266"
    assert prop2.assignments[0].source == "UNDERSTUDY"
    assert "HC-06" in prop2.assignments[0].explain["anchor_note"]


def test_pass3_night_beat_never_solo_or_2hg() -> None:
    cfg = RuleConfig()
    blk = make_blocks(BASE_DT, days=1)[1]  # NIGHT block
    pc = make_officer("PC-1", rank="PC")
    hg1 = make_officer("HG-1", rank="HG", aux=True)
    nb = SlotSpec(
        id="nb1",
        tpl_code="NB1",
        block_id=blk.id,
        start=blk.start,
        end=blk.end,
        is_night=True,
        criticality="PAIRED",
        allowed_ranks=frozenset({"PC", "HC", "HG"}),
    )

    # Valid pair: PC + HG
    snap_ok = StationSnapshot(1, (blk,), (pc, hg1), (nb,), cfg, BASE_DT)
    p_ok = generate(snap_ok)
    assert len(p_ok.assignments) == 2
    roles = {a.member_role: a.officer_id for a in p_ok.assignments}
    assert roles == {"LEAD": "PC-1", "PARTNER": "HG-1"}

    # No HG -> unfilled (never solo!)
    snap_no_hg = StationSnapshot(1, (blk,), (pc,), (nb,), cfg, BASE_DT)
    p_no_hg = generate(snap_no_hg)
    assert len(p_no_hg.assignments) == 0
    assert len(p_no_hg.unfilled) == 1
    assert p_no_hg.unfilled[0].member_role == "PARTNER"

    # Two HG, no PC -> unfilled (never 2 HG!)
    hg2 = make_officer("HG-2", rank="HG", aux=True)
    snap_2hg = StationSnapshot(1, (blk,), (hg1, hg2), (nb,), cfg, BASE_DT)
    p_2hg = generate(snap_2hg)
    assert len(p_2hg.assignments) == 0
    assert len(p_2hg.unfilled) == 1


def test_explain_json_schema_and_runner_ups(station_60: StationSnapshot) -> None:
    prop = generate(station_60)
    assert len(prop.assignments) > 0
    sample = next(a for a in prop.assignments if a.tpl_code == "SENTRY_D")
    exp = sample.explain
    for key in (
        "v",
        "pass",
        "slot",
        "gates",
        "score",
        "terms",
        "features",
        "runner_ups",
        "rule_config_version",
        "engine_version",
        "snapshot_hash",
    ):
        assert key in exp, f"missing explain key {key}"
    assert exp["v"] == 1
    assert set(exp["terms"].keys()) == {"L", "N", "R", "C", "K", "E"}
    assert len(exp["runner_ups"]) == 2
    for ru in exp["runner_ups"]:
        assert "id" in ru and "score" in ru and "delta" in ru and "why_lost" in ru


def test_unfilled_root_cause_funnel() -> None:
    cfg = RuleConfig()
    blk = make_blocks(BASE_DT, days=1)[0]
    officers = (
        make_officer("PC-1", rank="PC", statuses=(StatusSpan("CL", blk.start, blk.end),)),
        make_officer("PC-2", rank="PC", statuses=(StatusSpan("TRAINING", blk.start, blk.end),)),
        make_officer("PC-3", rank="PC"),
    )
    slot = SlotSpec(
        id="court-1",
        tpl_code="COURT",
        block_id=blk.id,
        start=blk.start,
        end=blk.end,
        criticality="STATUTORY",
        allowed_ranks=frozenset({"ASI", "PSI"}),
    )
    prop = generate(StationSnapshot(1, (blk,), officers, (slot,), cfg, BASE_DT))
    assert len(prop.unfilled) == 1
    uf = prop.unfilled[0]
    assert uf.dominant_gate == "G1"  # 2 dropped on G1 vs 1 on G2
    assert uf.root_cause["funnel"][0] == ("station_actual", 3)
    assert len(uf.suggestions) >= 1


def test_court_scaling_in_generate() -> None:
    cfg = RuleConfig()
    # Sunday 2026-08-02 -> SUN=0 (skipped); Saturday 2026-08-22 -> SAT4=1 (kept)
    sun = Block("SUN_D", "DAY", datetime(2026, 8, 2, 8, 0), datetime(2026, 8, 2, 20, 0), False)
    sat2 = Block("SAT2_D", "DAY", datetime(2026, 8, 8, 8, 0), datetime(2026, 8, 8, 20, 0), False)
    sat4 = Block("SAT4_D", "DAY", datetime(2026, 8, 22, 8, 0), datetime(2026, 8, 22, 20, 0), False)
    pc = make_officer("PC-1", rank="PC")
    slots = (
        SlotSpec("c_sun", "COURT", sun.start, sun.end, block_id=sun.id, court_scaling=True, allowed_ranks=frozenset({"PC"})),
        SlotSpec("c_sat2", "COURT", sat2.start, sat2.end, block_id=sat2.id, court_scaling=True, allowed_ranks=frozenset({"PC"})),
        SlotSpec("c_sat4", "COURT", sat4.start, sat4.end, block_id=sat4.id, court_scaling=True, allowed_ranks=frozenset({"PC"})),
    )
    prop = generate(StationSnapshot(1, (sun, sat2, sat4), (pc,), slots, cfg, sun.start))
    assigned_slots = [a.slot_id for a in prop.assignments]
    assert assigned_slots == ["c_sat4"]
    assert len(prop.unfilled) == 0


def test_replacements_helper(station_60: StationSnapshot) -> None:
    prop = generate(station_60)
    sentry_a = next(a for a in prop.assignments if a.tpl_code == "SENTRY_D")
    cands = replacements(station_60, prop, sentry_a.slot_id, exclude_ids=frozenset({sentry_a.officer_id}))
    assert len(cands) >= 1
    assert all(c["officer_id"] != sentry_a.officer_id for c in cands)
