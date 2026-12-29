"""RuleConfig validation, roster generation, override enforcement, C-OFF mint, simulate, reports."""
from __future__ import annotations

import pytest
from httpx import AsyncClient

from conftest import login_as


@pytest.mark.asyncio
async def test_health_and_rules_schema_and_court_scaling_default(client: AsyncClient):
    h = (await client.get("/api/v1/health")).json()
    assert h["ok"] is True

    sho = await login_as(client, "sho")
    headers = {"Authorization": sho["Authorization"]}
    stations = (await client.get("/api/v1/stations", headers=headers)).json()
    vb_id = stations[0]["id"]

    rules_resp = (await client.get(f"/api/v1/stations/{vb_id}/rules", headers=headers)).json()
    assert rules_resp["rules"]["court_scaling"] == {"SUN": 0, "SAT2": 0, "SAT4": 1, "HOLIDAY": 0}

    schema = (await client.get(f"/api/v1/stations/{vb_id}/rules/schema", headers=headers)).json()
    assert "properties" in schema and "court_scaling" in schema["properties"]

    # Invalid weights sum rejected by Pydantic
    bad = dict(rules_resp["rules"])
    bad["weights"] = {"L": 0.9, "N": 0.9, "R": 0.9, "C": 0.1, "K": 0.1, "E": 0.1}
    r_bad = await client.put(f"/api/v1/stations/{vb_id}/rules", json=bad, headers=headers)
    assert r_bad.status_code == 422


@pytest.mark.asyncio
async def test_roster_generate_override_hard_gate_block_and_publish_guard(client: AsyncClient):
    sho = await login_as(client, "sho")
    headers = {"Authorization": sho["Authorization"]}
    stations = (await client.get("/api/v1/stations", headers=headers)).json()
    vb_id = stations[0]["id"]

    # Generate 2-day roster for speed in smoke test
    gen = await client.post(
        "/api/v1/rosters/generate",
        json={"station_id": vb_id, "period": "DAILY", "start_date": "2026-07-28", "end_date": "2026-07-29"},
        headers=headers,
    )
    assert gen.status_code == 201, gen.text
    roster = gen.json()
    assert roster["state"] == "PROPOSED"
    assert len(roster["slots"]) > 0
    assert roster["conservation"]["delta"] == 0

    # Verify explain JSON present on assigned slots
    assigned_slot = next(s for s in roster["slots"] if s["assignments"])
    assign = assigned_slot["assignments"][0]
    exp = (await client.get(f"/api/v1/rosters/{roster['id']}/explain/{assign['id']}", headers=headers)).json()
    assert "explain" in exp and "score" in exp["explain"]

    # Hard-gate block: try assigning an auxiliary HG to a SENTRY or SHO slot
    people = (await client.get(f"/api/v1/personnel?station_id={vb_id}", headers=headers)).json()
    hg = next(p for p in people if p["is_auxiliary"])
    sentry_slot = next((s for s in roster["slots"] if s["tpl_code"] in {"SENTRY_N", "SENTRY_D", "SHO_D"}), None)
    assert sentry_slot is not None
    ov_bad = await client.patch(
        f"/api/v1/rosters/{roster['id']}/assignments",
        json={
            "action": "REPLACE",
            "slot_id": sentry_slot["id"],
            "added_personnel": hg["id"],
            "reason_code": "OPERATIONAL",
            "reason_text": "Attempt invalid HG sentry assignment for test",
            "force_soft": True,
        },
        headers={**headers, "If-Match": str(roster["version"])},
    )
    assert ov_bad.status_code == 422
    assert ov_bad.json()["detail"]["error"] == "HARD_GATE_BLOCKED"

    # Publish blocked while Vinobanagar D1-D4 drifts are unresolved
    pub_blocked = await client.post(f"/api/v1/rosters/{roster['id']}/publish", headers=headers)
    assert pub_blocked.status_code == 409

    # Resolve all D1-D4 drifts
    drifts = (await client.get(f"/api/v1/boards/{vb_id}/drift", headers=headers)).json()["drifts"]
    for d in drifts:
        if not d["resolved"]:
            rr = await client.post(
                f"/api/v1/drift/{d['id']}/resolve",
                json={"resolution_note": "Verified and reconciled on board", "action": "ACKNOWLEDGE"},
                headers=headers,
            )
            assert rr.status_code == 200

    # Approve and publish now succeed
    assert (await client.post(f"/api/v1/rosters/{roster['id']}/approve", headers=headers)).status_code == 200
    pub_ok = await client.post(f"/api/v1/rosters/{roster['id']}/publish", headers=headers)
    assert pub_ok.status_code == 200
    assert pub_ok.json()["state"] == "PUBLISHED"


@pytest.mark.asyncio
async def test_woff_cancel_mints_coff_credit(client: AsyncClient):
    sw = await login_as(client, "sw")
    headers = {"Authorization": sw["Authorization"]}
    vb_id = (await client.get("/api/v1/stations", headers=headers)).json()[0]["id"]
    people = (await client.get(f"/api/v1/personnel?station_id={vb_id}&include_aux=false", headers=headers)).json()
    target = people[0]

    sp = await client.post(
        "/api/v1/status",
        json={
            "personnel_id": target["id"],
            "status": "W_OFF",
            "during_start": "2026-08-10T00:00:00Z",
            "during_end": "2026-08-10T23:59:00Z",
            "location": "Station",
        },
        headers=headers,
    )
    assert sp.status_code == 201, sp.text
    sp_id = sp.json()["id"]

    cancelled = await client.delete(f"/api/v1/status/{sp_id}?reason=CANCELLED_FOR_DUTY", headers=headers)
    assert cancelled.status_code == 200
    assert cancelled.json()["coff_minted"] is True


@pytest.mark.asyncio
async def test_harvest_shockwave_and_reports_r1_to_r8(client: AsyncClient):
    sp = await login_as(client, "sp")
    headers = {"Authorization": sp["Authorization"]}

    # Safe-Harvest simulation
    harv = await client.post(
        "/api/v1/simulate/harvest",
        json={
            "name": "Shivamogga Procession",
            "during_start": "2026-07-28T08:00:00Z",
            "during_end": "2026-07-28T16:00:00Z",
            "transit_hours": 2,
            "quota": {"PC": 6, "HC": 2},
        },
        headers=headers,
    )
    assert harv.status_code == 200, harv.text
    hdata = harv.json()
    assert all(s["skeleton_ok"] for s in hdata["station_slack"])

    # Leave pre-flight shockwave on seeded pending leave
    leaves = (await client.get("/api/v1/leave?state=PENDING", headers=headers)).json()
    assert len(leaves) >= 1
    pf = await client.post(f"/api/v1/leave/{leaves[0]['id']}/preflight", headers=headers)
    assert pf.status_code == 200
    assert "cliffs" in pf.json() and "elapsed_ms" in pf.json()

    # Export R1-R8 (CSV + PDF/HTML fallback)
    for code in ("R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8"):
        rep = await client.post(f"/api/v1/reports/{code}?fmt=csv", headers=headers)
        assert rep.status_code == 200, f"Report {code} failed: {rep.text}"
        assert rep.json()["sha256"] and len(rep.json()["sha256"]) == 64

    r8_pdf = await client.post("/api/v1/reports/R8?fmt=pdf", headers=headers)
    assert r8_pdf.status_code == 200
    assert r8_pdf.json()["fmt"] in {"pdf", "html"}
