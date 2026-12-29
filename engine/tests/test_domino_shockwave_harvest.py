"""Tests and <20ms p95 benchmarks for domino, shockwave, harvest, and bitsets."""

from __future__ import annotations

from datetime import timedelta
import math
import time

from engine.bitsets import build_bitset_index
from engine.domino import domino
from engine.harvest import harvest
from engine.passes import generate
from engine.rules import RuleConfig
from engine.shockwave import shockwave
from engine.types import (
    Assign,
    HarvestEvent,
    HarvestQuotaItem,
    RosterMetrics,
    RosterProposal,
    SlotSpec,
    StationSnapshot,
    StatusDelta,
    ConservationReport,
)

from .conftest import BASE_DT, make_blocks, make_officer, make_station_60


def _dummy_proposal(snap: StationSnapshot, assigns: tuple[Assign, ...]) -> RosterProposal:
    return RosterProposal(
        station_id=snap.station_id,
        assignments=assigns,
        unfilled=(),
        buckets={},
        conservation=ConservationReport(delta=0, ok=True),
        metrics=RosterMetrics(0.0, 0, len(assigns), len(assigns), 0, 0.0, 0.0),
        hash="dummy",
    )


def test_domino_0_1_2_hop_and_drop() -> None:
    cfg = RuleConfig()
    blk = make_blocks(BASE_DT, days=1)[0]
    s_crit = SlotSpec(
        "SENTRY_D",
        "SENTRY_D",
        blk.start,
        blk.end,
        block_id=blk.id,
        criticality="CRITICAL_HANDOVER",
        allowed_ranks=frozenset({"PC"}),
        skill_req=frozenset({"SENTRY"}),
    )
    s_mid = SlotSpec(
        "COURT",
        "COURT",
        blk.start,
        blk.end,
        block_id=blk.id,
        criticality="STATUTORY",
        allowed_ranks=frozenset({"PC"}),
        skill_req=frozenset({"COURT"}),
    )
    s_gen = SlotSpec(
        "DAY_DUTY",
        "DAY_DUTY",
        blk.start,
        blk.end,
        block_id=blk.id,
        criticality="GENERAL",
        allowed_ranks=frozenset({"PC"}),
    )

    # 0-hop: free reserve PC-R directly qualifies
    absent = make_officer("PC-A", skills=frozenset({"SENTRY"}))
    reserve = make_officer("PC-R", skills=frozenset({"SENTRY"}))
    snap0 = StationSnapshot(1, (blk,), (absent, reserve), (s_crit,), cfg, BASE_DT)
    prop0 = _dummy_proposal(snap0, (Assign("SENTRY_D", "PC-A", blk.id, blk.start, blk.end, tpl_code="SENTRY_D"),))
    plan0 = domino(snap0, prop0, s_crit, "PC-A")
    assert plan0 is not None and plan0.ok and plan0.hops == 0 and plan0.cost == 0.0

    # 1-hop: donor PC-B on COURT covers SENTRY_D; reserve PC-R covers COURT
    pc_b = make_officer("PC-B", skills=frozenset({"SENTRY", "COURT"}))
    pc_r1 = make_officer("PC-R", skills=frozenset({"COURT"}))
    snap1 = StationSnapshot(1, (blk,), (absent, pc_b, pc_r1), (s_crit, s_mid), cfg, BASE_DT)
    prop1 = _dummy_proposal(
        snap1,
        (
            Assign("SENTRY_D", "PC-A", blk.id, blk.start, blk.end, tpl_code="SENTRY_D"),
            Assign("COURT", "PC-B", blk.id, blk.start, blk.end, tpl_code="COURT"),
        ),
    )
    plan1 = domino(snap1, prop1, s_crit, "PC-A")
    assert plan1 is not None and plan1.ok and plan1.hops == 1
    assert len(plan1.moves) == 2

    # 2-hop: PC-B (COURT->SENTRY), PC-D (DAY_DUTY->COURT), reserve PC-E covers DAY_DUTY
    pc_b2 = make_officer("PC-B", skills=frozenset({"SENTRY", "COURT"}))
    pc_d = make_officer("PC-D", skills=frozenset({"COURT"}))
    pc_e = make_officer("PC-E")
    snap2 = StationSnapshot(1, (blk,), (absent, pc_b2, pc_d, pc_e), (s_crit, s_mid, s_gen), cfg, BASE_DT)
    prop2 = _dummy_proposal(
        snap2,
        (
            Assign("SENTRY_D", "PC-A", blk.id, blk.start, blk.end, tpl_code="SENTRY_D"),
            Assign("COURT", "PC-B", blk.id, blk.start, blk.end, tpl_code="COURT"),
            Assign("DAY_DUTY", "PC-D", blk.id, blk.start, blk.end, tpl_code="DAY_DUTY"),
        ),
    )
    plan2 = domino(snap2, prop2, s_crit, "PC-A")
    assert plan2 is not None and plan2.ok and plan2.hops == 2
    assert len(plan2.moves) == 3

    # 2-hop with GENERAL drop when no reserve exists
    snap2d = StationSnapshot(1, (blk,), (absent, pc_b2, pc_d), (s_crit, s_mid, s_gen), cfg, BASE_DT)
    plan2d = domino(snap2d, prop2, s_crit, "PC-A")
    assert plan2d is not None and plan2d.ok and plan2d.hops == 2
    assert "DAY_DUTY" in plan2d.dropped_slots


