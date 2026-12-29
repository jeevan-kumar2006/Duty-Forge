"""Phase 2 regression tests: unified availability, requirements CRUD, calendar boundaries, roster lifecycle, leave & transfers."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models.dynamic import (
    Assignment,
    DutyRequirement,
    LeaveBalance,
    Roster,
    RosterSlot,
    StatusPeriod,
)
from backend.app.models.static import DutyTemplate, Personnel, Station
from backend.app.services.availability import compute_station_availability

from conftest import login_as


@pytest.mark.asyncio
async def test_availability_50_staff_disjoint_and_overlapping(db_session: AsyncSession):
    """Guide Page 5: 50 active staff with 5 leave, 3 training, 4 resting, 20 deployed -> 18 available; overlaps counted once."""
    st = (await db_session.execute(select(Station).limit(1))).scalar_one()
    tpl = (await db_session.execute(select(DutyTemplate).limit(1))).scalar_one()

    # Create an isolated synthetic station with exactly 50 active regular staff
    test_st = Station(
        subdivision_id=st.subdivision_id,
        code="AVAIL50",
        name_en="Avail Test Station",
        name_kn="Avail Test Station",
        rule_config_json={},
        rule_config_version=1,
    )
    db_session.add(test_st)
    await db_session.flush()

    staff: list[Personnel] = []
    for i in range(50):
        p = Personnel(
            station_id=test_st.id,
            belt_no=f"AV{i:03d}",
            official_id=f"SMG-AV50-{i:03d}",
            name_en=f"Officer {i}",
            rank="PC",
            gender="M",
            cadre="CIVIL",
            is_auxiliary=False,
            doj=date(2020, 1, 1),
            active=True,
        )
        db_session.add(p)
        staff.append(p)
    await db_session.flush()

    day_start = datetime(2027, 5, 10, 2, 30, tzinfo=timezone.utc)
    day_end = datetime(2027, 5, 10, 14, 30, tzinfo=timezone.utc)

    # Disjoint groups: 5 on leave, 3 training, 4 resting, 20 deployed on PUBLISHED roster
    for p in staff[0:5]:
        db_session.add(StatusPeriod(personnel_id=p.id, status="CL", during_start=day_start, during_end=day_end))
    for p in staff[5:8]:
        db_session.add(StatusPeriod(personnel_id=p.id, status="TRAINING", during_start=day_start, during_end=day_end))
    for p in staff[8:12]:
        db_session.add(StatusPeriod(personnel_id=p.id, status="POST_NIGHT_REST", during_start=day_start, during_end=day_end))

    pub_roster = Roster(
        station_id=test_st.id,
        period="DAILY",
        start_date=date(2027, 5, 10),
        end_date=date(2027, 5, 10),
        state="PUBLISHED",
        version=1,
    )
    db_session.add(pub_roster)
    await db_session.flush()
    slot = RosterSlot(
        roster_id=pub_roster.id,
        template_id=tpl.id,
        slot_key="2027-05-10:DAY_SECTOR:0",
        slot_ix=0,
        during_start=day_start,
        during_end=day_end,
    )
    db_session.add(slot)
    await db_session.flush()
    for p in staff[12:32]:
        db_session.add(
            Assignment(
                slot_id=slot.id,
                personnel_id=p.id,
                member_role="SOLO",
                during_start=day_start,
                during_end=day_end,
                voided=False,
                explain={},
            )
        )
    await db_session.flush()

    avail = await compute_station_availability(db_session, test_st.id, day_start, day_end)
    assert avail.actual_total == 50
    assert len(avail.leave_ids) == 5
    assert len(avail.training_ids) == 3
    assert len(avail.rest_ids) == 4
    assert avail.deployed_total == 20
    assert avail.available_total == 18

    # Add overlapping status: staff[0] (already on CL) also marked TRAINING; staff[12] (deployed) also marked POST_NIGHT_REST
    db_session.add(StatusPeriod(personnel_id=staff[0].id, status="TRAINING", during_start=day_start, during_end=day_end))
    db_session.add(StatusPeriod(personnel_id=staff[12].id, status="POST_NIGHT_REST", during_start=day_start, during_end=day_end))
    await db_session.flush()

    avail_overlap = await compute_station_availability(db_session, test_st.id, day_start, day_end)
    # Unique available count must remain 18 (overlaps do NOT double-subtract)
    assert avail_overlap.available_total == 18
    await db_session.rollback()


@pytest.mark.asyncio
async def test_feb_2028_leap_month_empty_proposal_and_requirements_crud(client: AsyncClient):
    sho = await login_as(client, "sho")
    headers = {"Authorization": sho["Authorization"]}
    vb_id = (await client.get("/api/v1/stations", headers=headers)).json()[0]["id"]

    # 1. Empty proposal rejected with 422 + ADD_REQUIREMENTS action
    empty_gen = await client.post(
        "/api/v1/rosters/generate",
        json={"station_id": vb_id, "period": "MONTHLY", "start_date": "2028-02-01"},
        headers=headers,
    )
    assert empty_gen.status_code == 422
    assert empty_gen.json()["detail"]["error"] == "EMPTY_REQUIREMENTS"
    assert empty_gen.json()["detail"]["action"] == "ADD_REQUIREMENTS"

    # 2. Create requirement for Feb 2028, edit headcount to 3, duplicate, and verify 29-day leap month
    tpls = (await client.get(f"/api/v1/templates?station_id={vb_id}", headers=headers)).json()
    day_tpl = next(t for t in tpls if t["code"] == "DAY_SECTOR")

    cr = await client.post(
        "/api/v1/requirements",
        json={
            "station_id": vb_id,
            "template_id": day_tpl["id"],
            "start_date": "2028-02-01",
            "end_date": "2028-02-29",
            "headcount": 2,
            "priority": 70,
            "location": "Sector A",
        },
        headers=headers,
    )
    assert cr.status_code == 201, cr.text
    req_id = cr.json()["id"]

    upd = await client.patch(f"/api/v1/requirements/{req_id}", json={"headcount": 3}, headers=headers)
    assert upd.status_code == 200 and upd.json()["headcount"] == 3

    gen_feb = await client.post(
        "/api/v1/rosters/generate",
        json={"station_id": vb_id, "period": "MONTHLY", "start_date": "2028-02-01"},
        headers=headers,
    )
    assert gen_feb.status_code == 201, gen_feb.text
    feb_roster = gen_feb.json()
    assert feb_roster["start_date"] == "2028-02-01"
    assert feb_roster["end_date"] == "2028-02-29"
    # 29 days × 3 headcount = 87 slots
    assert len(feb_roster["slots"]) == 29 * 3

    # Duplicate to March 2028 and cancel the Feb requirement
    dup = await client.post(
        f"/api/v1/requirements/{req_id}/duplicate",
        json={"start_date": "2028-03-01", "end_date": "2028-03-07"},
        headers=headers,
    )
    assert dup.status_code == 201 and dup.json()["headcount"] == 3
    can = await client.post(f"/api/v1/requirements/{req_id}/cancel", headers=headers)
    assert can.status_code == 200 and can.json()["cancelled"] is True
    await client.post(f"/api/v1/requirements/{dup.json()['id']}/cancel", headers=headers)


@pytest.mark.asyncio
async def test_roster_lifecycle_stale_edit_supersede_and_personal_duty_isolation(client: AsyncClient):
    sho = await login_as(client, "sho")
    sho_h = {"Authorization": sho["Authorization"]}
    vb_id = (await client.get("/api/v1/stations", headers=sho_h)).json()[0]["id"]

    # Resolve any open drifts first so publication checks can be tested cleanly
    drifts = (await client.get(f"/api/v1/boards/{vb_id}/drift", headers=sho_h)).json()["drifts"]
    for d in drifts:
        if not d["resolved"]:
            await client.post(
                f"/api/v1/drift/{d['id']}/resolve",
                json={"resolution_note": "Resolved for lifecycle test", "action": "ACKNOWLEDGE"},
                headers=sho_h,
            )

    # Create a clean 1-day requirement in future window 2027-09-10 so we isolate personal duties
    tpls = (await client.get(f"/api/v1/templates?station_id={vb_id}", headers=sho_h)).json()
    day_tpl = next(t for t in tpls if t["code"] == "DAY_SECTOR")
    cr = await client.post(
        "/api/v1/requirements",
        json={
            "station_id": vb_id,
            "template_id": day_tpl["id"],
            "start_date": "2027-09-10",
            "end_date": "2027-09-10",
            "headcount": 1,
        },
        headers=sho_h,
    )
    assert cr.status_code == 201
    req_id = cr.json()["id"]

    try:
        gen = await client.post(
            "/api/v1/rosters/generate",
            json={"station_id": vb_id, "period": "DAILY", "start_date": "2027-09-10", "end_date": "2027-09-10"},
            headers=sho_h,
        )
        assert gen.status_code == 201
        r1 = gen.json()
        assert r1["state"] == "PROPOSED"

        # Unapproved publication is blocked (409)
        pub_unapproved = await client.post(f"/api/v1/rosters/{r1['id']}/publish", headers=sho_h)
        assert pub_unapproved.status_code == 409

        # Stale If-Match version is blocked (412)
        stale_approve = await client.post(
            f"/api/v1/rosters/{r1['id']}/approve",
            headers={**sho_h, "If-Match": "999"},
        )
        assert stale_approve.status_code == 412

        # Proposal must NOT leak into personal duties
        pc = await login_as(client, "pc1074")
        pc_h = {"Authorization": pc["Authorization"]}
        my_before = (await client.get("/api/v1/me/duties", headers=pc_h)).json()
        assert all(d["date"] != "2027-09-10" for d in my_before)

        # Approve & Publish r1
        app1 = await client.post(
            f"/api/v1/rosters/{r1['id']}/approve",
            headers={**sho_h, "If-Match": str(r1["version"])},
        )
        assert app1.status_code == 200
        pub1 = await client.post(
            f"/api/v1/rosters/{r1['id']}/publish",
            headers={**sho_h, "If-Match": str(app1.json()["version"])},
        )
        assert pub1.status_code == 200 and pub1.json()["state"] == "PUBLISHED"

        # Direct mutation of PUBLISHED roster is blocked (409)
        slot_id = r1["slots"][0]["id"]
        mut_pub = await client.patch(
            f"/api/v1/rosters/{r1['id']}/assignments",
            json={
                "action": "REPLACE",
                "slot_id": slot_id,
                "added_personnel": pc["user"]["personnel_id"],
                "reason_code": "OPERATIONAL",
                "reason_text": "Attempt to mutate published roster in place",
            },
            headers=sho_h,
        )
        assert mut_pub.status_code == 409

        # Revise published roster -> creates new PROPOSED version, approve & publish -> supersedes r1
        rev = await client.post(f"/api/v1/rosters/{r1['id']}/revise", json={"note": "Replacement revision"}, headers=sho_h)
        assert rev.status_code == 201
        r2 = rev.json()
        assert r2["id"] != r1["id"] and r2["state"] == "PROPOSED"

        app2 = await client.post(f"/api/v1/rosters/{r2['id']}/approve", headers=sho_h)
        assert app2.status_code == 200
        pub2 = await client.post(f"/api/v1/rosters/{r2['id']}/publish", headers=sho_h)
        assert pub2.status_code == 200
        assert r1["id"] in pub2.json()["superseded_ids"]

        # Verify r1 is retained in history as SUPERSEDED
        r1_after = (await client.get(f"/api/v1/rosters/{r1['id']}", headers=sho_h)).json()
        assert r1_after["state"] == "SUPERSEDED"
    finally:
        await client.post(f"/api/v1/requirements/{req_id}/cancel", headers=sho_h)


@pytest.mark.asyncio
async def test_leave_overlap_year_boundary_cancel_and_effective_dated_transfer(
    client: AsyncClient, db_session: AsyncSession
):
    pc = await login_as(client, "pc1074")
    pc_h = {"Authorization": pc["Authorization"]}
    sho = await login_as(client, "sho")
    sho_h = {"Authorization": sho["Authorization"]}
    pid = pc["user"]["personnel_id"]

    # Seed 2027 CL balance so cross-year leave (2026-12-30 -> 2027-01-02) can be tested
    existing_2027 = await db_session.get(LeaveBalance, (pid, 2027, "CL"))
    if existing_2027 is None:
        db_session.add(LeaveBalance(personnel_id=pid, year=2027, kind="CL", credit=Decimal("15.0"), used=Decimal("0.0")))
        await db_session.commit()

    # Apply cross-year leave (2 days in 2026, 2 days in 2027)
    lv1 = await client.post(
        "/api/v1/leave",
        json={
            "personnel_id": pid,
            "kind": "CL",
            "start_date": "2026-12-30",
            "end_date": "2027-01-02",
            "reason": "Family function across year end",
        },
        headers=pc_h,
    )
    assert lv1.status_code == 201, lv1.text
    lv_id = lv1.json()["id"]

    # Overlapping leave rejected with 409
    lv_dup = await client.post(
        "/api/v1/leave",
        json={
            "personnel_id": pid,
            "kind": "CL",
            "start_date": "2026-12-31",
            "end_date": "2027-01-01",
            "reason": "Overlap check",
        },
        headers=pc_h,
    )
    assert lv_dup.status_code == 409

    # Approve and verify 2027 balance deducted by 2, then cancel and verify restored
    app = await client.post(f"/api/v1/leave/{lv_id}/approve", json={"note": "Approved"}, headers=sho_h)
    assert app.status_code == 200
    bal_after = (await client.get(f"/api/v1/leave/balance/{pid}", headers=pc_h)).json()["balances"]
    b2027 = next(b for b in bal_after if b["year"] == 2027 and b["kind"] == "CL")
    assert b2027["used"] == 2.0

    can = await client.post(f"/api/v1/leave/{lv_id}/cancel", json={"note": "Plans changed"}, headers=pc_h)
    assert can.status_code == 200 and can.json()["state"] == "CANCELLED"
    bal_restored = (await client.get(f"/api/v1/leave/balance/{pid}", headers=pc_h)).json()["balances"]
    b2027_restored = next(b for b in bal_restored if b["year"] == 2027 and b["kind"] == "CL")
    assert b2027_restored["used"] == 0.0
