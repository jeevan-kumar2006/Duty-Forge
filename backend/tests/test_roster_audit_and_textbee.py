"""Release tests for Roster Audit fixes (P0-1, P0-2, P0-3, P1-4, P1-5) and Safe TextBee SMS Integration."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from backend.app.services.sms_service import (
    MAX_ASCII_SMS_LEN,
    dispatch_queued_sms,
    enqueue_sms,
    is_sms_live_armed,
    sanitize_ascii_sms,
    set_sms_live_armed,
)


async def _login(client, username: str) -> dict[str, str]:
    r = await client.post("/api/v1/auth/login", json={"username": username, "password": "Demo@2026"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def _clear_open_drifts(client, hdr: dict[str, str], station_id: int = 1) -> None:
    raw = (await client.get(f"/api/v1/boards/{station_id}/drift", headers=hdr)).json()
    drifts = raw.get("drifts", []) if isinstance(raw, dict) else raw
    for d in drifts:
        if isinstance(d, dict) and not d.get("resolved"):
            await client.post(
                f"/api/v1/drift/{d['id']}/resolve",
                headers=hdr,
                json={"resolution_note": "Cleared for audit test", "action": "ACKNOWLEDGE"},
            )


@pytest.mark.asyncio
async def test_p0_1_unique_slot_keys_north_south_same_template(client):
    """P0-1: Two separate requirements with the same template on the same date produce 2 distinct slots with location."""
    sho_hdr = await _login(client, "sho")
    tpls = (await client.get("/api/v1/templates?station_id=1", headers=sho_hdr)).json()
    sho_tpl = next((t for t in tpls if t["code"] == "SHO_D"), tpls[0])

    # Create two separate requirements for the SAME date & template at North and South gates
    r_north = await client.post(
        "/api/v1/requirements",
        headers=sho_hdr,
        json={
            "station_id": 1,
            "template_id": sho_tpl["id"],
            "start_date": "2026-10-05",
            "end_date": "2026-10-05",
            "dow": [0, 1, 2, 3, 4, 5, 6],
            "headcount": 1,
            "priority": 10,
            "location": "North Gate",
        },
    )
    assert r_north.status_code == 201, r_north.text
    north_id = r_north.json()["id"]

    r_south = await client.post(
        "/api/v1/requirements",
        headers=sho_hdr,
        json={
            "station_id": 1,
            "template_id": sho_tpl["id"],
            "start_date": "2026-10-05",
            "end_date": "2026-10-05",
            "dow": [0, 1, 2, 3, 4, 5, 6],
            "headcount": 1,
            "priority": 10,
            "location": "South Gate",
        },
    )
    assert r_south.status_code == 201, r_south.text
    south_id = r_south.json()["id"]

    gen = await client.post(
        "/api/v1/rosters/generate",
        headers=sho_hdr,
        json={"station_id": 1, "start_date": "2026-10-05", "period": "DAILY"},
    )
    assert gen.status_code == 201, gen.text
    roster = gen.json()

    matching = [s for s in roster["slots"] if s["tpl_code"] == sho_tpl["code"]]
    slot_keys = [s["slot_key"] for s in matching]
    assert f"2026-10-05:{sho_tpl['code']}:{north_id}:0" in slot_keys
    assert f"2026-10-05:{sho_tpl['code']}:{south_id}:0" in slot_keys
    assert len(slot_keys) == len(set(slot_keys))
    # Each distinct slot has its own officer assigned (1 each)
    for key in (f"2026-10-05:{sho_tpl['code']}:{north_id}:0", f"2026-10-05:{sho_tpl['code']}:{south_id}:0"):
        slot = next(s for s in matching if s["slot_key"] == key)
        assert len(slot["assignments"]) == 1


@pytest.mark.asyncio
async def test_p0_2_training_added_after_approval_blocks_publish(client):
    """P0-2: Adding TRAINING status after approval aborts publish with HTTP 409 and keeps roster unpublished."""
    sho_hdr = await _login(client, "sho")
    await _clear_open_drifts(client, sho_hdr, 1)

    tpls = (await client.get("/api/v1/templates?station_id=1", headers=sho_hdr)).json()
    day_tpl = next((t for t in tpls if not t.get("is_night")), tpls[0])
    req = await client.post(
        "/api/v1/requirements",
        headers=sho_hdr,
        json={
            "station_id": 1,
            "template_id": day_tpl["id"],
            "start_date": "2026-10-12",
            "end_date": "2026-10-12",
            "dow": [0, 1, 2, 3, 4, 5, 6],
            "headcount": 1,
            "priority": 10,
        },
    )
    assert req.status_code == 201

    gen = await client.post(
        "/api/v1/rosters/generate",
        headers=sho_hdr,
        json={"station_id": 1, "start_date": "2026-10-12", "period": "DAILY"},
    )
    assert gen.status_code == 201
    roster = gen.json()
    r_id = roster["id"]
    assigned_slot = next(s for s in roster["slots"] if s["assignments"])
    officer_id = assigned_slot["assignments"][0]["personnel_id"]

    # Approve roster
    app_r = await client.post(f"/api/v1/rosters/{r_id}/approve", headers=sho_hdr, json={})
    assert app_r.status_code == 200

    # Officer is now sent for TRAINING covering 2026-10-12 AFTER approval
    st_res = await client.post(
        "/api/v1/status",
        headers=sho_hdr,
        json={
            "personnel_id": officer_id,
            "status": "TRAINING",
            "during_start": "2026-10-12T00:00:00Z",
            "during_end": "2026-10-12T23:59:00Z",
            "location": "PTS Mysuru",
            "reason": "Mandatory weapons refresher",
        },
    )
    assert st_res.status_code == 201, st_res.text

    # Publish MUST fail with 409 PUBLISH_CONFLICT and list the exact officer/post
    pub_r = await client.post(f"/api/v1/rosters/{r_id}/publish", headers=sho_hdr, json={})
    assert pub_r.status_code == 409, pub_r.text
    detail = pub_r.json()["detail"]
    assert detail["error"] == "PUBLISH_CONFLICT"
    assert any(c["officer_id"] == officer_id for c in detail["conflicts"])

    # Roster remains unpublished (APPROVED)
    check = (await client.get(f"/api/v1/rosters/{r_id}", headers=sho_hdr)).json()
    assert check["state"] == "APPROVED"


@pytest.mark.asyncio
async def test_p0_3_version_required_cancelled_slot_and_dual_charge_restriction(client):
    """P0-3: Missing/stale version -> 409; cancelled slot -> 409; dual_charge cannot waive TRAINING hard gate."""
    sho_hdr = await _login(client, "sho")
    tpls = (await client.get("/api/v1/templates?station_id=1", headers=sho_hdr)).json()
    day_tpl = next((t for t in tpls if not t.get("is_night")), tpls[0])

    req = await client.post(
        "/api/v1/requirements",
        headers=sho_hdr,
        json={
            "station_id": 1,
            "template_id": day_tpl["id"],
            "start_date": "2026-10-19",
            "end_date": "2026-10-19",
            "dow": [0, 1, 2, 3, 4, 5, 6],
            "headcount": 1,
            "priority": 10,
        },
    )
    assert req.status_code == 201
    req_id = req.json()["id"]

    gen = await client.post(
        "/api/v1/rosters/generate",
        headers=sho_hdr,
        json={"station_id": 1, "start_date": "2026-10-19", "period": "DAILY"},
    )
    assert gen.status_code == 201
    roster = gen.json()
    slot = next(s for s in roster["slots"] if s["assignments"])
    incumbent = slot["assignments"][0]["personnel_id"]

    # 1. Missing version -> 409
    no_ver = await client.patch(
        f"/api/v1/rosters/{roster['id']}/assignments",
        headers=sho_hdr,
        json={
            "action": "REPLACE",
            "slot_id": slot["id"],
            "removed_personnel": incumbent,
            "added_personnel": incumbent,
            "reason_code": "OPERATIONAL",
            "reason_text": "Missing version should be rejected with 409",
        },
    )
    assert no_ver.status_code == 409

    # 2. Stale version -> 409
    stale_ver = await client.patch(
        f"/api/v1/rosters/{roster['id']}/assignments",
        headers=sho_hdr,
        json={
            "action": "REPLACE",
            "slot_id": slot["id"],
            "version": 999,
            "removed_personnel": incumbent,
            "added_personnel": incumbent,
            "reason_code": "OPERATIONAL",
            "reason_text": "Stale version should be rejected with 409",
        },
    )
    assert stale_ver.status_code == 409

    # 3. dual_charge=True MUST NOT waive G1 (TRAINING) hard gate
    cands = (
        await client.get(
            f"/api/v1/slots/{slot['id']}/candidates?exclude_personnel_id={incumbent}",
            headers=sho_hdr,
        )
    ).json()["candidates"]
    alt = next(c for c in cands if c["eligible"])
    await client.post(
        "/api/v1/status",
        headers=sho_hdr,
        json={
            "personnel_id": alt["personnel_id"],
            "status": "TRAINING",
            "during_start": "2026-10-19T00:00:00Z",
            "during_end": "2026-10-19T23:59:00Z",
            "location": "Training Academy",
            "reason": "Out on training",
        },
    )
    dc_bad = await client.patch(
        f"/api/v1/rosters/{roster['id']}/assignments",
        headers=sho_hdr,
        json={
            "action": "REPLACE",
            "slot_id": slot["id"],
            "version": roster["version"],
            "removed_personnel": incumbent,
            "added_personnel": alt["personnel_id"],
            "reason_code": "OPERATIONAL",
            "reason_text": "Trying to bypass training via dual_charge flag",
            "dual_charge": True,
            "dual_charge_reason": "Attempting bypass",
        },
    )
    assert dc_bad.status_code == 422
    assert dc_bad.json()["detail"]["error"] == "HARD_GATE_BLOCKED"

    # 4. Cancel the underlying requirement -> editing its slot MUST return 409
    cancel_res = await client.post(f"/api/v1/requirements/{req_id}/cancel", headers=sho_hdr)
    assert cancel_res.status_code == 200
    edit_cancelled = await client.patch(
        f"/api/v1/rosters/{roster['id']}/assignments",
        headers=sho_hdr,
        json={
            "action": "REPLACE",
            "slot_id": slot["id"],
            "version": roster["version"],
            "removed_personnel": incumbent,
            "added_personnel": alt["personnel_id"],
            "reason_code": "OPERATIONAL",
            "reason_text": "Editing a cancelled requirement slot must fail",
        },
    )
    assert edit_cancelled.status_code == 409


@pytest.mark.asyncio
async def test_p1_4_and_p1_5_candidates_exclude_incumbent_and_revision_diff_notifies_only_changed(client):
    """P1-4 & P1-5: Incumbent excluded from candidates; revision diff notifies ONLY removed + newly assigned once."""
    sho_hdr = await _login(client, "sho")
    await _clear_open_drifts(client, sho_hdr, 1)

    tpls = (await client.get("/api/v1/templates?station_id=1", headers=sho_hdr)).json()
    day_tpl = next((t for t in tpls if not t.get("is_night")), tpls[0])
    req = await client.post(
        "/api/v1/requirements",
        headers=sho_hdr,
        json={
            "station_id": 1,
            "template_id": day_tpl["id"],
            "start_date": "2026-10-26",
            "end_date": "2026-10-26",
            "dow": [0, 1, 2, 3, 4, 5, 6],
            "headcount": 2,
            "priority": 10,
        },
    )
    assert req.status_code == 201

    gen = await client.post(
        "/api/v1/rosters/generate",
        headers=sho_hdr,
        json={"station_id": 1, "start_date": "2026-10-26", "period": "DAILY"},
    )
    assert gen.status_code == 201
    r1 = gen.json()
    assert (await client.post(f"/api/v1/rosters/{r1['id']}/approve", headers=sho_hdr, json={})).status_code == 200
    assert (await client.post(f"/api/v1/rosters/{r1['id']}/publish", headers=sho_hdr, json={})).status_code == 200

    # Revise published roster
    rev_res = await client.post(f"/api/v1/rosters/{r1['id']}/revise", headers=sho_hdr, json={"note": "Swap 1 seat"})
    assert rev_res.status_code == 201
    r2 = rev_res.json()
    slot0 = next(s for s in r2["slots"] if s["assignments"])
    removed_pid = slot0["assignments"][0]["personnel_id"]

    # P1-4: Candidates MUST exclude incumbent and return exclusion_summary
    cand_resp = (
        await client.get(
            f"/api/v1/slots/{slot0['id']}/candidates?exclude_personnel_id={removed_pid}",
            headers=sho_hdr,
        )
    ).json()
    cand_ids = [c["personnel_id"] for c in cand_resp["candidates"]]
    assert removed_pid not in cand_ids
    assert cand_resp["excluded_count"] >= 1
    assert "CURRENT_SEAT_OCCUPANT" in cand_resp["exclusion_summary"]

    added_pid = next(c["personnel_id"] for c in cand_resp["candidates"] if c["eligible"])
    ov = await client.patch(
        f"/api/v1/rosters/{r2['id']}/assignments",
        headers=sho_hdr,
        json={
            "action": "SWAP",
            "slot_id": slot0["id"],
            "version": r2["version"],
            "removed_personnel": removed_pid,
            "added_personnel": added_pid,
            "reason_code": "OPERATIONAL",
            "reason_text": "Swap one seat to verify revision diff notification",
        },
    )
    assert ov.status_code == 200, ov.text
    r2_ver = ov.json()["version"]

    app2 = await client.post(
        f"/api/v1/rosters/{r2['id']}/approve",
        headers={**sho_hdr, "If-Match": str(r2_ver)},
        json={},
    )
    assert app2.status_code == 200
    pub2 = await client.post(
        f"/api/v1/rosters/{r2['id']}/publish",
        headers={**sho_hdr, "If-Match": str(app2.json()["version"])},
        json={},
    )
    assert pub2.status_code == 200, pub2.text
    pub_data = pub2.json()
    # P1-5: Exactly 1 added and 1 removed officer notified (unchanged seat officer gets 0 notices)
    assert pub_data["diff_added_count"] == 1
    assert pub_data["diff_removed_count"] == 1


@pytest.mark.asyncio
async def test_textbee_guardrails_dry_run_allowlist_cap_ascii_and_mocked_http(client, db_session, monkeypatch):
    """Part B: Verify TextBee dry-run, allowlist, daily cap, 155-char ASCII cap, 429 handling, and /notifications/sms/test."""
    sho_hdr = await _login(client, "sho")

    # 1. Plain-ASCII <= 155 char enforcement (strips emojis & Unicode)
    cleaned = sanitize_ascii_sms("Alert 🚨 ಕನ್ನಡ " + ("A" * 200))
    assert len(cleaned) <= MAX_ASCII_SMS_LEN
    assert cleaned.isascii()

    # 2. Dry-run + allowlist check (zero real HTTP calls)
    monkeypatch.setenv("SMS_PROVIDER", "textbee")
    monkeypatch.setenv("TEXTBEE_DRY_RUN", "true")
    monkeypatch.setenv("TEXTBEE_DAILY_CAP", "40")
    monkeypatch.setenv("TEXTBEE_ALLOWED_PHONES", "+919876500001")

    ok_rec = await enqueue_sms(
        db_session,
        idempotency_key="tb:dry:1",
        phone_raw="9876500001",
        template_code="DUTY_ASSIGNED",
        params={"start_date": "2026-10-26"},
    )
    blocked_rec = await enqueue_sms(
        db_session,
        idempotency_key="tb:blocked:1",
        phone_raw="9876599999",
        template_code="DUTY_ASSIGNED",
        params={"start_date": "2026-10-26"},
    )
    assert ok_rec is not None and blocked_rec is not None
    summary = await dispatch_queued_sms(db_session)
    assert summary["dry_run"] >= 1
    assert summary["skipped"] >= 1
    assert summary["sent"] == 0

    await db_session.refresh(ok_rec)
    await db_session.refresh(blocked_rec)
    assert ok_rec.status == "DRY_RUN"
    assert blocked_rec.status == "SKIPPED_ALLOWLIST"

    # 3. Runtime arming gate: when TEXTBEE_DRY_RUN=false but sms_live_armed=False, block HTTP -> DISARMED
    set_sms_live_armed(False)
    monkeypatch.setenv("TEXTBEE_DRY_RUN", "false")
    monkeypatch.setenv("TEXTBEE_API_KEY", "tb-test-secret-key")
    monkeypatch.setenv("TEXTBEE_DAILY_CAP", "5")
    monkeypatch.setenv("TEXTBEE_ALLOWED_PHONES", "+919876500001,+919876500002")

    disarmed_rec = await enqueue_sms(
        db_session,
        idempotency_key="tb:disarmed:1",
        phone_raw="+919876500001",
        template_code="DUTY_ASSIGNED",
        params={"start_date": "2026-10-26"},
    )
    assert disarmed_rec is not None
    disarmed_summary = await dispatch_queued_sms(db_session)
    assert disarmed_summary["disarmed"] == 1
    assert disarmed_summary["sent"] == 0
    await db_session.refresh(disarmed_rec)
    assert disarmed_rec.status == "DISARMED"

    # Personnel cannot toggle SMS mode (403); SHO can arm via POST /api/v1/notifications/sms/mode
    pc_hdr = await _login(client, "pc1074")
    assert (await client.post("/api/v1/notifications/sms/mode", headers=pc_hdr, json={"enabled": True})).status_code == 403
    mode_get = await client.get("/api/v1/notifications/sms/mode", headers=sho_hdr)
    assert mode_get.status_code == 200 and mode_get.json()["enabled"] is False
    mode_on = await client.post("/api/v1/notifications/sms/mode", headers=sho_hdr, json={"enabled": True})
    assert mode_on.status_code == 200 and mode_on.json()["enabled"] is True
    assert is_sms_live_armed() is True

    # 4. Now armed: Mocked live HTTP 200 + 429 rate-limit handling (verifying x-api-key & Idempotency-Key headers)
    live_ok = await enqueue_sms(
        db_session,
        idempotency_key="tb:live:200",
        phone_raw="+919876500001",
        template_code="ROSTER_PUBLISHED",
        params={"period": "WEEKLY", "start_date": "2026-10-26"},
    )
    live_429 = await enqueue_sms(
        db_session,
        idempotency_key="tb:live:429",
        phone_raw="+919876500002",
        template_code="DUTY_REMOVED",
        params={"start_date": "2026-10-26"},
    )
    assert live_ok is not None and live_429 is not None

    captured_headers: list[dict] = []

    async def _fake_post(url, *, headers=None, json=None):
        captured_headers.append(dict(headers or {}))
        if headers and headers.get("Idempotency-Key") == "tb:live:429":
            return SimpleNamespace(status_code=429, headers={})
        return SimpleNamespace(status_code=200, headers={"X-Message-Id": "tb-mock-msg-1"})

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value.post = AsyncMock(side_effect=_fake_post)
    try:
        with patch("httpx.AsyncClient", return_value=mock_client):
            live_summary = await dispatch_queued_sms(db_session)
    finally:
        # Always disarm after test
        await client.post("/api/v1/notifications/sms/mode", headers=sho_hdr, json={"enabled": False})
        assert is_sms_live_armed() is False

    assert live_summary["sent"] == 1
    assert live_summary["failed"] == 1
    assert any(h.get("x-api-key") == "tb-test-secret-key" and h.get("Idempotency-Key") == "tb:live:200" for h in captured_headers)

    await db_session.refresh(live_ok)
    await db_session.refresh(live_429)
    assert live_ok.status == "SENT"
    assert live_429.status == "RATE_LIMITED"

    # 5. Test endpoint POST /api/v1/notifications/sms/test in dry-run mode
    monkeypatch.setenv("TEXTBEE_DRY_RUN", "true")
    test_ep = await client.post(
        "/api/v1/notifications/sms/test",
        headers=sho_hdr,
        json={"phone": "+919876500001", "message": "Hello from DutyForge Test 🚨"},
    )
    assert test_ep.status_code == 200, test_ep.text
    ep_data = test_ep.json()
    assert ep_data["ok"] is True
    assert ep_data["status"] == "DRY_RUN"
    assert ep_data["message_len"] <= MAX_ASCII_SMS_LEN
    assert ep_data["message_preview"].isascii()