def test_shockwave_detects_cliff() -> None:
    cfg = RuleConfig()
    blocks = make_blocks(BASE_DT, days=3)
    pc1 = make_officer("PC-1")
    slots = (
        SlotSpec(
            "s1",
            "SENTRY_D",
            blocks[0].start,
            blocks[0].end,
            block_id=blocks[0].id,
            criticality="CRITICAL_HANDOVER",
            allowed_ranks=frozenset({"PC"}),
        ),
    )
    snap = StationSnapshot(1, blocks, (pc1,), slots, cfg, BASE_DT)
    report = shockwave(
        snap,
        [StatusDelta("PC-1", "CL", blocks[0].start, blocks[0].end)],
        horizon_hours=72,
    )
    assert not report.ok
    assert report.first_cliff is not None
    assert report.first_cliff.tpl_code == "SENTRY_D"
    assert report.first_cliff.new_slack == -1
    assert len(report.suggestions) >= 1


def test_harvest_skeleton_lock_and_unmet_explanation() -> None:
    s1 = make_station_60(station_id=1, days=1, surplus=False)
    s2 = make_station_60(station_id=2, days=1, surplus=True)  # Doddapete-style surplus
    event = HarvestEvent(
        name="Shivamogga Bandobast",
        start=BASE_DT,
        end=BASE_DT + timedelta(hours=6),
        quota=(HarvestQuotaItem("PC", 10), HarvestQuotaItem("HC", 2)),
        transit_hours=0,
    )
    plan = harvest([s1, s2], event)
    assert plan.ok
    assert len(plan.draws) == 12
    for sid, proof in plan.skeleton_proof.items():
        assert proof["skeleton_ok"] is True
        assert proof["remaining_free"] >= proof["skeleton_required"] + proof["floor_reserved"]

    # Requesting impossible quota reports unmet cleanly without breaching skeleton
    huge = HarvestEvent(
        name="Huge Event",
        start=BASE_DT,
        end=BASE_DT + timedelta(hours=6),
        quota=(HarvestQuotaItem("PC", 200),),
        transit_hours=0,
    )
    plan_huge = harvest([s1, s2], huge)
    assert not plan_huge.ok
    assert plan_huge.unmet["PC"] > 0
    assert "PC" in plan_huge.unmet_reasons
    for proof in plan_huge.skeleton_proof.values():
        assert proof["skeleton_ok"] is True


def _p95(samples: list[float]) -> float:
    ordered = sorted(samples)
    idx = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return ordered[idx]


def test_benchmark_shockwave_p95_under_20ms() -> None:
    snap = make_station_60(station_id=1, days=3)  # 60 officers × 72h
    idx = build_bitset_index(snap)
    deltas = [StatusDelta(f"S1-PC-00{i}", "CL", BASE_DT, BASE_DT + timedelta(days=2)) for i in (1, 2, 3)]
    # Warm-up
    shockwave(snap, deltas, horizon_hours=72, base_index=idx)
    times_ms: list[float] = []
    for _ in range(30):
        t0 = time.perf_counter()
        rep = shockwave(snap, deltas, horizon_hours=72, base_index=idx)
        times_ms.append((time.perf_counter() - t0) * 1000.0)
        assert rep.horizon_hours == 72
    p95 = _p95(times_ms)
    print(f"shockwave p95={p95:.3f}ms (max={max(times_ms):.3f}ms)")
    assert p95 < 20.0, f"shockwave p95 {p95:.3f}ms exceeded 20ms target"


def test_benchmark_harvest_p95_under_20ms() -> None:
    snaps = [make_station_60(station_id=i, days=1, surplus=(i == 2)) for i in range(1, 5)]
    indexes = {s.station_id: build_bitset_index(s) for s in snaps}
    event = HarvestEvent(
        name="District Bandobast",
        start=BASE_DT,
        end=BASE_DT + timedelta(hours=6),
        quota=(HarvestQuotaItem("PC", 10), HarvestQuotaItem("HC", 2)),
        transit_hours=2,
    )
    # Warm-up
    harvest(snaps, event, indexes=indexes)
    times_ms: list[float] = []
    for _ in range(30):
        t0 = time.perf_counter()
        plan = harvest(snaps, event, indexes=indexes)
        times_ms.append((time.perf_counter() - t0) * 1000.0)
        assert plan.ok
    p95 = _p95(times_ms)
    print(f"harvest p95={p95:.3f}ms (max={max(times_ms):.3f}ms)")
    assert p95 < 20.0, f"harvest p95 {p95:.3f}ms exceeded 20ms target"


def test_weekly_generate_under_2s() -> None:
    snap = make_station_60(station_id=1, days=7)
    t0 = time.perf_counter()
    prop = generate(snap)
    elapsed = time.perf_counter() - t0
    print(f"weekly generate={elapsed*1000:.1f}ms")
    assert elapsed < 2.0
    assert prop.conservation.ok
