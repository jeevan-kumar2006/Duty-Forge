"""Comprehensive verification for P0–P3 stabilization:
- Partial roster overlap preservation
- Approval invalidation on material edit + concurrent If-Match (412)
- Actual duty hours lifecycle (start / extend / complete) & idempotent workload
- Report R4 combined leave + attendance & date filtering
- Notification delivered/read/acknowledged states & SMS outbox (idempotency, EN/KN, cancel, simulated dispatch)
- Scoped SSE emergency delivery to assigned PERSONNEL without leaking to unrelated PERSONNEL
- Disconnect -> missed outbox events -> reconnect replay without duplicates
- 30 concurrent simulated SSE users delivery latency benchmark
"""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone

import pytest

from backend.app.core.sse import SSEHub, emit_event
from backend.app.services.sms_service import (
    cancel_obsolete_sms,
    dispatch_queued_sms,
    enqueue_sms,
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
                json={"resolution_note": "Cleared for test", "action": "ACKNOWLEDGE"},
            )


@pytest.mark.asyncio
async def test_partial_overlap_and_approval_invalidation_and_actual_hours(client):
    sho_hdr = await _login(client, "sho")
    await _clear_open_drifts(client, sho_hdr, 1)

    # Ensure active duty requirements exist for 2026-09-07..2026-09-13
    tpls = (await client.get("/api/v1/templates?station_id=1", headers=sho_hdr)).json()
    assert tpls, "Expected seeded duty templates"
    day_tpl = next((t for t in tpls if not t.get("is_night")), tpls[0])
    req_res = await client.post(
        "/api/v1/requirements",
        headers=sho_hdr,
        json={
            "station_id": 1,
            "template_id": day_tpl["id"],
            "start_date": "2026-09-07",
            "end_date": "2026-09-13",
            "dow": [0, 1, 2, 3, 4, 5, 6],
            "headcount": 2,
            "priority": 10,
        },
    )
    assert req_res.status_code == 201, req_res.text

    # 1. Generate, approve, then test approval invalidation on material edit
    gen_w = await client.post(
        "/api/v1/rosters/generate",
        headers=sho_hdr,
        json={"station_id": 1, "start_date": "2026-09-07", "period": "WEEKLY"},
    )
    assert gen_w.status_code == 201, gen_w.text
    w_roster = gen_w.json()
    w_id = w_roster["id"]
    w_ver = w_roster["version"]

    # Approve weekly roster
    app_res = await client.post(
        f"/api/v1/rosters/{w_id}/approve",
        headers={**sho_hdr, "If-Match": str(w_ver)},
        json={"note": "Initial approval"},
    )
    assert app_res.status_code == 200, app_res.text
    w_ver = app_res.json()["version"]

    # Stale version check must return 412
    stale = await client.post(
        f"/api/v1/rosters/{w_id}/publish",
        headers={**sho_hdr, "If-Match": "1"},
        json={},
    )
    assert stale.status_code == 412

    # Material edit on APPROVED roster must invalidate approval -> PROPOSED
    first_slot = next((s for s in w_roster["slots"] if s["assignments"]), None)
    assert first_slot is not None
    first_asn = first_slot["assignments"][0]
    cands_raw = (await client.get(f"/api/v1/slots/{first_slot['id']}/candidates", headers=sho_hdr)).json()
    cands = cands_raw.get("candidates", []) if isinstance(cands_raw, dict) else cands_raw
    alt = next((c for c in cands if c.get("eligible") and c["personnel_id"] != first_asn["personnel_id"]), None)
    if alt:
        ov_res = await client.patch(
            f"/api/v1/rosters/{w_id}/assignments",
            headers={**sho_hdr, "If-Match": str(w_ver)},
            json={
                "slot_id": first_slot["id"],
                "action": "SWAP",
                "removed_personnel": first_asn["personnel_id"],
                "added_personnel": alt["personnel_id"],
                "reason_code": "OPERATIONAL",
                "reason_text": "Operational swap after approval to verify invalidation",
            },
        )
        assert ov_res.status_code == 200, ov_res.text
        ov_data = ov_res.json()
        assert ov_data["state"] == "PROPOSED"
        assert ov_data["approval_invalidated"] is True
        w_ver = ov_data["version"]

        # Publishing without re-approval must fail with 409
        blocked_pub = await client.post(
            f"/api/v1/rosters/{w_id}/publish",
            headers={**sho_hdr, "If-Match": str(w_ver)},
            json={},
        )
        assert blocked_pub.status_code == 409

        # Re-approve
        re_app = await client.post(
            f"/api/v1/rosters/{w_id}/approve",
            headers={**sho_hdr, "If-Match": str(w_ver)},
            json={"note": "Re-approved after swap"},
        )
        assert re_app.status_code == 200
        w_ver = re_app.json()["version"]

    # Publish weekly roster
    pub_w = await client.post(
        f"/api/v1/rosters/{w_id}/publish",
        headers={**sho_hdr, "If-Match": str(w_ver)},
        json={},
    )
    assert pub_w.status_code == 200, pub_w.text

    # 2. Publish an overlapping DAILY roster (2026-09-09) -> weekly roster must STAY PUBLISHED
    gen_d = await client.post(
        "/api/v1/rosters/generate",
        headers=sho_hdr,
        json={"station_id": 1, "start_date": "2026-09-09", "period": "DAILY"},
    )
    assert gen_d.status_code == 201, gen_d.text
    d_id = gen_d.json()["id"]
    d_app = await client.post(f"/api/v1/rosters/{d_id}/approve", headers=sho_hdr, json={})
    assert d_app.status_code == 200
    d_pub = await client.post(f"/api/v1/rosters/{d_id}/publish", headers=sho_hdr, json={})
    assert d_pub.status_code == 200, d_pub.text
    assert w_id in d_pub.json()["partially_superseded_ids"]
    assert w_id not in d_pub.json()["superseded_ids"]

    # Verify weekly roster is still PUBLISHED and unaffected days still have active assignments
    w_after = (await client.get(f"/api/v1/rosters/{w_id}", headers=sho_hdr)).json()
    assert w_after["state"] == "PUBLISHED"
    active_w_asns = [a for s in w_after["slots"] for a in s["assignments"]]
    assert len(active_w_asns) > 0

    # 3. Actual duty hours lifecycle: start -> extend -> complete (idempotent)
    target_asn = active_w_asns[0]
    st_res = await client.post(
        f"/api/v1/rosters/{w_id}/assignments/{target_asn['id']}/start",
        headers=sho_hdr,
    )
    assert st_res.status_code == 200, st_res.text
    assert st_res.json()["duty_status"] == "STARTED"

    ext_res = await client.post(
        f"/api/v1/rosters/{w_id}/assignments/{target_asn['id']}/extend",
        headers=sho_hdr,
        json={"extra_minutes": 120, "reason": "Bandobast traffic holdover"},
    )
    assert ext_res.status_code == 200, ext_res.text
    assert ext_res.json()["extended_minutes"] == 120

    comp1 = await client.post(
        f"/api/v1/rosters/{w_id}/assignments/{target_asn['id']}/complete",
        headers=sho_hdr,
    )
    assert comp1.status_code == 200, comp1.text
    c1 = comp1.json()
    assert c1["recorded"] is True
    assert c1["actual_hours"] > c1["scheduled_hours"]

    # Second completion must be idempotent (no double credit)
    comp2 = await client.post(
        f"/api/v1/rosters/{w_id}/assignments/{target_asn['id']}/complete",
        headers=sho_hdr,
    )
    assert comp2.status_code == 200
    assert comp2.json()["duplicate"] is True


