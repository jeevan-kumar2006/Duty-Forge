"""Static and semi-static ORM models matching docs/implementation_plan.md §3."""
from __future__ import annotations

import uuid
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    LargeBinary,
    Numeric,
    SmallInteger,
    String,
    Text,
    Time,
    UniqueConstraint,
)
from sqlalchemy import event
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base


def _uuid_str() -> str:
    return str(uuid.uuid4())


class District(Base):
    __tablename__ = "district"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name_en: Mapped[str] = mapped_column(Text, nullable=False)
    name_kn: Mapped[str] = mapped_column(Text, nullable=False)

    subdivisions: Mapped[List["Subdivision"]] = relationship(back_populates="district")


class Subdivision(Base):
    __tablename__ = "subdivision"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("district.id"), nullable=False)
    name_en: Mapped[str] = mapped_column(Text, nullable=False)
    name_kn: Mapped[str] = mapped_column(Text, nullable=False)

    district: Mapped["District"] = relationship(back_populates="subdivisions")
    stations: Mapped[List["Station"]] = relationship(back_populates="subdivision")


class Station(Base):
    __tablename__ = "station"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    subdivision_id: Mapped[int] = mapped_column(ForeignKey("subdivision.id"), nullable=False)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name_en: Mapped[str] = mapped_column(Text, nullable=False)
    name_kn: Mapped[str] = mapped_column(Text, nullable=False)
    latitude: Mapped[Optional[float]]
    longitude: Mapped[Optional[float]]
    location_source: Mapped[Optional[str]] = mapped_column(String(16))
    rule_config_json: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    rule_config_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    subdivision: Mapped["Subdivision"] = relationship(back_populates="stations")
    sanctions: Mapped[List["StationSanction"]] = relationship(back_populates="station")


@event.listens_for(Station, "before_insert")
@event.listens_for(Station, "before_update")
def validate_station_point(mapper, connection, station):
    lat, lon, source = station.latitude, station.longitude, station.location_source
    if lat is None and lon is None and source is None:
        return
    if (lat is None or lon is None or source not in ("synthetic", "verified")
            or not -90 <= lat <= 90 or not -180 <= lon <= 180
            or (70 <= lat <= 85 and 8 <= lon <= 20)):
        raise ValueError("Invalid or reversed Shivamogga station coordinates")


class StationSanction(Base):
    __tablename__ = "station_sanction"
    __table_args__ = (
        CheckConstraint("sanctioned >= 0", name="ck_sanction_nonneg"),
        CheckConstraint("rank <> 'HG'", name="ck_sanction_no_hg"),
    )

    station_id: Mapped[int] = mapped_column(ForeignKey("station.id"), primary_key=True)
    rank: Mapped[str] = mapped_column(String(8), primary_key=True)
    sanctioned: Mapped[int] = mapped_column(SmallInteger, nullable=False)

    station: Mapped["Station"] = relationship(back_populates="sanctions")


