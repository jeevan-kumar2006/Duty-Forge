"""Application settings loaded from environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List


REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SQLITE_PATH = REPO_ROOT / "backend" / "duty_forge.db"


def _resolve_database_url() -> str:
    raw = os.getenv("DATABASE_URL")
    if not raw:
        return f"sqlite+aiosqlite:///{DEFAULT_SQLITE_PATH.as_posix()}"
    if raw.startswith("sqlite") and "///" in raw and ":memory:" not in raw:
        scheme, path_part = raw.split("///", 1)
        p = Path(path_part)
        if not p.is_absolute():
            p = (REPO_ROOT / p).resolve()
        return f"{scheme}///{p.as_posix()}"
    return raw


@dataclass(frozen=True)
class Settings:
    app_name: str = "Duty Forge — Shivamogga District Police HRMS"
    api_prefix: str = "/api/v1"
    environment: str = field(default_factory=lambda: os.getenv("ENVIRONMENT", "development"))
    database_url: str = field(default_factory=_resolve_database_url)
    jwt_secret: str = field(
        default_factory=lambda: os.getenv(
            "JWT_SECRET", "duty-forge-dev-jwt-secret-change-in-production-2026"
        )
    )
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = field(
        default_factory=lambda: int(os.getenv("ACCESS_TOKEN_MINUTES", "15"))
    )
    refresh_token_days: int = field(
        default_factory=lambda: int(os.getenv("REFRESH_TOKEN_DAYS", "7"))
    )
    pii_enc_key: str = field(
        default_factory=lambda: os.getenv(
            "PII_ENC_KEY", "duty-forge-dev-pii-key-change-in-production-2026"
        )
    )
    allowed_origins: List[str] = field(
        default_factory=lambda: [
            o.strip()
            for o in os.getenv(
                "ALLOWED_ORIGINS",
                "http://localhost:5173,http://127.0.0.1:5173,https://localhost,http://localhost:3000",
            ).split(",")
            if o.strip()
        ]
    )
    engine_version: str = field(default_factory=lambda: os.getenv("ENGINE_VERSION", "0.3.0"))
    reports_dir: Path = field(
        default_factory=lambda: Path(os.getenv("REPORTS_DIR", str(REPO_ROOT / "backend" / "reports_out")))
    )
    seed_default_password: str = field(
        default_factory=lambda: os.getenv("SEED_DEFAULT_PASSWORD", "Demo@2026")
    )

    @property
    def is_postgres(self) -> bool:
        return self.database_url.startswith("postgres")

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


settings = Settings()
