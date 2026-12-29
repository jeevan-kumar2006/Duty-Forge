"""Tests for Special Deployment (formerly Bandobast) simulation, persistence, commit notifications, and delete."""
from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_special_deployment_lifecycle_and_enriched_labels(client):
    async def auth_header(username: str) -> dict[str, str]:
        r = await client.post("/api/v1/auth/login", json={"username": username, "password": "Demo@2026"})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    sp_hdr = await auth_header("sp")

    # 1. Preview live allocation (returns enriched officer label + name_en)
    sim_res = await client.post(
        "/api/v1/simulate/harvest",
        headers=sp_hdr,
        json={
            "name": "VIP Town Hall Security",
            "during_start": "2026-07-28T10:00:00+05:30",
            "during_end": "2026-07-28T16:00:00+05:30",
            "transit_hours": 2,
            "quota": {"PC": 3, "HC": 1},
        },
    )
    assert sim_res.status_code == 200, sim_res.text
    sim = sim_res.json()
    assert "draws" in sim and "station_slack" in sim and "elapsed_ms" in sim
    for d in sim["draws"]:
        assert d.get("label")
        assert d.get("name_en")

    # 2. Create planned deployment
    create_res = await client.post(
        "/api/v1/bandobast",
        headers=sp_hdr,
        json={
            "name": "VIP Town Hall Security",
            "location": "Town Hall, Shivamogga",
            "during_start": "2026-07-28T10:00:00+05:30",
            "during_end": "2026-07-28T16:00:00+05:30",
            "transit_hours": 2,
            "quota": {"PC": 3, "HC": 1},
        },
    )
    assert create_res.status_code == 201, create_res.text
    ev_id = create_res.json()["id"]

    # 3. List shows uncommitted event
    list_res = await client.get("/api/v1/bandobast", headers=sp_hdr)
    assert list_res.status_code == 200
    row = next(e for e in list_res.json() if e["id"] == ev_id)
    assert row["committed"] is False
    assert row["draws_count"] == 0

    # 4. Commit deployment
    commit_res = await client.post(f"/api/v1/bandobast/{ev_id}/commit-harvest", headers=sp_hdr)
    assert commit_res.status_code == 200, commit_res.text
    committed = commit_res.json()
    assert committed["ok"] is True
    assert committed["event_id"] == ev_id

    # 5. List reflects committed status & draws
    list_after = await client.get("/api/v1/bandobast", headers=sp_hdr)
    row_after = next(e for e in list_after.json() if e["id"] == ev_id)
    assert row_after["committed"] == (len(committed["draws"]) > 0)
    assert row_after["draws_count"] == len(committed["draws"])

    # 6. DCRB cannot create or delete
    dcrb_hdr = await auth_header("dcrb")
    forbid_del = await client.delete(f"/api/v1/bandobast/{ev_id}", headers=dcrb_hdr)
    assert forbid_del.status_code == 403

    # 7. SP can delete deployment cleanly
    del_res = await client.delete(f"/api/v1/bandobast/{ev_id}", headers=sp_hdr)
    assert del_res.status_code == 200, del_res.text
    assert del_res.json()["ok"] is True

    list_final = await client.get("/api/v1/bandobast", headers=sp_hdr)
    assert all(e["id"] != ev_id for e in list_final.json())