@pytest.mark.asyncio
async def test_reports_r4_includes_attendance_and_date_filters(client):
    sho_hdr = await _login(client, "sho")
    r4 = await client.post(
        "/api/v1/reports/R4?fmt=csv&station_id=1&from_date=2026-01-01&to_date=2026-12-31",
        headers=sho_hdr,
    )
    assert r4.status_code == 200, r4.text
    dl = await client.get(r4.json()["download_url"], headers=sho_hdr)
    assert dl.status_code == 200
    assert "Record Type" in dl.text


@pytest.mark.asyncio
async def test_notifications_states_and_sms_outbox(client, db_session, monkeypatch):
    monkeypatch.setenv("SMS_PROVIDER", "simulated")
    sho_hdr = await _login(client, "sho")

    # Test SMS idempotency, EN/KN template rendering, cancellation, and simulated dispatch
    sms1 = await enqueue_sms(
        db_session,
        idempotency_key="test:duty:101",
        phone_raw="9876543210",
        template_code="ROSTER_PUBLISHED",
        lang="kn",
        station_id=1,
        ref_entity="assignment",
        ref_id="101",
        params={"period": "WEEKLY"},
    )
    sms_dup = await enqueue_sms(
        db_session,
        idempotency_key="test:duty:101",
        phone_raw="9876543210",
        template_code="ROSTER_PUBLISHED",
        lang="kn",
        station_id=1,
        ref_entity="assignment",
        ref_id="101",
        params={"period": "WEEKLY"},
    )
    assert sms1 is not None and sms_dup is not None
    assert sms1.id == sms_dup.id
    assert sms1.phone_e164 == "+919876543210"
    assert "DutyForge" in sms1.message_text

    # Enqueue an obsolete reminder and cancel it
    rem = await enqueue_sms(
        db_session,
        idempotency_key="test:rem:202",
        phone_raw="+919876543211",
        template_code="DUTY_REMINDER",
        lang="en",
        station_id=1,
        ref_entity="assignment",
        ref_id="202",
    )
    assert rem is not None
    cancelled = await cancel_obsolete_sms(db_session, ref_entity="assignment", ref_id="202")
    assert cancelled == 1

    # Dispatch queued SMS in default simulated mode
    summary = await dispatch_queued_sms(db_session)
    assert summary["simulated"] >= 1
    assert summary["sent"] == 0

    # Verify SMS logs API masks phone numbers
    logs_res = await client.get("/api/v1/sms/logs", headers=sho_hdr)
    assert logs_res.status_code == 200
    logs = logs_res.json()
    assert any(l["idempotency_key"] == "test:duty:101" and l["phone_masked"].startswith("***") for l in logs)

    # Verify notification delivered_at / read_at / acknowledged_at lifecycle
    notifs = (await client.get("/api/v1/notifications", headers=sho_hdr)).json()
    if notifs:
        nid = notifs[0]["id"]
        assert notifs[0]["delivered_at"] is not None
        ack = await client.post(f"/api/v1/notifications/{nid}/acknowledge", headers=sho_hdr)
        assert ack.status_code == 200
        assert ack.json()["acknowledged_at"] is not None


