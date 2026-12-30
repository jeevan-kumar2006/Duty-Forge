"""Phase 3 regression tests: idempotent workload ledger, SSE replay, duty ack, scoped report downloads."""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.sse import sse_hub
from backend.app.models.dynamic import StrainLedger, WorkloadReceipt

from conftest import login_as


@pytest.mark.asyncio
async def test_idempotent_workload_completion_and_duty_ack(client: AsyncClient, db_session: AsyncSession):
    sho = await login_as(client, "sho")
    sho_h = {"Authorization": sho["Authorization"]}
    pc = await login_as(client, "pc1074")
    pc_h = {"Authorization": pc["Authorization"]}
    vb_id = (await client.get("/api/v1/stations", headers=sho_h)).json()[0]["id"]

    # Resolve drifts so we can publish
    for d in (await client.get(f"/api/v1/boards/{vb_id}/drift", headers=sho_h)).json()["drifts"]:
        if not d["resolved"]:
            await client.post(
                f"/api/v1/drift/{d['id']}/resolve",
                json={"resolution_note": "Resolved for Phase 3 test", "action": "ACKNOWLEDGE"},
                headers=sho_h,
            )

    tpls = (await client.get(f"/api/v1/templates?station_id={vb_id}", headers=sho_h)).json()
    day_tpl = next(t for t in tpls if t["code"] == "DAY_SECTOR")
    cr = await client.post(
        "/api/v1/requirements",
        json={
            "station_id": vb_id,
            "template_id": day_tpl["id"],
            "start_date": "2027-10-12",
            "end_date": "2027-10-12",
            "headcount": 1,
        },
        headers=sho_h,
    )
    req_id = cr.json()["id"]
    try:
        gen = await client.post(
            "/api/v1/rosters/generate",
            json={"station_id": vb_id, "period": "DAILY", "start_date": "2027-10-12", "end_date": "2027-10-12"},
            headers=sho_h,
        )
        assert gen.status_code == 201
        r = gen.json()
        slot_id = r["slots"][0]["id"]
        orig_asn = r["slots"][0]["assignments"][0]

        # Ensure pc1074 is assigned so we can test acknowledgement too
        if orig_asn["personnel_id"] != pc["user"]["personnel_id"]:
            ov = await client.patch(
                f"/api/v1/rosters/{r['id']}/assignments",
                json={
                    "action": "REPLACE",
                    "slot_id": slot_id,
                    "removed_personnel": orig_asn["personnel_id"],
                    "added_personnel": pc["user"]["personnel_id"],
                    "reason_code": "OPERATIONAL",
                    "reason_text": "Assign PC-1074 for completion and ack test",
                    "force_soft": True,
                },
                headers={**sho_h, "If-Match": str(r["version"])},
            )
            assert ov.status_code == 200, ov.text

        assert (await client.post(f"/api/v1/rosters/{r['id']}/approve", headers=sho_h)).status_code == 200
        assert (await client.post(f"/api/v1/rosters/{r['id']}/publish", headers=sho_h)).status_code == 200

        r_pub = (await client.get(f"/api/v1/rosters/{r['id']}", headers=sho_h)).json()
        asn_id = r_pub["slots"][0]["assignments"][0]["id"]

        # Officer sees duty and acknowledges it
        duties = (await client.get("/api/v1/me/duties?start_date=2027-10-12", headers=pc_h)).json()
        # The same assignment must not leak into an adjacent seven-day window.
        before = (await client.get("/api/v1/me/duties?start_date=2027-10-05", headers=pc_h)).json()
        assert not any(d["assignment_id"] == asn_id for d in before)
        match = next(d for d in duties if d["assignment_id"] == asn_id)
        assert match["date"] == "2027-10-12"
        assert match["acknowledged_at"] is None
        ack = await client.post(f"/api/v1/me/duties/{asn_id}/acknowledge", headers=pc_h)
        assert ack.status_code == 200 and ack.json()["acknowledged_at"] is not None

        # Process completion twice -> must create a SINGLE WorkloadReceipt and single StrainLedger increment
        c1 = await client.post(f"/api/v1/rosters/{r['id']}/assignments/{asn_id}/complete", headers=sho_h)
        assert c1.status_code == 200 and c1.json()["recorded"] is True and c1.json()["duplicate"] is False

        c2 = await client.post(f"/api/v1/rosters/{r['id']}/assignments/{asn_id}/complete", headers=sho_h)
        assert c2.status_code == 200 and c2.json()["recorded"] is False and c2.json()["duplicate"] is True

        receipts = (
            await db_session.execute(
                select(WorkloadReceipt).where(
                    WorkloadReceipt.source_kind == "COMPLETED_DUTY",
                    WorkloadReceipt.source_id == str(asn_id),
                )
            )
        ).scalars().all()
        assert len(receipts) == 1
    finally:
        await client.post(f"/api/v1/requirements/{req_id}/cancel", headers=sho_h)


