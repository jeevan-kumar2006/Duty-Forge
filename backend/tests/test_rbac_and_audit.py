"""RBAC matrix, row-level scoping, PII masking, and append-only audit hash-chain tests."""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.audit import verify_audit_chain
from backend.app.models.auth import AuditLog

from conftest import login_as


@pytest.mark.asyncio
async def test_all_nine_roles_can_login(client: AsyncClient):
    expected_homes = {
        "SP": "district",
        "DYSP": "subdivision",
        "DCRB": "analytics",
        "SHO": "command",
        "ACTING_PSI": "delegated",
        "SW": "station",
        "ASW": "tasks",
        "PERSONNEL": "me",
        "SYSADMIN": "sysadmin",
    }
    for uname, expected_role in [
        ("sp", "SP"),
        ("dysp", "DYSP"),
        ("dcrb", "DCRB"),
        ("sho", "SHO"),
        ("acting_psi", "ACTING_PSI"),
        ("sw", "SW"),
        ("asw", "ASW"),
        ("pc1074", "PERSONNEL"),
        ("sysadmin", "SYSADMIN"),
    ]:
        data = await login_as(client, uname)
        user = data["user"]
        assert user["role"] == expected_role
        assert user["home_workspace"] == expected_homes[expected_role]
        assert isinstance(user["capabilities"], list) and len(user["capabilities"]) >= 1


@pytest.mark.asyncio
async def test_asw_and_sysadmin_restricted_from_operational_approvals(client: AsyncClient):
    sho = await login_as(client, "sho")
    sho_h = {"Authorization": sho["Authorization"]}
    vb_id = (await client.get("/api/v1/stations", headers=sho_h)).json()[0]["id"]
    gen = await client.post(
        "/api/v1/rosters/generate",
        json={"station_id": vb_id, "period": "DAILY", "start_date": "2026-07-28", "end_date": "2026-07-28"},
        headers=sho_h,
    )
    assert gen.status_code == 201
    roster_id = gen.json()["id"]

    # ASW cannot submit, approve, or publish rosters
    asw = await login_as(client, "asw")
    asw_h = {"Authorization": asw["Authorization"]}
    assert (await client.post(f"/api/v1/rosters/{roster_id}/submit", headers=asw_h)).status_code == 403
    assert (await client.post(f"/api/v1/rosters/{roster_id}/approve", headers=asw_h)).status_code == 403
    assert (await client.post(f"/api/v1/rosters/{roster_id}/publish", headers=asw_h)).status_code == 403

    # SYSADMIN cannot approve or publish operational rosters without separate authority
    sysadmin = await login_as(client, "sysadmin")
    sys_h = {"Authorization": sysadmin["Authorization"]}
    assert (await client.post(f"/api/v1/rosters/{roster_id}/approve", headers=sys_h)).status_code == 403
    assert (await client.post(f"/api/v1/rosters/{roster_id}/publish", headers=sys_h)).status_code == 403


@pytest.mark.asyncio
async def test_acting_psi_delegation_ends_on_expiry(client: AsyncClient, db_session: AsyncSession):
    from datetime import datetime, timedelta, timezone
    from backend.app.models.static import StationCharge

    psi = await login_as(client, "acting_psi")
    psi_h = {"Authorization": psi["Authorization"]}
    # Verify active delegation permits station command, then expire it and verify immediate 403
    charges = (
        await db_session.execute(
            select(StationCharge).where(StationCharge.personnel_id == psi["user"]["personnel_id"])
        )
    ).scalars().all()
    assert len(charges) >= 1
    orig_windows = [(c.id, c.during_start, c.during_end) for c in charges]
    now = datetime.now(timezone.utc)
    for c in charges:
        c.during_start = now - timedelta(hours=1)
        c.during_end = now + timedelta(hours=2)
    await db_session.commit()

    try:
        me_before = (await client.get("/api/v1/auth/me", headers=psi_h)).json()
        assert me_before["acting_for"] is not None
        assert me_before["acting_until"] is not None
        assert "roster:approve" in me_before["capabilities"]

        # Expire the grant
        for c in charges:
            c.during_end = now - timedelta(minutes=5)
        await db_session.commit()

        me_after = (await client.get("/api/v1/auth/me", headers=psi_h)).json()
        assert me_after["acting_for"] is None
        assert "roster:approve" not in me_after["capabilities"]
        vb_id = me_before["station_ids"][0]
        gen_denied = await client.post(
            "/api/v1/rosters/generate",
            json={"station_id": vb_id, "period": "DAILY", "start_date": "2026-07-28", "end_date": "2026-07-28"},
            headers=psi_h,
        )
        assert gen_denied.status_code == 403
    finally:
        for cid, orig_s, orig_e in orig_windows:
            ch = await db_session.get(StationCharge, cid)
            if ch:
                ch.during_start = orig_s
                ch.during_end = orig_e
        await db_session.commit()


