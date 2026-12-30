import asyncio
from datetime import datetime, timezone, timedelta
import pytest
from conftest import login_as
from backend.app.api.v1.incidents import deliver
from backend.app.models.incidents import Incident

base = "/api/v1/incidents"


@pytest.mark.asyncio
async def test_dispatch_drill(client, db_session):
    async def auth(name):
        return {"Authorization": (await login_as(client, name))["Authorization"]}
    sp, dy, sho, pc = [await auth(name) for name in ("sp", "dysp", "sho", "pc1074")]

    async def stations(headers):
        return (await client.get("/api/v1/dashboard/district", headers=headers)).json()["stations"]

    district, urban = await stations(sp), await stations(dy)
    assert len(district) == 4 and len(urban) == 3
    assert all(s["location_source"] == "synthetic" and 13 < s["latitude"] < 14 for s in district)
    sid = next(s["station_id"] for s in urban if s["code"] == "VINOBANAGAR")
    outside = next(s["station_id"] for s in district if s not in urban)
    data = dict(client_request_id="first", station_id=sid, category="Other",
                location="Test location", description="Drill", priority="High")
    assert (await client.post(base, headers=dy, json=dict(data, station_id=outside))).status_code == 404
    assert (await client.post(base, headers=sp, json=dict(data, latitude=13))).status_code == 422
    assert (await client.post(base, headers=sp, json=dict(data, latitude=75, longitude=13))).status_code == 422
    a, b = await asyncio.gather(*(client.post(base, headers=sp, json=data) for _ in range(2)))
    assert a.status_code == b.status_code == 201, (a.text, b.text)
    iid = a.json()["id"]
    assert iid == b.json()["id"]
    path = base + "/" + iid
    assert (await client.get(path, headers=pc)).status_code == 404
    assert (await client.post(base, headers=sp, json=dict(data, location="changed"))).status_code == 409
    second = (await client.post(base, headers=sp, json=dict(data, client_request_id="second"))).json()["id"]
    now = datetime.now(timezone.utc)
    window = dict(starts=now.isoformat(), ends=(now + timedelta(hours=1)).isoformat())
    options = (await client.get(path + "/candidates", headers=sho, params=window)).json()
    eligible = [p for p in options if not p["conflict"]]
    assert eligible and len(eligible) < len(options)
    target_pc = next((p for p in eligible if "1074" in p["name"]), eligible[0])
    body = dict(window, expected_version=1, responder_id=target_pc["id"])
    results = await asyncio.gather(*(
        client.post(base + "/" + key + "/assign", headers=h, json=dict(body, client_request_id="assign"))
        for key, h in [(iid, sp), (second, sho)]))
    assert sorted(r.status_code for r in results) == [200, 409]
    winner = next(r.json() for r in results if r.status_code == 200)
    iid = winner["id"]
    path = base + "/" + iid
    async def alerts(h, kind):
        return [n for n in (await client.get("/api/v1/notifications", headers=h)).json()
                if n["kind"] == kind and n["payload"]["incident_id"] == iid]
    assert len(await alerts(sho, "INCIDENT_OPEN")) == 1
    assignment, = await alerts(pc, "INCIDENT_ASSIGNED")
    url = f"/api/v1/notifications/{assignment['id']}/read"
    assert (await client.post(url, headers=sho)).status_code == 404
    assert (await client.post(url, headers=pc)).status_code == 200
    assert (await client.get(path, headers=pc)).json()["status"] == "Assigned"
    record = await db_session.get(Incident, iid)
    record.remind_at = now
    await db_session.commit()
    await deliver(db_session)
    assert len(await alerts(sho, "INCIDENT_OVERDUE")) == 1

    async def step(h, action, version, note=""):
        return await client.post(path + "/transitions", headers=h, json=dict(
            client_request_id=action, expected_version=version, action=action, note=note))
    assert (await step(sp, "Acknowledged", 2)).status_code == 403
    assert (await step(pc, "Responding", 2)).status_code == 409
    assert (await step(pc, "Acknowledged", 2)).status_code == 200
    assert (await step(pc, "Responding", 3)).status_code == 200
    assert (await step(sp, "Resolved", 4)).status_code == 422
    assert (await step(sp, "Resolved", 4, "Test complete")).status_code == 200
    assert len((await client.get(path + "/history", headers=sp)).json()) == 5
    assert next(s for s in await stations(sp) if s["station_id"] == sid)["open_incident_count"] == 1
    options = (await client.get(path + "/candidates", headers=sho, params=window)).json()
    assert eligible[0] in options
    excluded = await client.post(base, headers=sp, json=dict(data, station_id=outside, client_request_id="outside",
                                                             latitude=13.9, longitude=75.6))
    other_path = base + "/" + excluded.json()["id"]
    assert (await client.get(other_path, headers=dy)).status_code == 404
    assert (await client.get(other_path + "/history", headers=sho)).status_code == 404
    assert (await client.get(base, headers=await auth("dcrb"))).status_code == 403
    assert (await client.post(other_path + "/transitions", headers=sp, json=dict(
        client_request_id="escalate", action="Escalated", expected_version=1))).status_code == 200
    assert (await client.post(other_path + "/transitions", headers=sp, json=dict(
        client_request_id="cancel", action="Cancelled", expected_version=2, note="Drill ended"))).status_code == 200


@pytest.mark.asyncio
async def test_station_fallback(client, db_session, test_engine, monkeypatch):
    from dataclasses import replace
    from backend.app import main
    from backend.app.models import Station
    auth = {"Authorization": (await login_as(client, "sp"))["Authorization"]}
    station = await db_session.get(Station, 1)
    station.latitude = station.longitude = station.location_source = None
    await db_session.commit()
    rows = (await client.get("/api/v1/dashboard/district", headers=auth)).json()["stations"]
    assert len(rows) == 4 and rows[0]["latitude"] is None
    # Simulate a restart after a previous upgrade added the columns but no points.
    engine, sessions = test_engine
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "SessionLocal", sessions)
    monkeypatch.setattr(main, "settings", replace(main.settings, environment="development"))
    async with main.lifespan(main.app):
        rows = (await client.get("/api/v1/dashboard/district", headers=auth)).json()["stations"]
        assert len({(r["longitude"], r["latitude"]) for r in rows}) == 4
        assert all(r["latitude"] is not None and r["longitude"] is not None for r in rows)
    await db_session.refresh(station)
    assert station.location_source == "synthetic"
    station.latitude, station.longitude = station.longitude, station.latitude
    with pytest.raises(ValueError):
        await db_session.flush()
    await db_session.rollback()
