"""FastAPI application entrypoint for Duty Forge PS 1."""
from __future__ import annotations

import logging
import asyncio
from contextlib import suppress
from sqlalchemy import inspect
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select

from .api.v1 import (
    auth,
    incidents,
    district_forensics,
    domino_simulate,
    leave,
    personnel,
    reports_notify_audit,
    rosters,
    stations,
    status_rollcall,
    templates,
)
from .core.config import REPO_ROOT, settings
from .core.db import SessionLocal, engine
from .models import AppUser, Base, Station, AuditLog

logger = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Ensure schema exists and auto-seed empty local SQLite dev DB (PG uses Alembic migrations)
    if settings.is_sqlite:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            # Older local installs use create_all rather than Alembic.
            columns = await conn.run_sync(lambda sync: {c["name"] for c in inspect(sync).get_columns("station")})
            for name, kind in (("latitude", "FLOAT"), ("longitude", "FLOAT"), ("location_source", "VARCHAR(16)")):
                if name not in columns:
                    await conn.exec_driver_sql(f"ALTER TABLE station ADD COLUMN {name} {kind}")

        async with SessionLocal() as session:
            user_count = (await session.execute(select(func.count(AppUser.id)))).scalar_one()
            if user_count == 0:
                if str(REPO_ROOT) not in sys.path:
                    sys.path.insert(0, str(REPO_ROOT))
                from seed.generator import seed_database

                has_stations = (await session.execute(select(func.count(Station.id)))).scalar_one() > 0
                res = await seed_database(session, reset=has_stations)
                logger.info(
                    "Duty Forge SQLite auto-seed complete (%s): users=%s",
                    settings.database_url,
                    res.get("users", []),
                )
            else:
                # An earlier migration may already have added the columns but left them empty.
                if (settings.environment == "development"
                        and await session.scalar(select(Station.id).where(
                            Station.latitude.is_(None), Station.longitude.is_(None),
                            Station.location_source.is_(None)).limit(1))
                        and await session.scalar(select(AuditLog.id).where(
                            AuditLog.action == "SEED_INITIALIZE", AuditLog.entity_id == "district:shivamogga"))):
                    if str(REPO_ROOT) not in sys.path:
                        sys.path.insert(0, str(REPO_ROOT))
                    from seed.generator import fill_demo_locations
                    await fill_demo_locations(session)
                    await session.commit()
                logger.info(
                    "Duty Forge SQLite ready (%s): %d users present",
                    settings.database_url,
                    user_count,
                )
    task = asyncio.create_task(incidents.worker())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version=settings.engine_version,
        openapi_url=f"{settings.api_prefix}/openapi.json",
        docs_url=f"{settings.api_prefix}/docs",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["ETag"],
    )

    prefix = settings.api_prefix
    app.include_router(incidents.router, prefix=prefix)
    app.include_router(auth.router, prefix=prefix)
    app.include_router(personnel.router, prefix=prefix)
    app.include_router(personnel.me_router, prefix=prefix)
    app.include_router(stations.router, prefix=prefix)
    app.include_router(status_rollcall.router, prefix=prefix)
    app.include_router(leave.router, prefix=prefix)
    app.include_router(templates.router, prefix=prefix)
    app.include_router(rosters.router, prefix=prefix)
    app.include_router(domino_simulate.router, prefix=prefix)
    app.include_router(district_forensics.router, prefix=prefix)
    app.include_router(reports_notify_audit.router, prefix=prefix)

    @app.get(f"{prefix}/health", tags=["health"])
    async def health():
        return {
            "ok": True,
            "service": "duty-forge-api",
            "engine_version": settings.engine_version,
            "dialect": "postgresql" if settings.is_postgres else "sqlite",
        }

    return app


app = create_app()
