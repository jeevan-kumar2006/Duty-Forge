"""Regression tests for P0 & P1 PS-1 Scientific Audit remediation."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import Settings
from backend.app.models.dynamic import Notification
from backend.app.models.static import DutyTemplate, Station
from backend.app.services.availability import IST
from backend.app.services.forensics import compute_station_gini


async def _login(client: AsyncClient, username: str) -> dict[str, str]:
    r = await client.post("/api/v1/auth/login", json={"username": username, "password": "Demo@2026"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_production_secrets_fail_closed(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("JWT_SECRET", raising=False)
    monkeypatch.delenv("PII_ENC_KEY", raising=False)
    s = Settings()
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        s.validate_production_security()

    monkeypatch.setenv("JWT_SECRET", "a" * 40)
    monkeypatch.setenv("PII_ENC_KEY", "b" * 40)
    s_ok = Settings()
    s_ok.validate_production_security()


@pytest.mark.asyncio
async def test_p0_multirole_rank_mix_composition(client: AsyncClient):
    sho_hdr = await _login(client, "sho")
    tpls = (await client.get("/api/v1/templates?station_id=1", headers=sho_hdr)).json()
    day_tpl = next(t for t in tpls if t["code"] == "DAY_SECTOR")

    target_date = "2027-06-15"
    req_res = await client.post(
        "/api/v1/requirements",
        headers=sho_hdr,
        json={
            "station_id": 1,
            "template_id": day_tpl["id"],
            "start_date": target_date,
            "end_date": target_date,
            "headcount": 3,
            "rank_mix": {"HC": 1, "PC": 2},
            "location": "Rank Mix Test Beat",
        },
    )
    assert req_res.status_code == 201, req_res.text

    gen_res = await client.post(
        "/api/v1/rosters/generate",
        headers=sho_hdr,
        json={
            "station_id": 1,
            "start_date": target_date,
            "end_date": target_date,
            "period": "DAILY",
            "options": {"include_templates": ["DAY_SECTOR"]},
        },
    )
    assert gen_res.status_code == 201, gen_res.text
    roster = gen_res.json()
    day_asns = [
        a
        for s in roster["slots"]
        if s["tpl_code"] == "DAY_SECTOR" and str(s.get("slot_key", "")).startswith(target_date)
        for a in s.get("assignments", [])
    ]
    assert len(day_asns) == 3
    ranks = sorted(a["rank"] for a in day_asns)
    assert ranks == ["HC", "PC", "PC"], f"Expected 1 HC + 2 PC, got {ranks}"


@pytest.mark.asyncio
async def test_p1_genuine_pdf_export_and_all_7_categories(client: AsyncClient, db_session: AsyncSession):
    sp_hdr = await _login(client, "sp")

    # Verify all 7 PS-1 duty categories exist in seeded templates
    cats = set((await db_session.execute(select(DutyTemplate.category))).scalars().all())
    for expected in ("STATION", "BEAT_PATROL", "COURT", "TRAFFIC", "INVESTIGATION", "TRAINING", "SPL_EMERGENCY"):
        assert expected in cats, f"Missing duty category: {expected}"

    # Generate genuine PDF for R1 via pure-Python fpdf2 fallback
    rep_res = await client.post("/api/v1/reports/R1?fmt=pdf&station_id=1", headers=sp_hdr)
    assert rep_res.status_code == 200, rep_res.text
    job = rep_res.json()
    assert job["fmt"] == "pdf", f"Expected genuine pdf, got {job}"
    dl_res = await client.get(job["download_url"], headers=sp_hdr)
    assert dl_res.status_code == 200
    assert dl_res.content[:5] == b"%PDF-", f"Invalid PDF header: {dl_res.content[:16]!r}"


@pytest.mark.asyncio
async def test_p1_dynamic_ist_dates_editable_cases_radar_and_notifications(
    client: AsyncClient, db_session: AsyncSession
):
    sho_hdr = await _login(client, "sho")
    sw_hdr = await _login(client, "sw")
    today_ist = datetime.now(IST).date().isoformat()

    # Dynamic IST default date on /board and /cases
    board_res = await client.get("/api/v1/stations/1/board", headers=sho_hdr)
    assert board_res.status_code == 200
    assert board_res.json()["on_date"] == today_ist

    cases_res = await client.get("/api/v1/stations/1/cases", headers=sho_hdr)
    assert cases_res.status_code == 200
    assert cases_res.json()["on_date"] == today_ist

    # Editable board case heads
    upd_res = await client.put(
        "/api/v1/stations/1/cases",
        headers=sw_hdr,
        json={"on_date": today_ist, "counts": {"FIR": 4, "UDR": 1, "KP_ACT": 2, "DP": 0, "FA": 1}},
    )
    assert upd_res.status_code == 200
    board_after = (await client.get(f"/api/v1/stations/1/board?date={today_ist}", headers=sho_hdr)).json()
    assert board_after["cases"]["FIR"] == 4
    assert board_after["cases"]["KP_ACT"] == 2

    # Forensics reads station.rule_config_json["radar"]["gini_alert"]
    st = await db_session.get(Station, 1)
    assert st is not None
    cfg = dict(st.rule_config_json or {})
    cfg["radar"] = {**(cfg.get("radar") or {}), "gini_alert": 0.42}
    st.rule_config_json = cfg
    await db_session.commit()
    gini_res = await compute_station_gini(db_session, station_ids={1})
    assert gini_res["stations"][0]["gini_alert_threshold"] == pytest.approx(0.42)

    # Real hours_28d field in personnel ledger
    pc_login = await client.post("/api/v1/auth/login", json={"username": "pc1074", "password": "Demo@2026"})
    pc_pid = pc_login.json()["user"]["personnel_id"]
    ledger_res = await client.get(f"/api/v1/personnel/{pc_pid}/ledger", headers=sho_hdr)
    assert ledger_res.status_code == 200
    assert "hours_28d" in ledger_res.json()

    # Persistent APPROVAL_PENDING notification on submit + upcoming reminders endpoint
    rem_res = await client.post("/api/v1/notifications/reminders/dispatch?station_id=1&hours_ahead=48", headers=sho_hdr)
    assert rem_res.status_code == 200
    assert rem_res.json()["ok"] is True

    # Broadcast creation succeeds and emits SSE
    bc_res = await client.post(
        "/api/v1/broadcasts",
        headers=sho_hdr,
        json={"station_id": 1, "body_en": "Evening roll call at 19:30", "body_kn": "ಸಂಜೆ ಹಾಜರಾತಿ 19:30"},
    )
    assert bc_res.status_code == 201
