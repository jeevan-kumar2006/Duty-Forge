"""Phase 5 End-to-End Rehearsal: all 10 steps of Engineering Guide Page 9 Sign-Off Sheet."""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from httpx import AsyncClient

from conftest import login_as


@pytest.mark.asyncio
async def test_page9_ten_step_complete_workflow_rehearsal(client: AsyncClient):
    """Rehearse Steps 01–10 with separate authenticated sessions and one traceable assignment."""
    # Separate authenticated sessions
    sp = await login_as(client, "sp")
    sho = await login_as(client, "sho")
    sw = await login_as(client, "sw")
    officer = await login_as(client, "pc1074")
    dcrb = await login_as(client, "dcrb")

    sp_h = {"Authorization": sp["Authorization"]}
    sho_h = {"Authorization": sho["Authorization"]}
    sw_h = {"Authorization": sw["Authorization"]}
    off_h = {"Authorization": officer["Authorization"]}
    dcrb_h = {"Authorization": dcrb["Authorization"]}

    # Relative next-week dates (no hardcoded historical dates)
    next_monday = date.today() + timedelta(days=(7 - date.today().weekday()))
    next_sunday = next_monday + timedelta(days=6)
    start_iso = next_monday.isoformat()
    end_iso = next_sunday.isoformat()

    # Step 01 (SP): Open district dashboard, note staffing totals and station shortage
    dash_before = (await client.get(f"/api/v1/dashboard/district?date={start_iso}", headers=sp_h)).json()
    assert len(dash_before["stations"]) == 4
    vb = next(s for s in dash_before["stations"] if s["code"] == "VINOBANAGAR")
    vb_id = vb["station_id"]
    assert vb["actual_total"] == 47 and vb["vacant_total"] == 2

    # Step 02 (SHO & SW): Check station scope, record roll call, verify availability by rank
    sw_stations = (await client.get("/api/v1/stations", headers=sw_h)).json()
    assert [s["id"] for s in sw_stations] == [vb_id]
    vb_people = (await client.get(f"/api/v1/personnel?station_id={vb_id}&include_aux=false", headers=sw_h)).json()
    rc_resp = await client.post(
        f"/api/v1/rollcall/{vb_id}/{start_iso}",
        json={
            "entries": [{"personnel_id": p["id"], "present": True} for p in vb_people[:10]],
            "trigger_domino_on_critical_absent": True,
        },
        headers=sw_h,
    )
    assert rc_resp.status_code == 200 and rc_resp.json()["recorded"] == 10

    # Resolve any open D1–D4 drifts so publication can proceed cleanly in Step 07
    for d in (await client.get(f"/api/v1/boards/{vb_id}/drift", headers=sho_h)).json()["drifts"]:
        if not d["resolved"]:
            await client.post(
                f"/api/v1/drift/{d['id']}/resolve",
                json={"resolution_note": "Reconciled during rehearsal", "action": "ACKNOWLEDGE"},
                headers=sho_h,
            )

    # Step 03 (SHO): Enter next week's requirements including a 3-member shift & deliberately unfillable requirement
    tpls = (await client.get(f"/api/v1/templates?station_id={vb_id}", headers=sho_h)).json()
    day_tpl = next(t for t in tpls if t["code"] == "DAY_SECTOR")
    sho_d_tpl = next(t for t in tpls if t["code"] == "SHO_D")

    req_3member = await client.post(
        "/api/v1/requirements",
        json={
            "station_id": vb_id,
            "template_id": day_tpl["id"],
            "start_date": start_iso,
            "end_date": end_iso,
            "headcount": 3,
            "priority": 70,
            "location": "Sector Patrol 1-3",
        },
        headers=sho_h,
    )
    assert req_3member.status_code == 201
    req_unfillable = await client.post(
        "/api/v1/requirements",
        json={
            "station_id": vb_id,
            "template_id": sho_d_tpl["id"],
            "start_date": start_iso,
            "end_date": start_iso,
            "headcount": 15,
            "rank_mix": ["PI"],  # Only 1 PI exists -> guaranteed shortage!
            "priority": 90,
        },
        headers=sho_h,
    )
    assert req_unfillable.status_code == 201
    created_req_ids = [req_3member.json()["id"], req_unfillable.json()["id"]]

    try:
        # Step 04 (SHO): Generate proposal; explain a selection, runner-up, and unfilled shortage
        gen = await client.post(
            "/api/v1/rosters/generate",
            json={"station_id": vb_id, "period": "WEEKLY", "start_date": start_iso, "end_date": end_iso},
            headers=sho_h,
        )
        assert gen.status_code == 201, gen.text
        roster = gen.json()
        assert roster["state"] == "PROPOSED"

        day_slots_first_day = [
            s for s in roster["slots"] if s["tpl_code"] == "DAY_SECTOR" and s["during_start"].startswith(start_iso)
        ]
        assert len(day_slots_first_day) == 3  # 3-member shift preserved
        filled_slot = next(s for s in day_slots_first_day if s["assignments"])
        unfilled_slot = next((s for s in roster["slots"] if s["unfilled"] is not None), None)
        assert unfilled_slot is not None and unfilled_slot["unfilled"]["dominant_gate"]

        first_asn = filled_slot["assignments"][0]
        explain = (
            await client.get(f"/api/v1/rosters/{roster['id']}/explain/{first_asn['id']}", headers=sho_h)
        ).json()
        assert "score" in explain["explain"] and "gates" in explain["explain"]

        # Use the slot on start_iso where pc1074 is already assigned, or place pc1074 on the first filled slot
        officer_pid = officer["user"]["personnel_id"]
        existing_off_slot = next(
            (s for s in day_slots_first_day if any(a["personnel_id"] == officer_pid for a in s["assignments"])),
            None,
        )
        if existing_off_slot is not None:
            trace_slot_id = existing_off_slot["id"]
        else:
            trace_slot_id = filled_slot["id"]
            ov_setup = await client.patch(
                f"/api/v1/rosters/{roster['id']}/assignments",
                json={
                    "action": "REPLACE",
                    "slot_id": trace_slot_id,
                    "removed_personnel": first_asn["personnel_id"],
                    "added_personnel": officer_pid,
                    "reason_code": "OPERATIONAL",
                    "reason_text": "Assign traceable officer for weekly shift coverage",
                    "force_soft": True,
                },
                headers={**sho_h, "If-Match": str(roster["version"])},
            )
            assert ov_setup.status_code == 200, ov_setup.text
            roster = (await client.get(f"/api/v1/rosters/{roster['id']}", headers=sho_h)).json()

        # Step 05 (Officer): Submit leave overlapping planned shift; confirm proposal NOT in confirmed personal duties
        my_duties_pre = (await client.get("/api/v1/me/duties", headers=off_h)).json()
        assert all(d["date"] != start_iso for d in my_duties_pre)

        lv_apply = await client.post(
            "/api/v1/leave",
            json={
                "personnel_id": officer_pid,
                "kind": "CL",
                "start_date": start_iso,
                "end_date": start_iso,
                "reason": "Personal medical appointment",
            },
            headers=off_h,
        )
        assert lv_apply.status_code == 201, lv_apply.text
        lv_id = lv_apply.json()["id"]

        # Step 06 (SHO): Review impact, approve leave, choose eligible replacement with reason, verify coverage
        pf = await client.post(f"/api/v1/leave/{lv_id}/preflight", headers=sho_h)
        assert pf.status_code == 200
        assert len(pf.json()["affected_assignments"]) >= 1

        lv_app = await client.post(f"/api/v1/leave/{lv_id}/approve", json={"note": "Approved with replacement"}, headers=sho_h)
        assert lv_app.status_code == 200
        affected = lv_app.json()["affected_assignments"]
        assert len(affected) >= 1
        cands_resp = (await client.get(f"/api/v1/slots/{trace_slot_id}/candidates", headers=sho_h)).json()
        eligible_rep = next(
            c for c in cands_resp["candidates"] if c["eligible"] and c["personnel_id"] != officer_pid
        )
        rep_pid = eligible_rep["personnel_id"]

        ov_rep = await client.patch(
            f"/api/v1/rosters/{roster['id']}/assignments",
            json={
                "action": "REPLACE",
                "slot_id": trace_slot_id,
                "removed_personnel": officer_pid,
                "added_personnel": rep_pid,
                "reason_code": "MEDICAL",
                "reason_text": "Replacing officer on approved casual leave",
                "force_soft": True,
            },
            headers={**sho_h, "If-Match": str(roster["version"])},
        )
        assert ov_rep.status_code == 200, ov_rep.text

        # Step 07 (SHO): Approve and publish revised roster; verify published state and version
        roster_pre_pub = (await client.get(f"/api/v1/rosters/{roster['id']}", headers=sho_h)).json()
        app_r = await client.post(
            f"/api/v1/rosters/{roster['id']}/approve",
            headers={**sho_h, "If-Match": str(roster_pre_pub["version"])},
        )
        assert app_r.status_code == 200
        pub_r = await client.post(
            f"/api/v1/rosters/{roster['id']}/publish",
            headers={**sho_h, "If-Match": str(app_r.json()["version"])},
        )
        assert pub_r.status_code == 200 and pub_r.json()["state"] == "PUBLISHED"

        # Step 08 (Officer): Confirm notification received and published duties (on other days) persist & acknowledge
        notifs = (await client.get("/api/v1/notifications", headers=off_h)).json()
        assert any(n["kind"] == "LEAVE_APPROVED" for n in notifs)
        my_duties_post = (await client.get("/api/v1/me/duties", headers=off_h)).json()
        # Officer was replaced on start_iso, so start_iso must NOT appear as their duty
        assert all(d["date"] != start_iso for d in my_duties_post)
        if my_duties_post:
            ack = await client.post(f"/api/v1/me/duties/{my_duties_post[0]['assignment_id']}/acknowledge", headers=off_h)
            assert ack.status_code == 200
            refreshed = (await client.get("/api/v1/me/duties", headers=off_h)).json()
            assert any(
                d["assignment_id"] == my_duties_post[0]["assignment_id"] and d["acknowledged_at"] is not None
                for d in refreshed
            )

        # Step 09 (SP & DCRB): Reconcile station and district totals; export scoped report & compare rows
        dash_after = (await client.get(f"/api/v1/dashboard/district?date={start_iso}", headers=sp_h)).json()
        board_after = (await client.get(f"/api/v1/stations/{vb_id}/board?date={start_iso}", headers=sho_h)).json()
        vb_after = next(s for s in dash_after["stations"] if s["station_id"] == vb_id)
        assert vb_after["actual_total"] == board_after["conservation"]["actual_total"]
        assert vb_after["available_total"] == sum(board_after["strength"]["available"].values())
        assert vb_after["deployed_total"] == sum(board_after["strength"]["deployed"].values())

        rep_job = await client.post(f"/api/v1/reports/R2?fmt=csv&station_id={vb_id}", headers=dcrb_h)
        assert rep_job.status_code == 200
        dl = await client.get(rep_job.json()["download_url"], headers=dcrb_h)
        assert dl.status_code == 200
        assert str(roster["id"]) in dl.text and "PUBLISHED" in dl.text

        # Step 10 (Reviewer / DCRB): Check audit record (original, replacement, actor, reason, timestamp) & chain
        audit_rows = (await client.get("/api/v1/audit?entity=roster&limit=50", headers=dcrb_h)).json()
        override_audit = next(
            (
                a
                for a in audit_rows
                if a["action"].startswith("ROSTER_OVERRIDE")
                and (a.get("after") or {}).get("removed") == officer_pid
                and (a.get("after") or {}).get("added") == rep_pid
            ),
            None,
        )
        assert override_audit is not None
        assert "Replacing officer on approved casual leave" in (override_audit["reason"] or "")
        assert override_audit["at"] and override_audit["actor"]

        verify = (await client.get("/api/v1/audit/verify", headers=dcrb_h)).json()
        assert verify["ok"] is True
    finally:
        for rid in created_req_ids:
            await client.post(f"/api/v1/requirements/{rid}/cancel", headers=sho_h)
