"""FastAPI application entrypoint for Duty Forge PS 1."""
from __future__ import annotations

import logging
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select

from .api.v1 import (
    auth,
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
from .models import AppUser, Base, Station

logger = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Ensure schema exists and auto-seed empty local SQLite dev DB (PG uses Alembic migrations)
    if settings.is_sqlite:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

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
                logger.info(
                    "Duty Forge SQLite ready (%s): %d users present",
                    settings.database_url,
                    user_count,
                )
    yield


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
