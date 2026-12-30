"""Application settings loaded from environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

from dotenv import load_dotenv, dotenv_values

REPO_ROOT = Path(__file__).resolve().parents[3]
# Load backend/.env (preferred) and repo-root .env without overriding explicit shell env vars
load_dotenv(REPO_ROOT / "backend" / ".env", override=False)
load_dotenv(REPO_ROOT / ".env", override=False)
# Older installs store the gateway settings alongside the infra template.
for key, value in dotenv_values(REPO_ROOT / "infra" / ".env").items():
    if value is not None and (key == "SMS_PROVIDER" or key.startswith("TEXTBEE_")):
        os.environ.setdefault(key, value)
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
    environment: str = field(
        default_factory=lambda: (os.getenv("APP_ENV") or os.getenv("ENVIRONMENT") or "development").strip().lower()
    )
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
                "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5175,http://127.0.0.1:5175,https://localhost,http://localhost:3000",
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
    sms_provider: str = field(default_factory=lambda: os.getenv("SMS_PROVIDER", "simulated"))
    textbee_api_key: str = field(default_factory=lambda: os.getenv("TEXTBEE_API_KEY", ""))
    textbee_device_id: str = field(default_factory=lambda: os.getenv("TEXTBEE_DEVICE_ID", ""))
    textbee_sim_slot: str = field(default_factory=lambda: os.getenv("TEXTBEE_SIM_SLOT", ""))
    textbee_dry_run: bool = field(
        default_factory=lambda: os.getenv("TEXTBEE_DRY_RUN", "true").strip().lower() != "false"
    )
    textbee_daily_cap: int = field(
        default_factory=lambda: int(os.getenv("TEXTBEE_DAILY_CAP", "40")) if os.getenv("TEXTBEE_DAILY_CAP", "40").isdecimal() else 0
    )
    textbee_allowed_phones: List[str] = field(
        default_factory=lambda: [
            p.strip()
            for p in os.getenv("TEXTBEE_ALLOWED_PHONES", "").split(",")
            if p.strip()
        ]
    )

    @property
    def is_postgres(self) -> bool:
        return self.database_url.startswith("postgres")

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    def validate_production_security(self) -> None:
        """Fail closed when running in production with default or weak secrets."""
        env = (os.getenv("APP_ENV") or os.getenv("ENVIRONMENT") or self.environment).strip().lower()
        if env != "production":
            return
        jwt_val = os.getenv("JWT_SECRET", self.jwt_secret)
        pii_val = os.getenv("PII_ENC_KEY", self.pii_enc_key)
        if (
            not jwt_val
            or len(jwt_val) < 32
            or "change-in-production" in jwt_val
            or "dev-jwt" in jwt_val
        ):
            raise RuntimeError("APP_ENV=production requires a strong JWT_SECRET (>=32 chars, non-default).")
        if (
            not pii_val
            or len(pii_val) < 32
            or "change-in-production" in pii_val
            or "dev-pii" in pii_val
        ):
            raise RuntimeError("APP_ENV=production requires a strong PII_ENC_KEY (>=32 chars, non-default).")


settings = Settings()
