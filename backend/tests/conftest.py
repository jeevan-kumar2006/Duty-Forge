"""Shared pytest fixtures using an isolated in-memory/temp SQLite DB seeded identically to prod."""
from __future__ import annotations

import os
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Point settings to a dedicated temporary test SQLite DB before importing app
_TEST_DB = Path(__file__).resolve().parent / "_test_duty_forge.db"
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_TEST_DB.as_posix()}"
os.environ["ENVIRONMENT"] = "test"

from backend.app.core.db import get_db
from backend.app.main import app
from backend.app.models import Base
from seed.generator import seed_database


@pytest_asyncio.fixture(scope="module")
async def test_engine(tmp_path_factory):
    db_file = tmp_path_factory.mktemp("dutyforge_db") / "test.db"
    eng = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}", future=True)
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_maker = async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)
    async with session_maker() as s:
        await seed_database(s, reset=False)
    yield eng, session_maker
    await eng.dispose()


@pytest_asyncio.fixture
async def db_session(test_engine):
    _eng, session_maker = test_engine
    async with session_maker() as session:
        yield session


@pytest_asyncio.fixture
async def client(test_engine):
    _eng, session_maker = test_engine

    async def _override_get_db():
        async with session_maker() as session:
            yield session

    app.dependency_overrides[get_db] = _override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


async def login_as(client: AsyncClient, username: str, password: str = "Demo@2026") -> dict:
    resp = await client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, f"Login failed for {username}: {resp.text}"
    data = resp.json()
    return {"Authorization": f"Bearer {data['access_token']}", "user": data["user"]}
