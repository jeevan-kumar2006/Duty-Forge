"""Add actual duty hours/status on assignment, notification delivery/ack timestamps, event_outbox, and sms_outbox.

Revision ID: 006_duty_hours_outbox_sms
Revises: 005_ledger_receipts_and_ack
Create Date: 2026-12-30
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "006_duty_hours_outbox_sms"
down_revision = "005_ledger_receipts_and_ack"
branch_labels = None
depends_on = None


def _has_col(inspector: sa.Inspector, table: str, col: str) -> bool:
    return any(c["name"] == col for c in inspector.get_columns(table))


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if insp.has_table("assignment"):
        with op.batch_alter_table("assignment") as batch:
            if not _has_col(insp, "assignment", "duty_status"):
                batch.add_column(sa.Column("duty_status", sa.String(16), nullable=False, server_default="SCHEDULED"))
            if not _has_col(insp, "assignment", "actual_start"):
                batch.add_column(sa.Column("actual_start", sa.DateTime(timezone=True), nullable=True))
            if not _has_col(insp, "assignment", "actual_end"):
                batch.add_column(sa.Column("actual_end", sa.DateTime(timezone=True), nullable=True))
            if not _has_col(insp, "assignment", "actual_hours"):
                batch.add_column(sa.Column("actual_hours", sa.Numeric(5, 2), nullable=True))
            if not _has_col(insp, "assignment", "extended_minutes"):
                batch.add_column(sa.Column("extended_minutes", sa.Integer(), nullable=False, server_default="0"))
            if not _has_col(insp, "assignment", "extension_reason"):
                batch.add_column(sa.Column("extension_reason", sa.Text(), nullable=True))

    if insp.has_table("notification"):
        with op.batch_alter_table("notification") as batch:
            if not _has_col(insp, "notification", "delivered_at"):
                batch.add_column(sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True))
            if not _has_col(insp, "notification", "acknowledged_at"):
                batch.add_column(sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True))

    if not insp.has_table("event_outbox"):
        op.create_table(
            "event_outbox",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("event_uid", sa.String(64), nullable=False, unique=True),
            sa.Column("topic", sa.String(48), nullable=False),
            sa.Column("station_id", sa.Integer(), nullable=True),
            sa.Column("target_role", sa.String(24), nullable=True),
            sa.Column("target_personnel_id", sa.String(36), nullable=True),
            sa.Column("payload", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_event_outbox_topic", "event_outbox", ["topic"])
        op.create_index("ix_event_outbox_station_id", "event_outbox", ["station_id"])
        op.create_index("ix_event_outbox_target_personnel", "event_outbox", ["target_personnel_id"])

    if not insp.has_table("sms_outbox"):
        op.create_table(
            "sms_outbox",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("idempotency_key", sa.String(128), nullable=False, unique=True),
            sa.Column("personnel_id", sa.String(36), nullable=True),
            sa.Column("station_id", sa.Integer(), nullable=True),
            sa.Column("phone_e164", sa.String(32), nullable=False),
            sa.Column("lang", sa.String(4), nullable=False, server_default="en"),
            sa.Column("template_code", sa.String(48), nullable=False),
            sa.Column("message_text", sa.Text(), nullable=False),
            sa.Column("ref_entity", sa.String(32), nullable=True),
            sa.Column("ref_id", sa.String(64), nullable=True),
            sa.Column("status", sa.String(24), nullable=False, server_default="QUEUED"),
            sa.Column("provider", sa.String(32), nullable=False, server_default="simulated"),
            sa.Column("provider_message_id", sa.String(128), nullable=True),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("last_error", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_sms_outbox_status", "sms_outbox", ["status"])
        op.create_index("ix_sms_outbox_ref_id", "sms_outbox", ["ref_id"])


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if insp.has_table("sms_outbox"):
        op.drop_table("sms_outbox")
    if insp.has_table("event_outbox"):
        op.drop_table("event_outbox")
    if insp.has_table("notification"):
        with op.batch_alter_table("notification") as batch:
            for col in ("acknowledged_at", "delivered_at"):
                if _has_col(insp, "notification", col):
                    batch.drop_column(col)
    if insp.has_table("assignment"):
        with op.batch_alter_table("assignment") as batch:
            for col in ("extension_reason", "extended_minutes", "actual_hours", "actual_end", "actual_start", "duty_status"):
                if _has_col(insp, "assignment", col):
                    batch.drop_column(col)
