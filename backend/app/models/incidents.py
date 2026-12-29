"""One reservation per incident. History doubles as request receipt and event outbox."""
from datetime import datetime
from sqlalchemy import DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from .base import Base

ACTIVE = ("Open", "Assigned", "Acknowledged", "Responding")
OPERATORS = ("SP", "DYSP", "SHO")
Timestamp = DateTime(timezone=True)


class Incident(Base):
    __tablename__ = "incident"
    __table_args__ = (Index("ix_incident_queue", "station_id", "status", "priority", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    station_id: Mapped[int] = mapped_column(ForeignKey("station.id"))
    category: Mapped[str]
    priority: Mapped[str]
    description: Mapped[str]
    location: Mapped[str]
    latitude: Mapped[float | None]
    longitude: Mapped[float | None]
    reporter: Mapped[str]
    status: Mapped[str]
    version: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(Timestamp)
    updated_at: Mapped[datetime] = mapped_column(Timestamp)
    responder_id: Mapped[str | None] = mapped_column(ForeignKey("personnel.id"), index=True)
    owner: Mapped[str | None]
    assignment_id: Mapped[str | None] = mapped_column(String(36), unique=True)
    skill: Mapped[str | None]
    starts: Mapped[datetime | None] = mapped_column(Timestamp)
    ends: Mapped[datetime | None] = mapped_column(Timestamp)
    remind_at: Mapped[datetime | None] = mapped_column(Timestamp)
    acknowledged_at: Mapped[datetime | None] = mapped_column(Timestamp)
    responding_at: Mapped[datetime | None] = mapped_column(Timestamp)
    closed_by: Mapped[str | None]
    closed_at: Mapped[datetime | None] = mapped_column(Timestamp)
    closure_note: Mapped[str | None]


class IncidentEvent(Base):
    __tablename__ = "incident_event"
    __table_args__ = (UniqueConstraint("actor", "request_id"), UniqueConstraint("incident_id", "version"))

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incident.id"))
    actor: Mapped[str]
    request_id: Mapped[str]
    fingerprint: Mapped[str]
    version: Mapped[int]
    previous: Mapped[str | None]
    status: Mapped[str]
    at: Mapped[datetime] = mapped_column(Timestamp)
    delivered: Mapped[bool] = mapped_column(default=False)
