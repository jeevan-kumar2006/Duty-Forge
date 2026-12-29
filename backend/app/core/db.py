"""Async SQLAlchemy 2.0 database setup with PostgreSQL 16 + SQLite dev fallback."""
from __future__ import annotations

from collections.abc import AsyncGenerator
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from .config import settings


def _make_engine(url: str) -> AsyncEngine:
    if url.startswith("sqlite"):
        is_memory = ":memory:" in url
        if "///" in url and not is_memory:
            db_file = Path(url.split("///", 1)[1])
            db_file.parent.mkdir(parents=True, exist_ok=True)
        kwargs: dict = {
            "echo": False,
            "future": True,
            "connect_args": {"check_same_thread": False, "timeout": 30},
        }
        if not is_memory:
            kwargs["poolclass"] = NullPool
        eng = create_async_engine(url, **kwargs)

        @event.listens_for(eng.sync_engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _conn_record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON;")
            cur.execute("PRAGMA journal_mode=WAL;")
            cur.execute("PRAGMA synchronous=NORMAL;")
            cur.execute("PRAGMA busy_timeout=5000;")
            cur.close()

        return eng

    return create_async_engine(
        url,
        echo=False,
        future=True,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=20,
    )


engine: AsyncEngine = _make_engine(settings.database_url)
SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with SessionLocal() as session:
        yield session
