"""Conservation invariant, D1–D4 drift detection, and Hypothesis property tests."""

from __future__ import annotations

from datetime import timedelta

import pytest

from engine.conservation import bucket_for_status, check_conservation, detect_drifts
from engine.passes import generate
from engine.rules import RuleConfig
from engine.types import (
    Assign,
    BUCKET_ABSENT,
    BUCKET_ACTIVE,
    BUCKET_AWAY,
    BUCKET_LEAVE_WOFF,
    BUCKET_RESERVE,
    BUCKET_REST,
    SlotSpec,
    StationSnapshot,
    StatusSpan,
)

from .conftest import BASE_DT, make_blocks, make_officer

hypothesis = pytest.importorskip("hypothesis")
from hypothesis import given, settings, strategies as st  # noqa: E402


def test_status_bucket_mapping() -> None:
    assert bucket_for_status("ACTIVE_DUTY") == BUCKET_ACTIVE
    assert bucket_for_status("POST_NIGHT_REST") == BUCKET_REST
    assert bucket_for_status("W_OFF") == BUCKET_LEAVE_WOFF
    assert bucket_for_status("CL") == BUCKET_LEAVE_WOFF
    assert bucket_for_status("C_OFF") == BUCKET_LEAVE_WOFF
    assert bucket_for_status("ABSENT") == BUCKET_ABSENT
    assert bucket_for_status("TRAINING") == BUCKET_AWAY
    assert bucket_for_status("OOD") == BUCKET_AWAY
    assert bucket_for_status("SPL_DUTY") == BUCKET_AWAY
    assert bucket_for_status("AVAILABLE") == BUCKET_RESERVE
    assert bucket_for_status("DUE_FROM_LEAVE") == BUCKET_RESERVE


def test_detect_drifts_d1_to_d4() -> None:
    cfg = RuleConfig()
    blk = make_blocks(BASE_DT, days=1)[0]
    o1 = make_officer("PSI-1", rank="PSI")  # D1 missing from buckets
    o2 = make_officer("HC-120", rank="HC")  # D2 double-booked without dual_charge
    o3 = make_officer(
        "CPC-1556",
        rank="PC",
        statuses=(StatusSpan("DUE_FROM_LEAVE", blk.start, blk.end),),
    )  # D3
    o4 = make_officer("PC-1174", rank="PC")  # D4 assigned but not in roll-call
    snap = StationSnapshot(
        1,
        (blk,),
        (o1, o2, o3, o4),
        (),
        cfg,
        BASE_DT,
        rollcall_ids=frozenset({"PSI-1", "HC-120", "CPC-1556"}),
    )
    buckets = {
        ("HC-120", blk.id): BUCKET_ACTIVE,
        ("CPC-1556", blk.id): BUCKET_ACTIVE,
        ("PC-1174", blk.id): BUCKET_ACTIVE,
    }
    assigns = (
        Assign("s1", "HC-120", blk.id, blk.start, blk.end, tpl_code="GM_BEAT"),
        Assign("s2", "HC-120", blk.id, blk.start, blk.end, tpl_code="LO_ASST"),
        Assign("s3", "CPC-1556", blk.id, blk.start, blk.end, tpl_code="CRIME"),
        Assign("s4", "PC-1174", blk.id, blk.start, blk.end, tpl_code="CRIME"),
    )
    report = check_conservation(snap, assigns, buckets)
    assert not report.ok
    assert report.delta > 0
    assert (blk.id, "PSI-1") in report.missing
    assert (blk.id, "HC-120") in report.double
    assert (blk.id, "CPC-1556") in report.unrecorded_transitions
    assert (blk.id, "PC-1174") in report.not_in_rollcall

    drifts = detect_drifts(snap, assigns, buckets)
    kinds = {d.kind for d in drifts}
    assert kinds == {"MISSING", "DOUBLE", "UNRECORDED_TRANSITION", "NOT_IN_ROLLCALL"}


@st.composite
def _random_snapshot(draw):
    n_reg = draw(st.integers(min_value=4, max_value=14))
    n_hg = draw(st.integers(min_value=0, max_value=3))
    n_days = draw(st.integers(min_value=1, max_value=2))
    blocks = make_blocks(BASE_DT, days=n_days)
    cfg = RuleConfig()

    officers = []
    for i in range(n_reg):
        rank = draw(st.sampled_from(["PSI", "ASI", "HC", "PC"]))
        gender = draw(st.sampled_from(["M", "F"]))
        su = draw(st.floats(min_value=0.0, max_value=40.0, allow_nan=False, allow_infinity=False))
        nights = draw(st.integers(min_value=0, max_value=6))
        status_choice = draw(st.sampled_from(["NONE", "CL", "W_OFF", "ABSENT", "TRAINING"]))
        statuses = ()
        if status_choice != "NONE":
            statuses = (StatusSpan(status_choice, BASE_DT, BASE_DT + timedelta(hours=12)),)
        burden = draw(st.floats(min_value=-50.0, max_value=50.0, allow_nan=False, allow_infinity=False))
        officers.append(
            make_officer(
                f"REG-{i:02d}",
                rank=rank,
                gender=gender,
                su_28d=su,
                nights_28d=nights,
                override_burden=burden,
                statuses=statuses,
            )
        )
    for i in range(n_hg):
        officers.append(make_officer(f"HG-{i:02d}", rank="HG", aux=True))

    slots = []
    for blk in blocks:
        n_slots = draw(st.integers(min_value=1, max_value=4))
        for j in range(n_slots):
            tpl = draw(st.sampled_from(["DAY_DUTY", "SENTRY_D", "COURT"] if not blk.is_night else ["SENTRY_N", "NB1"]))
            slots.append(
                SlotSpec(
                    id=f"{blk.id}:{tpl}:{j}",
                    tpl_code=tpl,
                    block_id=blk.id,
                    start=blk.start,
                    end=blk.end,
                    is_night=blk.is_night,
                    criticality="PAIRED" if tpl == "NB1" else ("CRITICAL_HANDOVER" if "SENTRY" in tpl else "GENERAL"),
                    allowed_ranks=frozenset({"PC", "HC", "HG"} if tpl == "NB1" else {"PC", "HC", "ASI"}),
                )
            )
    return StationSnapshot(1, blocks, tuple(officers), tuple(slots), cfg, BASE_DT)


@settings(max_examples=40, deadline=None)
@given(snap=_random_snapshot())
def test_property_conservation_determinism_and_no_double(snap: StationSnapshot) -> None:
    p1 = generate(snap)
    p2 = generate(snap)
    assert p1.hash == p2.hash
    assert p1.conservation.ok
    assert p1.conservation.delta == 0
    assert p1.conservation.missing == ()
    assert p1.conservation.double == ()
    assert p1.publishable is True

    # Verify sum of bucket counts equals actual non-aux count for every block
    actual_n = sum(1 for o in snap.officers if not o.aux)
    for blk in snap.blocks:
        blk_info = p1.conservation.per_block[blk.id]
        assert blk_info["actual"] == actual_n
        assert blk_info["bucketed"] == actual_n
        assert blk_info["delta"] == 0