class CaseHeadCount(Base):
    __tablename__ = "case_head_count"
    __table_args__ = (
        CheckConstraint("head IN ('FIR','UDR','KP_ACT','DP','FA')", name="ck_case_head"),
    )

    station_id: Mapped[int] = mapped_column(ForeignKey("station.id"), primary_key=True)
    on_date: Mapped[date] = mapped_column(Date, primary_key=True)
    head: Mapped[str] = mapped_column(String(16), primary_key=True)
    n: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class DutyTemplate(Base):
    __tablename__ = "duty_template"
    __table_args__ = (UniqueConstraint("station_id", "code", name="uq_duty_tpl_station_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    station_id: Mapped[Optional[int]] = mapped_column(ForeignKey("station.id"), nullable=True)
    code: Mapped[str] = mapped_column(String(48), nullable=False)
    name_en: Mapped[str] = mapped_column(Text, nullable=False)
    name_kn: Mapped[str] = mapped_column(Text, nullable=True)
    category: Mapped[str] = mapped_column(String(24), nullable=False)
    criticality: Mapped[str] = mapped_column(String(24), nullable=False)
    start_t: Mapped[time] = mapped_column(Time, nullable=False)
    end_t: Mapped[time] = mapped_column(Time, nullable=False)
    is_night: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    strain_su: Mapped[Decimal] = mapped_column(Numeric(4, 2), nullable=False, default=Decimal("1.00"))
    allowed_ranks: Mapped[List[str]] = mapped_column(JSON, nullable=False, default=list)
    skill_req: Mapped[List[str]] = mapped_column(JSON, nullable=False, default=list)
    gender_req: Mapped[Optional[str]] = mapped_column(String(2), nullable=True)
    min_service_yrs: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    composition: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    court_scaling: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    handover_chain: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    priority: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=50)


class Personnel(Base):
    __tablename__ = "personnel"
    __table_args__ = (UniqueConstraint("station_id", "rank", "belt_no", name="uq_personnel_belt"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    station_id: Mapped[int] = mapped_column(ForeignKey("station.id"), nullable=False, index=True)
    belt_no: Mapped[str] = mapped_column(String(32), nullable=False)
    official_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name_en: Mapped[str] = mapped_column(Text, nullable=False)
    name_kn: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    rank: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    gender: Mapped[str] = mapped_column(String(2), nullable=False)
    cadre: Mapped[str] = mapped_column(String(12), nullable=False, default="CIVIL")
    is_auxiliary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    doj: Mapped[date] = mapped_column(Date, nullable=False)
    phone_enc: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    address_enc: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    display_label: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    skills: Mapped[List["PersonnelSkill"]] = relationship(
        back_populates="personnel", cascade="all, delete-orphan"
    )

    @property
    def label(self) -> str:
        """Compute p.6 cadre label: e.g. WPC, WHC, WASI, CPC, CHC, HG, WHG."""
        if self.display_label:
            return self.display_label
        if self.rank == "HG":
            return "WHG" if self.gender == "F" else "HG"
        if self.gender == "F" and self.rank in {"ASI", "HC", "PC"}:
            return f"W{self.rank}"
        if self.cadre == "CIVIL" and self.rank in {"HC", "PC"}:
            return f"C{self.rank}"
        return self.rank


class PersonnelSkill(Base):
    __tablename__ = "personnel_skill"
    __table_args__ = (
        CheckConstraint(
            "skill IN ('CCTNS','DRIVER','CRIME','SW','SB','COMPUTER','LO')",
            name="ck_personnel_skill",
        ),
    )

    personnel_id: Mapped[str] = mapped_column(ForeignKey("personnel.id", ondelete="CASCADE"), primary_key=True)
    skill: Mapped[str] = mapped_column(String(16), primary_key=True)

    personnel: Mapped["Personnel"] = relationship(back_populates="skills")


class ServiceEvent(Base):
    __tablename__ = "service_event"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('TRANSFER','PROMOTION','DEPUTATION','TRAINING','OOD','REVERSION')",
            name="ck_service_event_kind",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    personnel_id: Mapped[str] = mapped_column(ForeignKey("personnel.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    from_station: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    to_station: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    from_rank: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    to_rank: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    effective_start: Mapped[date] = mapped_column(Date, nullable=False)
    effective_end: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    order_ref: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)


class ContinuityPin(Base):
    __tablename__ = "continuity_pin"
    __table_args__ = (CheckConstraint("role IN ('ANCHOR','UNDERSTUDY')", name="ck_pin_role"),)

    station_id: Mapped[int] = mapped_column(ForeignKey("station.id"), primary_key=True)
    post_code: Mapped[str] = mapped_column(String(48), primary_key=True)
    personnel_id: Mapped[str] = mapped_column(ForeignKey("personnel.id", ondelete="CASCADE"), primary_key=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="ANCHOR")
    ord: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)


class StationCharge(Base):
    __tablename__ = "station_charge"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    station_id: Mapped[int] = mapped_column(ForeignKey("station.id"), nullable=False, index=True)
    personnel_id: Mapped[str] = mapped_column(ForeignKey("personnel.id"), nullable=False)
    acting: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    during_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    during_end: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