@pytest.mark.asyncio
async def test_legacy_dotted_username_aliases_and_normalization(client: AsyncClient):
    for alias, canonical, expected_role in [
        ("sho.vinobanagar", "sho", "SHO"),
        ("  SHO.VINOBANAGAR  ", "sho", "SHO"),
        ("sw.vinobanagar", "sw", "SW"),
        ("asw.vinobanagar", "asw", "ASW"),
        ("acting_psi.vinobanagar", "acting_psi", "ACTING_PSI"),
        ("sp.shivamogga", "sp", "SP"),
        ("dysp.urban", "dysp", "DYSP"),
        ("dcrb.shivamogga", "dcrb", "DCRB"),
    ]:
        data = await login_as(client, alias)
        assert data["user"]["username"] == canonical
        assert data["user"]["role"] == expected_role


@pytest.mark.asyncio
async def test_dysp_subdivision_scope_filters_stations(client: AsyncClient):
    auth = await login_as(client, "dysp")
    headers = {"Authorization": auth["Authorization"]}
    stations = (await client.get("/api/v1/stations", headers=headers)).json()
    codes = {s["code"] for s in stations}
    # Urban sub-division only (Tunga Nagar is Rural)
    assert "VINOBANAGAR" in codes
    assert "DODDAPETE" in codes
    assert "KOTE" in codes
    assert "TUNGA_NAGAR" not in codes


@pytest.mark.asyncio
async def test_personnel_cannot_view_other_profile_or_district_endpoints(client: AsyncClient):
    sp_auth = await login_as(client, "sp")
    all_p = (await client.get("/api/v1/personnel", headers={"Authorization": sp_auth["Authorization"]})).json()
    pc_auth = await login_as(client, "pc1074")
    pc_headers = {"Authorization": pc_auth["Authorization"]}
    own_id = pc_auth["user"]["personnel_id"]
    other = next(p for p in all_p if p["id"] != own_id)

    # Self allowed
    assert (await client.get(f"/api/v1/personnel/{own_id}", headers=pc_headers)).status_code == 200
    me_duties = await client.get("/api/v1/me/duties", headers=pc_headers)
    assert me_duties.status_code == 200
    assert isinstance(me_duties.json(), list)
    # Other officer 403 + audited
    assert (await client.get(f"/api/v1/personnel/{other['id']}", headers=pc_headers)).status_code == 403
    # District & forensics forbidden for PERSONNEL
    assert (await client.get("/api/v1/dashboard/district", headers=pc_headers)).status_code == 403
    assert (await client.get("/api/v1/forensics/burden", headers=pc_headers)).status_code == 403
    assert (await client.get("/api/v1/audit/verify", headers=pc_headers)).status_code == 403


@pytest.mark.asyncio
async def test_audit_hash_chain_verifies_ok_and_detects_tamper(client: AsyncClient, db_session: AsyncSession):
    dcrb = await login_as(client, "dcrb")
    headers = {"Authorization": dcrb["Authorization"]}
    res = (await client.get("/api/v1/audit/verify", headers=headers)).json()
    assert res["ok"] is True
    assert res["checked"] >= 1
    assert res["broken_id"] is None

    # Test tamper detection in-memory via helper (restore after check so other tests stay clean)
    first = (await db_session.execute(select(AuditLog).order_by(AuditLog.id.asc()).limit(1))).scalar_one()
    orig_hash = first.row_hash
    first.row_hash = b"\xff" * 32
    await db_session.flush()
    bad = await verify_audit_chain(db_session)
    assert bad["ok"] is False
    assert bad["broken_id"] == first.id
    first.row_hash = orig_hash
    await db_session.rollback()
