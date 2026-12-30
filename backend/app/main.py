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
    notices,
    district_forensics,
    domino_simulate,
    leave,
    personnel,
    reports_notify_audit,
    rosters,
    rotation_ops,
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
    settings.validate_production_security()
    # Ensure schema exists and auto-seed empty local SQLite dev DB (PG uses Alembic migrations)
    if settings.is_sqlite:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            # Older local installs use create_all rather than Alembic; add any new columns idempotently.
            table_upgrades = {
                "station": (
                    ("latitude", "FLOAT"),
                    ("longitude", "FLOAT"),
                    ("location_source", "VARCHAR(16)"),
                ),
                "duty_requirement": (
                    ("location", "TEXT"),
                    ("rank_mix", "JSON"),
                    ("skill_overrides", "JSON"),
                    ("holidays", "JSON"),
                    ("cancelled", "BOOLEAN NOT NULL DEFAULT 0"),
                ),
                "roster": (
                    ("parent_roster_id", "INTEGER"),
                ),
                "notification": (("to_user_id", "VARCHAR(36)"), ("delivered_at", "DATETIME"), ("acknowledged_at", "DATETIME")),
                "assignment": (
                    ("acknowledged_at", "DATETIME"),
                    ("duty_status", "VARCHAR(16) NOT NULL DEFAULT 'SCHEDULED'"),
                    ("actual_start", "DATETIME"),
                    ("actual_end", "DATETIME"),
                    ("actual_hours", "NUMERIC(5,2)"),
                    ("extended_minutes", "INTEGER NOT NULL DEFAULT 0"),
                    ("extension_reason", "TEXT"),
                ),
            }
            for tbl_name, cols_to_add in table_upgrades.items():
                existing_cols = await conn.run_sync(
                    lambda sync, t=tbl_name: {c["name"] for c in inspect(sync).get_columns(t)}
                )
                for col_name, col_type in cols_to_add:
                    if col_name not in existing_cols:
                        await conn.exec_driver_sql(
                            f"ALTER TABLE {tbl_name} ADD COLUMN {col_name} {col_type}"
                        )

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
    from .services.sms_service import sms_worker
    sms_task = asyncio.create_task(sms_worker())
    task = asyncio.create_task(incidents.worker())
    try:
        yield
    finally:
        task.cancel()
        sms_task.cancel()
        with suppress(asyncio.CancelledError):
            await sms_task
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
    app.include_router(notices.router, prefix=prefix)
    app.include_router(incidents.router, prefix=prefix)
    app.include_router(auth.router, prefix=prefix)
    app.include_router(personnel.router, prefix=prefix)
    app.include_router(personnel.me_router, prefix=prefix)
    app.include_router(stations.router, prefix=prefix)
    app.include_router(status_rollcall.router, prefix=prefix)
    app.include_router(leave.router, prefix=prefix)
    app.include_router(templates.router, prefix=prefix)
    app.include_router(rosters.router, prefix=prefix)
    app.include_router(rotation_ops.router, prefix=prefix)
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
