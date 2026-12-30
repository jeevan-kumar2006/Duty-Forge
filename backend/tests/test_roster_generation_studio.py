"""End-to-end tests for the Interactive Roster Generation Studio & Per-Officer Explainability DB."""
from __future__ import annotations

import pytest


async def _login(client, username: str) -> dict[str, str]:
    r = await client.post("/api/v1/auth/login", json={"username": username, "password": "Demo@2026"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.mark.asyncio
async def test_generation_studio_options_preview_and_per_officer_explanations(client):
    sho_hdr = await _login(client, "sho")
    pc_hdr = await _login(client, "pc1074")

    # 1. Fetch all available options for the Generation Studio Pop-up
    opts_res = await client.get(
        "/api/v1/rosters/generation-options?station_id=1&start_date=2026-07-28&period=DAILY",
        headers=sho_hdr,
    )
    assert opts_res.status_code == 200, opts_res.text
    opts = opts_res.json()
    assert opts["station_id"] == 1
    assert opts["start_date"] == "2026-07-28"
    assert opts["end_date"] == "2026-07-28"
    assert len(opts["presets"]) == 4
    assert len(opts["duties"]) > 0
    assert len(opts["officers"]) > 0
    assert opts["readiness_counts"]["ready"] > 0

    # Pick one ready officer to exclude explicitly in this studio run
    ready_officer = next(o for o in opts["officers"] if o["readiness"] == "READY" and not o["is_auxiliary"])
    excluded_pid = ready_officer["personnel_id"]

    # 2. Dry-run preview (must NOT persist any roster row)
    rosters_before = (await client.get("/api/v1/rosters?station_id=1", headers=sho_hdr)).json()
    prev_res = await client.post(
        "/api/v1/rosters/preview",
        headers=sho_hdr,
        json={
            "station_id": 1,
            "start_date": "2026-07-28",
            "period": "DAILY",
            "options": {
                "fairness_preset": "MINIMIZE_NIGHTS",
                "excluded_officer_ids": [excluded_pid],
                "rule_overrides": {"min_rest_hours": 12, "max_consecutive_nights": 2},
            },
        },
    )
    assert prev_res.status_code == 200, prev_res.text
    prev = prev_res.json()
    assert prev["ok"] is True
    assert prev["total_slots"] > 0
    assert prev["filled_slots"] > 0
    rosters_after_preview = (await client.get("/api/v1/rosters?station_id=1", headers=sho_hdr)).json()
    assert len(rosters_after_preview) == len(rosters_before)

    # 3. Generate roster with options -> persists RosterGenerationRun, RosterSlotEvaluation, OfficerGenerationSummary
    gen_res = await client.post(
        "/api/v1/rosters/generate",
        headers=sho_hdr,
        json={
            "station_id": 1,
            "start_date": "2026-07-28",
            "period": "DAILY",
            "options": {
                "fairness_preset": "MINIMIZE_NIGHTS",
                "excluded_officer_ids": [excluded_pid],
                "rule_overrides": {"min_rest_hours": 12, "max_consecutive_nights": 2},
            },
        },
    )
    assert gen_res.status_code == 201, gen_res.text
    roster = gen_res.json()
    r_id = roster["id"]
    first_slot = next(s for s in roster["slots"] if s["assignments"])
    chosen_pid = first_slot["assignments"][0]["personnel_id"]

    # 4a. Query explanations BY SLOT -> Selected, Recommended, Not Recommended, Excluded
    slot_exp_res = await client.get(
        f"/api/v1/rosters/{r_id}/explanations?slot_id={first_slot['id']}",
        headers=sho_hdr,
    )
    assert slot_exp_res.status_code == 200, slot_exp_res.text
    slot_exp = slot_exp_res.json()
    assert slot_exp["total_evaluated"] >= len(opts["officers"])
    assert any(i["personnel_id"] == chosen_pid and i["verdict"] == "SELECTED" for i in slot_exp["selected"])
    # Excluded officer MUST appear in excluded list with plain English & Kannada reason
    ex_entry = next((i for i in slot_exp["excluded"] if i["personnel_id"] == excluded_pid), None)
    assert ex_entry is not None
    assert ex_entry["primary_reason_en"]
    assert ex_entry["primary_reason_kn"]

    # 4b. Query explanations BY OFFICER -> Excluded officer has 0 assigned and specific exclusion reasons
    off_exp_res = await client.get(
        f"/api/v1/rosters/{r_id}/explanations?personnel_id={excluded_pid}",
        headers=sho_hdr,
    )
    assert off_exp_res.status_code == 200, off_exp_res.text
    off_exp = off_exp_res.json()
    assert off_exp["summary"]["assigned_count"] == 0
    assert off_exp["summary"]["availability_status"] == "UNAVAILABLE"
    assert len(off_exp["excluded"]) > 0

    # 4c. Query station-wide officer summaries
    all_exp_res = await client.get(f"/api/v1/rosters/{r_id}/explanations", headers=sho_hdr)
    assert all_exp_res.status_code == 200, all_exp_res.text
    all_exp = all_exp_res.json()
    assert all_exp["fairness_preset"] == "MINIMIZE_NIGHTS"
    assert len(all_exp["officers"]) == len(opts["officers"])

    # 4d. RBAC: PERSONNEL cannot view another officer's explanation
    forbid = await client.get(
        f"/api/v1/rosters/{r_id}/explanations?personnel_id={excluded_pid}",
        headers=pc_hdr,
    )
    assert forbid.status_code == 403
