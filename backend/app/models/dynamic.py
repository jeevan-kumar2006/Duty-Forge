"""Dynamic, roster, derived, and D-feature ORM models matching §3."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import (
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
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class StatusPeriod(Base):
    __tablename__ = "status_period"
    __table_args__ = (
        CheckConstraint("status NOT IN ('AVAILABLE','ACTIVE_DUTY')", name="ck_status_period_kind"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    personnel_id: Mapped[str] = mapped_column(ForeignKey("personnel.id", ondelete="CASCADE"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    during_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    during_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    location: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    out_station: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ref_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    cancelled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class Attendance(Base):
    __tablename__ = "attendance"

    personnel_id: Mapped[str] = mapped_column(ForeignKey("personnel.id", ondelete="CASCADE"), primary_key=True)
    on_date: Mapped[date] = mapped_column(Date, primary_key=True)
    rollcall_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    present: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    reported_from: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    marked_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)


class LeaveBalance(Base):
    __tablename__ = "leave_balance"

    personnel_id: Mapped[str] = mapped_column(ForeignKey("personnel.id", ondelete="CASCADE"), primary_key=True)
    year: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    credit: Mapped[Decimal] = mapped_column(Numeric(5, 1), nullable=False, default=Decimal("0.0"))
    used: Mapped[Decimal] = mapped_column(Numeric(5, 1), nullable=False, default=Decimal("0.0"))


class LeaveRequest(Base):
    __tablename__ = "leave_request"
    __table_args__ = (
        CheckConstraint("kind IN ('CL','EL','C_OFF','COM_LEAVE','W_OFF')", name="ck_leave_kind"),
        CheckConstraint("state IN ('PENDING','APPROVED','REJECTED','CANCELLED')", name="ck_leave_state"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    personnel_id: Mapped[str] = mapped_column(ForeignKey("personnel.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING")
    preflight: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    decided_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)


class CoffCredit(Base):
    __tablename__ = "coff_credit"
    __table_args__ = (CheckConstraint("state IN ('ESCROW','REDEEMED','EXPIRED')", name="ck_coff_state"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    personnel_id: Mapped[str] = mapped_column(ForeignKey("personnel.id", ondelete="CASCADE"), nullable=False, index=True)
    earned_on: Mapped[date] = mapped_column(Date, nullable=False)
    expires_on: Mapped[date] = mapped_column(Date, nullable=False)
    source_status_period: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="ESCROW")


class DutyRequirement(Base):
    __tablename__ = "duty_requirement"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    station_id: Mapped[int] = mapped_column(ForeignKey("station.id"), nullable=False, index=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("duty_template.id"), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    dow: Mapped[List[int]] = mapped_column(JSON, nullable=False, default=lambda: [0, 1, 2, 3, 4, 5, 6])
    headcount: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)
    priority: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=50)
    location: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    rank_mix: Mapped[Optional[List[str]]] = mapped_column(JSON, nullable=True)
    skill_overrides: Mapped[Optional[List[str]]] = mapped_column(JSON, nullable=True)
    holidays: Mapped[Optional[List[str]]] = mapped_column(JSON, nullable=True)
    cancelled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class Roster(Base):
    __tablename__ = "roster"
    __table_args__ = (
        CheckConstraint("period IN ('DAILY','WEEKLY','MONTHLY')", name="ck_roster_period"),
        CheckConstraint(
            "state IN ('DRAFT','PROPOSED','APPROVED','PUBLISHED','SUPERSEDED')",
            name="ck_roster_state",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    station_id: Mapped[int] = mapped_column(ForeignKey("station.id"), nullable=False, index=True)
    period: Mapped[str] = mapped_column(String(16), nullable=False, default="WEEKLY")
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="DRAFT")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    parent_roster_id: Mapped[Optional[int]] = mapped_column(ForeignKey("roster.id"), nullable=True)
    engine_version: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    rule_config_version: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    snapshot_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    proposal_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    metrics_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    conservation_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class RosterVersion(Base):
    __tablename__ = "roster_version"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    roster_id: Mapped[int] = mapped_column(ForeignKey("roster.id", ondelete="CASCADE"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot_json: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False)
    actor: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    acting_for: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)


class RosterSlot(Base):
    __tablename__ = "roster_slot"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    roster_id: Mapped[int] = mapped_column(ForeignKey("roster.id", ondelete="CASCADE"), nullable=False, index=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("duty_template.id"), nullable=False)
    slot_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    slot_ix: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    during_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    during_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    required: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)


class Assignment(Base):
    __tablename__ = "assignment"
    __table_args__ = (
        CheckConstraint("member_role IN ('LEAD','PARTNER','SOLO')", name="ck_assign_role"),
        CheckConstraint(
            "source IN ('ENGINE','OVERRIDE','DOMINO','HARVEST','UNDERSTUDY')",
            name="ck_assign_src",
        ),
        CheckConstraint(
            "NOT dual_charge OR dual_charge_reason IS NOT NULL",
            name="ck_assign_dual_reason",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slot_id: Mapped[int] = mapped_column(ForeignKey("roster_slot.id", ondelete="CASCADE"), nullable=False, index=True)
    personnel_id: Mapped[str] = mapped_column(ForeignKey("personnel.id"), nullable=False, index=True)
    member_role: Mapped[str] = mapped_column(String(12), nullable=False, default="SOLO")
    during_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    during_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    dual_charge: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    dual_charge_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="ENGINE")
    voided: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    acknowledged_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    duty_status: Mapped[str] = mapped_column(String(16), nullable=False, default="SCHEDULED")
    actual_start: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    actual_end: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    actual_hours: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 2), nullable=True)
    extended_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    extension_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    explain: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class UnfilledSlot(Base):
    __tablename__ = "unfilled_slot"

    slot_id: Mapped[int] = mapped_column(ForeignKey("roster_slot.id", ondelete="CASCADE"), primary_key=True)
    root_cause: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False)


class Approval(Base):
    __tablename__ = "approval"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    roster_id: Mapped[int] = mapped_column(ForeignKey("roster.id", ondelete="CASCADE"), nullable=False, index=True)
    from_state: Mapped[str] = mapped_column(String(16), nullable=False)
    to_state: Mapped[str] = mapped_column(String(16), nullable=False)
    actor: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    acting_for: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class Override(Base):
    __tablename__ = "override"
    __table_args__ = (
        CheckConstraint(
            "action IN ('ADD','REMOVE','SWAP','REPLACE','FORCE_SOFT')",
            name="ck_override_action",
        ),
        CheckConstraint("length(reason_text) >= 10", name="ck_override_reason_len"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    roster_id: Mapped[Optional[int]] = mapped_column(ForeignKey("roster.id", ondelete="SET NULL"), nullable=True, index=True)
    station_id: Mapped[Optional[int]] = mapped_column(ForeignKey("station.id"), nullable=True, index=True)
    roster_version: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    slot_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    removed_personnel: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    added_personnel: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    actor: Mapped[str] = mapped_column(String(36), nullable=False)
    acting_for: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    reason_code: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_text: Mapped[str] = mapped_column(Text, nullable=False)
    burden_su_added: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("0.00"))
    burden_su_removed: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("0.00"))
    gates_violated: Mapped[List[str]] = mapped_column(JSON, nullable=False, default=list)
    reason_vec: Mapped[Optional[List[float]]] = mapped_column(JSON, nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)


class DayStatus(Base):
    __tablename__ = "day_status"
    __table_args__ = (
        CheckConstraint(
            "bucket IN ('ACTIVE','REST','LEAVE_WOFF','ABSENT','AWAY','RESERVE')",
            name="ck_day_status_bucket",
        ),
    )

    station_id: Mapped[int] = mapped_column(ForeignKey("station.id"), nullable=False, index=True)
    personnel_id: Mapped[str] = mapped_column(ForeignKey("personnel.id", ondelete="CASCADE"), primary_key=True)
    block_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    bucket: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    duty_label: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    location: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    assignment_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)


class DriftFlag(Base):
    __tablename__ = "drift_flag"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('MISSING','DOUBLE','UNRECORDED_TRANSITION','NOT_IN_ROLLCALL')",
            name="ck_drift_kind",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    station_id: Mapped[int] = mapped_column(ForeignKey("station.id"), nullable=False, index=True)
    block_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    code: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    personnel_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    detail: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    resolved_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class StrainLedger(Base):
    __tablename__ = "strain_ledger"

    personnel_id: Mapped[str] = mapped_column(ForeignKey("personnel.id", ondelete="CASCADE"), primary_key=True)
    on_date: Mapped[date] = mapped_column(Date, primary_key=True)
    su: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("0.00"))
    nights: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    decayed: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False, default=Decimal("0.00"))


class WorkloadReceipt(Base):
    """Idempotency ledger receipt preventing duplicate workload accounting on retries."""

    __tablename__ = "workload_receipt"
    __table_args__ = (
        CheckConstraint(
            "source_kind IN ('COMPLETED_DUTY','EMERGENCY_WORK','CANCELLED_DUTY')",
            name="ck_workload_receipt_kind",
        ),
    )

    personnel_id: Mapped[str] = mapped_column(ForeignKey("personnel.id", ondelete="CASCADE"), primary_key=True)
    source_kind: Mapped[str] = mapped_column(String(24), primary_key=True)
    source_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    on_date: Mapped[date] = mapped_column(Date, nullable=False)
    su: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("0.00"))
    is_night: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)


class DominoPlan(Base):
    __tablename__ = "domino_plan"
    __table_args__ = (CheckConstraint("state IN ('PROPOSED','COMMITTED','REJECTED')", name="ck_domino_state"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    roster_id: Mapped[int] = mapped_column(ForeignKey("roster.id", ondelete="CASCADE"), nullable=False, index=True)
    trigger_assignment: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    absent_personnel_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    hops: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    chain: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    cost: Mapped[Decimal] = mapped_column(Numeric(8, 3), nullable=False, default=Decimal("0.000"))
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="PROPOSED")
    committed_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)


class BandobastEvent(Base):
    __tablename__ = "bandobast_event"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    during_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    during_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    location: Mapped[str] = mapped_column(Text, nullable=False)
    transit_hours: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=2)
    quota: Mapped[Dict[str, int]] = mapped_column(JSON, nullable=False, default=dict)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)


class HarvestDraw(Base):
    __tablename__ = "harvest_draw"

    event_id: Mapped[int] = mapped_column(ForeignKey("bandobast_event.id", ondelete="CASCADE"), primary_key=True)
    personnel_id: Mapped[str] = mapped_column(ForeignKey("personnel.id"), primary_key=True)
    station_id: Mapped[int] = mapped_column(ForeignKey("station.id"), nullable=False)
    explain: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class Notification(Base):
    __tablename__ = "notification"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    to_user_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    to_personnel: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    to_role: Mapped[Optional[str]] = mapped_column(String(24), nullable=True, index=True)
    station_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    delivered_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    acknowledged_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class EventOutbox(Base):
    __tablename__ = "event_outbox"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    topic: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    station_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    target_role: Mapped[Optional[str]] = mapped_column(String(24), nullable=True, index=True)
    target_personnel_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    payload: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=datetime.utcnow, index=True)


class SmsOutbox(Base):
    __tablename__ = "sms_outbox"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    personnel_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    station_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    phone_e164: Mapped[str] = mapped_column(String(32), nullable=False)
    lang: Mapped[str] = mapped_column(String(4), nullable=False, default="en")
    template_code: Mapped[str] = mapped_column(String(48), nullable=False)
    message_text: Mapped[str] = mapped_column(Text, nullable=False)
    ref_entity: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    ref_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="QUEUED", index=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="simulated")
    provider_message_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class RosterGenerationRun(Base):
    __tablename__ = "roster_generation_run"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    roster_id: Mapped[int] = mapped_column(
        ForeignKey("roster.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    fairness_preset: Mapped[str] = mapped_column(String(32), nullable=False, default="BALANCED")
    options_json: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    pool_snapshot_json: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)


class RosterSlotEvaluation(Base):
    __tablename__ = "roster_slot_evaluation"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    roster_id: Mapped[int] = mapped_column(ForeignKey("roster.id", ondelete="CASCADE"), nullable=False, index=True)
    slot_id: Mapped[int] = mapped_column(ForeignKey("roster_slot.id", ondelete="CASCADE"), nullable=False, index=True)
    slot_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    personnel_id: Mapped[str] = mapped_column(ForeignKey("personnel.id", ondelete="CASCADE"), nullable=False, index=True)
    member_role: Mapped[str] = mapped_column(String(12), nullable=False, default="SOLO")
    verdict: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    rank_position: Mapped[Optional[int]] = mapped_column(SmallInteger, nullable=True)
    total_score: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 4), nullable=True)
    primary_reason_en: Mapped[str] = mapped_column(Text, nullable=False)
    primary_reason_kn: Mapped[str] = mapped_column(Text, nullable=False)
    failed_hard_gates: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    soft_warnings: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    score_factors: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class OfficerGenerationSummary(Base):
    __tablename__ = "officer_generation_summary"

    roster_id: Mapped[int] = mapped_column(ForeignKey("roster.id", ondelete="CASCADE"), primary_key=True)
    personnel_id: Mapped[str] = mapped_column(ForeignKey("personnel.id", ondelete="CASCADE"), primary_key=True)
    availability_status: Mapped[str] = mapped_column(String(24), nullable=False, default="AVAILABLE")
    assigned_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    recommended_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    excluded_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    scheduled_su: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False, default=Decimal("0.00"))
    scheduled_nights: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    summary_en: Mapped[str] = mapped_column(Text, nullable=False, default="")
    summary_kn: Mapped[str] = mapped_column(Text, nullable=False, default="")


class Broadcast(Base):
    __tablename__ = "broadcast"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    station_id: Mapped[Optional[int]] = mapped_column(ForeignKey("station.id"), nullable=True, index=True)
    author: Mapped[str] = mapped_column(String(36), nullable=False)
    body_en: Mapped[str] = mapped_column(Text, nullable=False)
    body_kn: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)


class ReportJob(Base):
    __tablename__ = "report_job"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(8), nullable=False)
    params: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    fmt: Mapped[str] = mapped_column(String(8), nullable=False)
    file_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    sha256: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    sha256_hex: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    by_user: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="COMPLETED")
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)


class RotationQueueState(Base):
    """Persistent deterministic rotation queue per station, duty template, and officer."""

    __tablename__ = "rotation_queue_state"
    __table_args__ = (
        UniqueConstraint("station_id", "duty_code", "personnel_id", name="uq_rotation_queue_officer"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    station_id: Mapped[int] = mapped_column(ForeignKey("station.id", ondelete="CASCADE"), nullable=False, index=True)
    duty_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    personnel_id: Mapped[str] = mapped_column(ForeignKey("personnel.id", ondelete="CASCADE"), nullable=False, index=True)
    rank: Mapped[str] = mapped_column(String(8), nullable=False)
    queue_pos: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed_turns: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped_turns: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    deferred_offs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_served_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)


class OutOfDistrictDeployment(Base):
    """Scheduled or emergency out-of-district deployment with travel, recovery, and home-station protection."""

    __tablename__ = "out_of_district_deployment"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    station_id: Mapped[int] = mapped_column(ForeignKey("station.id", ondelete="CASCADE"), nullable=False, index=True)
    personnel_id: Mapped[str] = mapped_column(ForeignKey("personnel.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="SCHEDULED")  # SCHEDULED | EMERGENCY
    destination: Mapped[str] = mapped_column(String(200), nullable=False)
    authority: Mapped[str] = mapped_column(String(160), nullable=False)
    purpose: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    depart_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    return_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    travel_hours: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=2)
    recovery_hours: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=12)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE")  # PLANNED | ACTIVE | COMPLETED | CANCELLED
    status_period_id: Mapped[Optional[int]] = mapped_column(ForeignKey("status_period.id", ondelete="SET NULL"), nullable=True)
    returned_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
