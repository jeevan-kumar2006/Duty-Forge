"""Offline regression checks for SMS routing. No external network requests."""
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from conftest import login_as
from backend.app.models.auth import AppUser
from backend.app.models.dynamic import SmsOutbox
from backend.app.services import sms_service as sms


@pytest.fixture
def gateway(monkeypatch):
    sms.set_sms_live_armed(False)
    for key, value in {
        "SMS_PROVIDER": "textbee", "TEXTBEE_API_KEY": "test-only",
        "TEXTBEE_DRY_RUN": "false", "TEXTBEE_SIM_SLOT": "1",
        "TEXTBEE_DAILY_CAP": "20", "TEXTBEE_ALLOWED_PHONES": "+919876500003",
    }.items():
        monkeypatch.setenv(key, value)
    yield
    sms.set_sms_live_armed(False)


async def headers(client):
    return {"Authorization": (await login_as(client, "sho"))["Authorization"]}


@pytest.mark.asyncio
async def test_fail_closed(client, gateway, monkeypatch):
    h = await headers(client)
    for key, value in [("SMS_PROVIDER", "simulated"), ("TEXTBEE_DRY_RUN", "true"),
                       ("TEXTBEE_SIM_SLOT", "9"), ("TEXTBEE_API_KEY", ""),
                       ("TEXTBEE_ALLOWED_PHONES", "")]:
        with monkeypatch.context() as env:
            env.setenv(key, value)
            res = await client.post("/api/v1/notifications/sms/mode", headers=h, json={"enabled": True})
            assert res.status_code == 409 and key in res.text and "test-only" not in res.text
            assert not sms.is_sms_live_armed()


@pytest.mark.asyncio
async def test_link_notice_and_isolated_test(client, db_session, gateway):
    h = await headers(client)
    api = "/api/v1/"
    number = "9876500003"
    account = await db_session.scalar(select(AppUser).where(AppUser.username == "pc1074"))
    link = api + "notifications/sms/contacts/" + account.personnel_id
    assert (await client.patch(link, headers=h, json={"phone": "9876500011"})).status_code == 422
    assert (await client.patch(link, headers=h, json={"phone": number})).status_code == 200
    contacts = await client.get(api + "notifications/sms/contacts?station_id=1", headers=h)
    assert number not in contacts.text
    assert any(c["id"] == account.personnel_id and c["allowed"] for c in contacts.json())
    body = dict(role="PERSONNEL", recipient=account.id, message="Private notice", sms=True)
    assert (await client.post(api + "notices", headers=h, json=body)).status_code == 409
    assert (await client.post(api + "notifications/sms/mode", headers=h, json={"enabled": True})).status_code == 200
    result = await client.post(api + "notices", headers=h, json=body)
    assert result.json()["sms_queued"] == 1
    mock = AsyncMock()
    http = mock.__aenter__.return_value
    response = http.post.return_value
    response.status_code = 200
    response.headers = {}
    response.json = lambda: {"data": {"success": True, "smsBatchId": "test-batch"}}
    with patch("httpx.AsyncClient", return_value=mock):
        test = await client.post(api + "notifications/sms/test", headers=h, json={"phone": number})
        assert test.json()["batch_id"] == "test-batch"
        assert http.post.await_count == 1
        row = await db_session.scalar(select(SmsOutbox).where(SmsOutbox.template_code == "NOTICE"))
        assert row.status == "QUEUED" and "Private notice" not in row.message_text
        assert (await sms.dispatch_queued_sms(db_session))["sent"] == 1
        data = http.post.await_args.kwargs["json"]
        assert data["recipients"] == ["+91" + number] and data["simSlotIndex"] == 1
        assert "simSlot" not in data
        await sms.dispatch_queued_sms(db_session)
        assert http.post.await_count == 2
        broadcast = dict(station_id=1, body_en="Sensitive station message")
        feed = await client.post(api + "broadcasts", headers=h, json=broadcast)
        assert feed.json()["sms_queued"] == 0
        feed = await client.post(api + "broadcasts", headers=h, json={**broadcast, "sms": True})
        assert feed.json()["sms_queued"] == 1
        assert (await sms.dispatch_queued_sms(db_session))["sent"] == 1
        assert "Sensitive station message" not in http.post.await_args.kwargs["json"]["message"]


@pytest.mark.asyncio
async def test_no_replay_after_restart_and_no_false_acceptance(db_session, gateway):
    async def entry(key):
        return await sms.enqueue_sms(db_session, idempotency_key=key, phone_raw="9876500003",
                                     template_code="NOTICE")
    old = await entry("old-message")
    sms.set_sms_live_armed(True)
    new = await entry("new-message")
    mock = AsyncMock()
    response = mock.__aenter__.return_value.post.return_value
    response.status_code = 200
    response.headers = {}
    response.json = lambda: {"data": {"success": False}}
    with patch("httpx.AsyncClient", return_value=mock):
        await sms.dispatch_queued_sms(db_session)
        assert old.status == "CANCELLED" and new.status == "FAILED"
        assert mock.__aenter__.return_value.post.await_count == 1
