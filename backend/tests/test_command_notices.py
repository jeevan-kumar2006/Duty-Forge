"""Command notices use login-specific inboxes, including non-personnel roles."""
import pytest
from sqlalchemy import select

from backend.app.models.auth import AppUser, UserScope
from backend.app.models.static import Station
from conftest import login_as


async def auth(client, username):
    return {"Authorization": (await login_as(client, username))["Authorization"]}


@pytest.mark.asyncio
async def test_individual_notice_and_scope(client):
    sp, dy, sho, pc = [await auth(client, u) for u in ("sp", "dysp", "sho", "pc1074")]
    url = "/api/v1/notices"
    inbox = "/api/v1/notifications"
    assert (await client.get(url + "/recipients", headers=pc)).status_code == 403
    options = (await client.get(url + "/recipients", headers=sp)).json()
    target = next(o for o in options if o["role"] == "DYSP")
    data = dict(role="DYSP", recipient=target["id"], message="Review the roster", priority="important")
    for sender in (pc, sho):
        assert (await client.post(url, headers=sender, json=data)).status_code == 403
    result = await client.post(url, headers=sp, json=data)
    assert result.status_code == 201 and result.json()["count"] == 1
    item = next(n for n in (await client.get(inbox, headers=dy)).json() if n["kind"] == "NOTICE")
    assert item["payload"]["priority"] == "important"
    assert not item["read_at"]
    assert all(n["id"] != item["id"] for n in (await client.get(inbox, headers=sho)).json())
    for action in ("read", "acknowledge"):
        path = f"{inbox}/{item['id']}/{action}"
        assert (await client.post(path, headers=sho)).status_code == 404
        assert (await client.post(path, headers=dy)).status_code == 200


@pytest.mark.asyncio
async def test_group_independent_read_and_station_scope(client, db_session):
    sho = await auth(client, "sho")
    pc = await auth(client, "pc1074")
    original = await db_session.scalar(select(AppUser).where(AppUser.username == "pc1074"))
    home = await db_session.scalar(select(UserScope.station_id).where(UserScope.user_id == original.id))
    other = await db_session.scalar(select(Station.id).where(Station.id != home))
    for username, station in [("peer", home), ("outside", other)]:
        account = AppUser(username=username, role="PERSONNEL", pwd_argon2=original.pwd_argon2)
        db_session.add(account)
        await db_session.flush()
        db_session.add(UserScope(user_id=account.id, station_id=station))
    await db_session.commit()
    peer = await auth(client, "peer")
    data = dict(role="PERSONNEL", message="Briefing reminder")
    url = "/api/v1/notices"
    blocked = await client.post(url, headers=sho, json=dict(data, recipient=account.id))
    assert blocked.status_code == 403
    home_personnel_count = len(
        (
            await db_session.execute(
                select(AppUser.id)
                .join(UserScope, UserScope.user_id == AppUser.id)
                .where(AppUser.role == "PERSONNEL", UserScope.station_id == home)
            )
        ).scalars().all()
    )
    assert (await client.post(url, headers=sho, json=data)).json()["count"] == home_personnel_count

    async def latest(headers):
        rows = (await client.get("/api/v1/notifications", headers=headers)).json()
        return next(n for n in rows if n["kind"] == "NOTICE")

    message = await latest(pc)
    assert message["payload"]["priority"] == "normal"
    path = f"/api/v1/notifications/{message['id']}/read"
    assert (await client.post(path, headers=peer)).status_code == 404
    assert (await client.post(path, headers=pc)).status_code == 200
    assert (await latest(pc))["read_at"]
    assert not (await latest(peer))["read_at"]
