"""Auth, scope, and immutable append-only audit log ORM models."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    LargeBinary,
    SmallInteger,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


def _uuid_str() -> str:
    return str(uuid.uuid4())


class AppUser(Base):
    __tablename__ = "app_user"
    __table_args__ = (
        CheckConstraint(
            "role IN ('SP','DYSP','DCRB','SHO','ACTING_PSI','SW','ASW','PERSONNEL','SYSADMIN')",
            name="ck_app_user_role",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    pwd_argon2: Mapped[str] = mapped_column(Text, nullable=False)
    personnel_id: Mapped[Optional[str]] = mapped_column(ForeignKey("personnel.id"), nullable=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    display_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    mfa_secret_enc: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    disabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class UserScope(Base):
    __tablename__ = "user_scope"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False, index=True)
    station_id: Mapped[Optional[int]] = mapped_column(ForeignKey("station.id"), nullable=True)
    subdivision_id: Mapped[Optional[int]] = mapped_column(SmallInteger, nullable=True)
    district_id: Mapped[Optional[int]] = mapped_column(SmallInteger, nullable=True)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    actor: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    actor_role: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    acting_for: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    station_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    before: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    after: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ip: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    prev_hash: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    row_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    payload_canonical: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
