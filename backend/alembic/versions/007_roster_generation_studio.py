"""Add roster_generation_run, roster_slot_evaluation, and officer_generation_summary tables.

Revision ID: 007_roster_generation_studio
Revises: 006_duty_hours_outbox_sms
Create Date: 2026-12-30
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "007_roster_generation_studio"
down_revision = "006_duty_hours_outbox_sms"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if not insp.has_table("roster_generation_run"):
        op.create_table(
            "roster_generation_run",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("roster_id", sa.Integer(), sa.ForeignKey("roster.id", ondelete="CASCADE"), nullable=False, unique=True),
            sa.Column("fairness_preset", sa.String(32), nullable=False, server_default="BALANCED"),
            sa.Column("options_json", sa.JSON(), nullable=False),
            sa.Column("pool_snapshot_json", sa.JSON(), nullable=False),
            sa.Column("created_by", sa.String(36), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_roster_generation_run_roster_id", "roster_generation_run", ["roster_id"])

    if not insp.has_table("roster_slot_evaluation"):
        op.create_table(
            "roster_slot_evaluation",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("roster_id", sa.Integer(), sa.ForeignKey("roster.id", ondelete="CASCADE"), nullable=False),
            sa.Column("slot_id", sa.Integer(), sa.ForeignKey("roster_slot.id", ondelete="CASCADE"), nullable=False),
            sa.Column("slot_key", sa.String(64), nullable=False),
            sa.Column("personnel_id", sa.String(36), sa.ForeignKey("personnel.id", ondelete="CASCADE"), nullable=False),
            sa.Column("member_role", sa.String(12), nullable=False, server_default="SOLO"),
            sa.Column("verdict", sa.String(20), nullable=False),
            sa.Column("rank_position", sa.SmallInteger(), nullable=True),
            sa.Column("total_score", sa.Numeric(6, 4), nullable=True),
            sa.Column("primary_reason_en", sa.Text(), nullable=False),
            sa.Column("primary_reason_kn", sa.Text(), nullable=False),
            sa.Column("failed_hard_gates", sa.JSON(), nullable=False),
            sa.Column("soft_warnings", sa.JSON(), nullable=False),
            sa.Column("score_factors", sa.JSON(), nullable=False),
        )
        op.create_index("ix_eval_roster_slot_verdict", "roster_slot_evaluation", ["roster_id", "slot_id", "verdict"])
        op.create_index("ix_eval_roster_person", "roster_slot_evaluation", ["roster_id", "personnel_id"])

    if not insp.has_table("officer_generation_summary"):
        op.create_table(
            "officer_generation_summary",
            sa.Column("roster_id", sa.Integer(), sa.ForeignKey("roster.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("personnel_id", sa.String(36), sa.ForeignKey("personnel.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("availability_status", sa.String(24), nullable=False, server_default="AVAILABLE"),
            sa.Column("assigned_count", sa.SmallInteger(), nullable=False, server_default="0"),
            sa.Column("recommended_count", sa.SmallInteger(), nullable=False, server_default="0"),
            sa.Column("excluded_count", sa.SmallInteger(), nullable=False, server_default="0"),
            sa.Column("scheduled_su", sa.Numeric(6, 2), nullable=False, server_default="0.00"),
            sa.Column("scheduled_nights", sa.SmallInteger(), nullable=False, server_default="0"),
            sa.Column("summary_en", sa.Text(), nullable=False, server_default=""),
            sa.Column("summary_kn", sa.Text(), nullable=False, server_default=""),
        )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    for tbl in ("officer_generation_summary", "roster_slot_evaluation", "roster_generation_run"):
        if insp.has_table(tbl):
            op.drop_table(tbl)