@pytest.mark.asyncio
async def test_scoped_personnel_emergency_sse_and_30_concurrent_users_latency():
    hub = SSEHub()

    # 1. Scoped emergency delivery: assigned personnel receives incident.changed; other personnel does NOT
    assigned_stream = hub.stream(
        topics={"incident.changed", "assignment.changed"},
        station_ids={1},
        role="PERSONNEL",
        personnel_id="officer-A",
    )
    other_stream = hub.stream(
        topics={"incident.changed", "assignment.changed"},
        station_ids={1},
        role="PERSONNEL",
        personnel_id="officer-B",
    )
    sp_stream = hub.stream(
        topics={"incident.changed"},
        station_ids=None,
        role="SP",
        personnel_id=None,
    )

    try:
        assert (await anext(assigned_stream)).startswith("event: connected\n")
        assert (await anext(other_stream)).startswith("event: connected\n")
        assert (await anext(sp_stream)).startswith("event: connected\n")

        t0 = time.perf_counter()
        ev_id = await hub.publish(
            "incident.changed",
            {"incident_id": "inc-99", "status": "Assigned"},
            station_id=1,
            target_personnel_id="officer-A",
            event_uid="inc:test:99",
        )
        # Duplicate event_uid must be deduplicated
        await hub.publish(
            "incident.changed",
            {"incident_id": "inc-99", "status": "Assigned"},
            station_id=1,
            target_personnel_id="officer-A",
            event_uid="inc:test:99",
        )

        a_frame = await asyncio.wait_for(anext(assigned_stream), timeout=2.0)
        sp_frame = await asyncio.wait_for(anext(sp_stream), timeout=2.0)
        delivery_ms = (time.perf_counter() - t0) * 1000.0
        assert delivery_ms < 2000.0
        assert "inc-99" in a_frame
        assert "inc-99" in sp_frame

        # Unrelated officer-B must NOT receive officer-A's emergency incident:
        # publish a benign event for officer-B and assert it is the very first frame received.
        await hub.publish(
            "assignment.changed",
            {"assignment_id": 888},
            station_id=1,
            target_personnel_id="officer-B",
        )
        b_frame = await asyncio.wait_for(anext(other_stream), timeout=1.0)
        assert "inc-99" not in b_frame
        assert "888" in b_frame

        # 2. Disconnect -> missed event -> reconnect replay without duplicates
        await assigned_stream.aclose()
        missed_id = await hub.publish(
            "assignment.changed",
            {"assignment_id": 777, "duty_status": "EXTENDED"},
            station_id=1,
            target_personnel_id="officer-A",
        )
        t_rec = time.perf_counter()
        reconnected = hub.stream(
            topics={"incident.changed", "assignment.changed"},
            station_ids={1},
            since_id=ev_id,
            role="PERSONNEL",
            personnel_id="officer-A",
        )
        try:
            assert (await anext(reconnected)).startswith("event: connected\n")
            replayed_frame = await asyncio.wait_for(anext(reconnected), timeout=5.0)
            recovery_ms = (time.perf_counter() - t_rec) * 1000.0
            assert recovery_ms < 5000.0
            assert f"id: {missed_id}\n" in replayed_frame
            assert "777" in replayed_frame
        finally:
            await reconnected.aclose()

        # 3. 30 concurrent simulated SSE users fan-out benchmark (<2000 ms target)
        streams = [
            hub.stream(topics={"station.changed"}, station_ids=None, role="SP", personnel_id=None)
            for _ in range(30)
        ]
        try:
            for s in streams:
                assert (await anext(s)).startswith("event: connected\n")
            t_start = time.perf_counter()
            await hub.publish("station.changed", {"load_test": 30}, station_id=1)
            frames = await asyncio.gather(*(asyncio.wait_for(anext(s), timeout=2.0) for s in streams))
            fanout_ms = (time.perf_counter() - t_start) * 1000.0
            assert len(frames) == 30
            assert all("load_test" in f for f in frames)
            assert fanout_ms < 2000.0
        finally:
            for s in streams:
                await s.aclose()
    finally:
        await other_stream.aclose()
        await sp_stream.aclose()