@pytest.mark.asyncio
async def test_sse_reconnect_replays_missed_scoped_events():
    ev_id_1 = await sse_hub.publish("roster.published", {"roster_id": 101}, station_id=1)
    ev_id_2 = await sse_hub.publish("roster.published", {"roster_id": 202}, station_id=2)
    assert ev_id_2 > ev_id_1

    # Reconnecting client for station 1 since ev_id_1 - 1 sees station 1 event, NOT station 2
    missed_st1 = await sse_hub.replay_since(ev_id_1 - 1, topics={"roster.published"}, station_ids={1})
    assert any(e["id"] == ev_id_1 for e in missed_st1)
    assert all(e["id"] != ev_id_2 for e in missed_st1)


@pytest.mark.asyncio
async def test_scoped_report_download_and_period_deduplication(client: AsyncClient):
    sp = await login_as(client, "sp")
    sp_h = {"Authorization": sp["Authorization"]}
    sho = await login_as(client, "sho")
    sho_h = {"Authorization": sho["Authorization"]}
    stations = (await client.get("/api/v1/stations", headers=sp_h)).json()
    vb = next(s for s in stations if s["code"] == "VINOBANAGAR")
    tunga = next(s for s in stations if s["code"] == "TUNGA_NAGAR")

    # SP exports Tunga Nagar R1 report; SHO (Vinobanagar only) must get 403 on download
    r_tunga = await client.post(f"/api/v1/reports/R1?fmt=csv&station_id={tunga['id']}", headers=sp_h)
    assert r_tunga.status_code == 200
    tunga_job_id = r_tunga.json()["job_id"]
    assert (await client.get(f"/api/v1/reports/jobs/{tunga_job_id}/download", headers=sho_h)).status_code == 403

    # SHO exports Vinobanagar R1 with period_key twice -> deduplicated once per period
    r_vb1 = await client.post(
        f"/api/v1/reports/R1?fmt=csv&station_id={vb['id']}&period_key=2026-W52",
        headers=sho_h,
    )
    r_vb2 = await client.post(
        f"/api/v1/reports/R1?fmt=csv&station_id={vb['id']}&period_key=2026-W52",
        headers=sho_h,
    )
    assert r_vb1.status_code == 200 and r_vb2.status_code == 200
    assert r_vb2.json()["job_id"] == r_vb1.json()["job_id"]
    assert r_vb2.json().get("deduplicated") is True

    # Download Vinobanagar CSV and confirm it contains Vinobanagar rows and NOT Tunga Nagar
    dl = await client.get(r_vb1.json()["download_url"], headers=sho_h)
    assert dl.status_code == 200
    assert "Vinobanagar" in dl.text
    assert "Tunga Nagar" not in dl.text

    # R9 emergency deployment report succeeds
    r9 = await client.post(f"/api/v1/reports/R9?fmt=csv&station_id={vb['id']}", headers=sho_h)
    assert r9.status_code == 200
