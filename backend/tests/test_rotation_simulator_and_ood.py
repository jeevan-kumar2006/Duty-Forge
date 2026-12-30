"""Regression tests for Rotation Engine, Capacity Weekly Offs (2+2+1), Live Simulator, and Out-of-District Deployments."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from engine import (
    Block,
    HistoryFeatures,
    Officer,
    RotationEntry,
    RuleConfig,
    SlotSpec,
    StationSnapshot,
    generate,
    run_acceptance_demo_suite,
)
from backend.app.models.dynamic import StatusPeriod
from backend.app.models.static import DutyTemplate


async def _login(client: AsyncClient, username: str) -> dict[str, str]:
    r = await client.post("/api/v1/auth/login", json={"username": username, "password": "Demo@2026"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_rotation_queue_determines_turn_deterministically():
    """Rotation determines whose turn it is: fewer completed turns goes first."""
    d0 = datetime(2027, 7, 1, 8, 0, tzinfo=timezone.utc)
    d1 = datetime(2027, 7, 1, 20, 0, tzinfo=timezone.utc)
    o1 = Officer(id="O1", rank="PC", belt_no="101", name="Alpha", history=HistoryFeatures(su_28d=5.0), station_id=1)
    o2 = Officer(id="O2", rank="PC", belt_no="102", name="Beta", history=HistoryFeatures(su_28d=25.0), station_id=1)
    slot = SlotSpec(
        id="2027-07-01:SENTRY_D:1:0",
        tpl_code="SENTRY_D",
        start=d0,
        end=d1,
        criticality="STATUTORY",
        allowed_ranks=frozenset(("PC",)),
        block_id="2027-07-01_DAY",
        post_code="SENTRY_D",
        slot_index=0,
    )
    # O1 already completed 3 turns; O2 has 0 turns -> O2 MUST be selected despite higher 28d SU
    queues = {
        "SENTRY_D": (
            RotationEntry(officer_id="O1", duty_code="SENTRY_D", rank="PC", queue_pos=1, completed_turns=3),
            RotationEntry(officer_id="O2", duty_code="SENTRY_D", rank="PC", queue_pos=2, completed_turns=0),
        )
    }
    snap = StationSnapshot(
        station_id=1,
        blocks=(Block(id="2027-07-01_DAY", code="DAY", start=d0, end=d1, is_night=False, date_iso="2027-07-01"),),
        officers=(o1, o2),
        slots=(slot,),
        cfg=RuleConfig(),
        as_of=d0,
        rotation_queues=queues,
    )
    prop = generate(snap)
    assert len(prop.assignments) == 1
    assert prop.assignments[0].officer_id == "O2"


def test_judges_acceptance_demo_suite_real_engine():
    suite = run_acceptance_demo_suite()
    assert suite["setup"]["pcs"] == 7
    assert suite["setup"]["mandatory_posts"] == 5
    assert suite["setup"]["baseline_covered"] == 5
    assert suite["weekly_off_stagger"].pattern == "2+2+1"
    assert suite["weekly_off_stagger"].ok is True
    assert suite["unexpected_leave"].ok is True
    assert suite["unexpected_leave"].preserved_assignments == 19
    assert suite["unexpected_leave"].changed_assignments == 1
    assert suite["external_deployments"].ok is True
    assert suite["external_deployments"].changed_assignments == 2
    assert suite["insufficient_replacements"].ok is False
    assert suite["insufficient_replacements"].uncovered_slots == 1


@pytest.mark.asyncio
async def test_live_simulator_and_judges_demo_endpoints(client: AsyncClient):
    sho_hdr = await _login(client, "sho")

    # 1. Resettable 90-second demo endpoint
    demo_res = await client.post("/api/v1/rotation/demo-scenario", headers=sho_hdr)
    assert demo_res.status_code == 200, demo_res.text
    data = demo_res.json()
    assert data["demo_mode"] is True
    assert data["weekly_off_stagger"]["pattern"] == "2+2+1"
    assert data["insufficient_replacements"]["uncovered_slots"] == 1

    # 2. Capacity-aware weekly-off plan on actual Station 1 data
    wo_res = await client.post(
        "/api/v1/rotation/weekly-off/plan",
        headers=sho_hdr,
        json={"station_id": 1, "start_date": "2026-12-30", "days": 7, "target_rank": "PC"},
    )
    assert wo_res.status_code == 200, wo_res.text
    assert wo_res.json()["requested_count"] > 0

    # 3. Live Rotation Simulator on actual Station 1 data (zero DB mutation)
    ppl = (await client.get("/api/v1/personnel?station_id=1", headers=sho_hdr)).json()
    pc = next(p for p in ppl if p["rank"] == "PC" and p["active"])
    sim_res = await client.post(
        "/api/v1/rotation/simulate",
        headers=sho_hdr,
        json={
            "station_id": 1,
            "start_date": "2026-12-30",
            "days": 3,
            "scenario_label": "Unexpected Leave Drill",
            "disruptions": [
                {"kind": "LEAVE", "officer_id": pc["id"], "start_date": "2026-12-30", "reason": "Medical"}
            ],
        },
    )
    assert sim_res.status_code == 200, sim_res.text
    sim_json = sim_res.json()
    assert len(sim_json["timeline"]) == 5
    assert sim_json["strength_before"]["total_regular"] > 0


@pytest.mark.asyncio
async def test_out_of_district_deployment_reserves_and_board_io_assistant(
    client: AsyncClient, db_session: AsyncSession
):
    sho_hdr = await _login(client, "sho")

    # Verify I&O Assistant correction
    lo_tpl = (await db_session.execute(select(DutyTemplate).where(DutyTemplate.code == "LO_ASST"))).scalar_one()
    assert lo_tpl.name_en == "I&O Assistant"

    ppl = (await client.get("/api/v1/personnel?station_id=1", headers=sho_hdr)).json()
    pc = next(p for p in ppl if p["rank"] == "PC" and p["active"] and not p["is_auxiliary"])

    dep_start = datetime(2027, 8, 10, 6, 0, tzinfo=timezone.utc)
    dep_end = datetime(2027, 8, 11, 18, 0, tzinfo=timezone.utc)

    # Create Out-of-District deployment
    create_res = await client.post(
        "/api/v1/deployments/out-of-district",
        headers=sho_hdr,
        json={
            "station_id": 1,
            "personnel_id": pc["id"],
            "kind": "SCHEDULED",
            "destination": "Bengaluru High Court Escort",
            "authority": "SP Shivamogga",
            "depart_at": dep_start.isoformat(),
            "return_at": dep_end.isoformat(),
            "travel_hours": 2,
            "recovery_hours": 12,
        },
    )
    assert create_res.status_code == 201, create_res.text
    dep_id = create_res.json()["id"]
    sp_id = create_res.json()["status_period_id"]

    # Linked StatusPeriod reserves officer across all systems
    sp = await db_session.get(StatusPeriod, sp_id)
    assert sp is not None and sp.status == "OUT_OF_DISTRICT" and sp.out_station is True

    # Overlapping external deployment for same officer MUST be rejected (409)
    overlap_res = await client.post(
        "/api/v1/deployments/out-of-district",
        headers=sho_hdr,
        json={
            "station_id": 1,
            "personnel_id": pc["id"],
            "kind": "EMERGENCY",
            "destination": "Mysuru Escort",
            "authority": "SP Shivamogga",
            "depart_at": (dep_start + timedelta(hours=4)).isoformat(),
            "return_at": (dep_end + timedelta(hours=4)).isoformat(),
            "travel_hours": 1,
            "recovery_hours": 8,
        },
    )
    assert overlap_res.status_code == 409

    # Strength Board reflects OUT_OF_DISTRICT officer on deployment date
    board_res = await client.get("/api/v1/stations/1/board?date=2027-08-10", headers=sho_hdr)
    assert board_res.status_code == 200
    away = board_res.json()["away_and_night_status"]
    assert any(a["id"] == pc["id"] and a["status"] == "OUT_OF_DISTRICT" for a in away)

    # Mark returned
    ret_res = await client.post(f"/api/v1/deployments/out-of-district/{dep_id}/return", headers=sho_hdr)
    assert ret_res.status_code == 200 and ret_res.json()["status"] == "COMPLETED"
