"""Seed integrity & Page 6 Vinobanagar ground-truth board tests."""
from __future__ import annotations

import pytest
from httpx import AsyncClient

from conftest import login_as


@pytest.mark.asyncio
async def test_four_stations_seeded(client: AsyncClient):
    auth = await login_as(client, "sp")
    resp = await client.get("/api/v1/stations", headers={"Authorization": auth["Authorization"]})
    assert resp.status_code == 200
    stations = resp.json()
    codes = {s["code"] for s in stations}
    assert codes == {"VINOBANAGAR", "DODDAPETE", "KOTE", "TUNGA_NAGAR"}


@pytest.mark.asyncio
async def test_vinobanagar_exact_p6_strength_and_hg_excluded(client: AsyncClient):
    auth = await login_as(client, "sw")
    headers = {"Authorization": auth["Authorization"]}
    stations = (await client.get("/api/v1/stations", headers=headers)).json()
    vb = next(s for s in stations if s["code"] == "VINOBANAGAR")

    strength = (await client.get(f"/api/v1/stations/{vb['id']}/strength", headers=headers)).json()
    by_rank = {r["rank"]: r for r in strength["rows"]}

    assert by_rank["PI"]["sanctioned"] == 1 and by_rank["PI"]["actual"] == 1 and by_rank["PI"]["vacant"] == 0
    assert by_rank["PSI"]["sanctioned"] == 4 and by_rank["PSI"]["actual"] == 3 and by_rank["PSI"]["vacant"] == 1
    assert by_rank["ASI"]["sanctioned"] == 6 and by_rank["ASI"]["actual"] == 6 and by_rank["ASI"]["vacant"] == 0
    assert by_rank["HC"]["sanctioned"] == 13 and by_rank["HC"]["actual"] == 13 and by_rank["HC"]["vacant"] == 0
    assert by_rank["PC"]["sanctioned"] == 25 and by_rank["PC"]["actual"] == 24 and by_rank["PC"]["vacant"] == 1
    # Auxiliary HG excluded from sanctioned/actual totals
    assert "HG" not in by_rank
    assert strength["auxiliary_hg_count"] == 5
    assert strength["sanctioned_total"] == 49
    assert strength["actual_total"] == 47
    assert strength["vacant_total"] == 2


@pytest.mark.asyncio
async def test_vinobanagar_board_drifts_d1_to_d4(client: AsyncClient):
    auth = await login_as(client, "sw")
    headers = {"Authorization": auth["Authorization"]}
    vb_id = (await client.get("/api/v1/stations", headers=headers)).json()[0]["id"]
    board = (await client.get(f"/api/v1/stations/{vb_id}/board?date=2026-07-28", headers=headers)).json()

    assert board["station"]["name_kn"] == "ವಿನೋಬನಗರ ಪೊಲೀಸ್ ಠಾಣೆ"
    assert set(board["cases"].keys()) == {"FIR", "UDR", "KP_ACT", "DP", "FA"}
    drift_codes = {d["code"] for d in board["drifts"]}
    assert drift_codes == {"D1", "D2", "D3", "D4"}
    assert board["conservation"]["publish_blocked"] is True
    assert len(board["auxiliary_hg"]) == 5


@pytest.mark.asyncio
async def test_tunga_nagar_forensics_anomaly_seeded(client: AsyncClient):
    auth = await login_as(client, "sp")
    headers = {"Authorization": auth["Authorization"]}
    burden = (await client.get("/api/v1/forensics/burden?days=60", headers=headers)).json()
    labels = {o["label"]: o for o in burden["officers"]}
    assert "PC-2207" in labels and labels["PC-2207"]["removals"] == 11
    assert "PC-2231" in labels and labels["PC-2231"]["additions"] == 11
    assert labels["PC-2207"]["net_burden_su"] < 0
    assert labels["PC-2231"]["net_burden_su"] > 0

    clusters = (await client.get("/api/v1/forensics/reason-clusters?days=60", headers=headers)).json()
    assert clusters["total_overrides"] >= 11
    assert clusters["vague_ratio"] > 0.5


@pytest.mark.asyncio
@pytest.mark.parametrize(("username", "count"), [("sp", 4), ("dysp", 3)])
async def test_district_grid_scope_and_metrics(client: AsyncClient, username, count):
    auth = await login_as(client, username)
    headers = {"Authorization": auth["Authorization"]}
    response = await client.get("/api/v1/dashboard/district", headers=headers)
    assert response.status_code == 200
    dashboard = response.json()
    stations = dashboard["stations"]
    assert len(stations) == count
    assert all(s["subdivision_name"] and 0 <= s["gini"] <= 1 for s in stations)
    for key in ("sanctioned", "actual", "vacant"):
        assert sum(s[f"{key}_total"] for s in stations) == dashboard["totals"][key]
    if username == "dysp":
        assert len({s["subdivision_id"] for s in stations}) == 1
        assert (await client.get("/api/v1/audit", headers=headers)).status_code == 403
