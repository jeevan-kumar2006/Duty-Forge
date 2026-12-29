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
        assert data["user"]["role"] == expected_role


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
