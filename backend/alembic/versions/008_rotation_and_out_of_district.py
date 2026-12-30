"""Rev 008: persistent rotation_queue_state and out_of_district_deployment tables.

Revision ID: 008_rotation_and_out_of_district
Revises: 007_roster_generation_studio
Create Date: 2026-12-30
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "008_rotation_and_out_of_district"
down_revision: Union[str, Sequence[str], None] = ("007_roster_generation_studio", "007_notice_user")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "rotation_queue_state",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("station_id", sa.Integer(), sa.ForeignKey("station.id", ondelete="CASCADE"), nullable=False),
        sa.Column("duty_code", sa.String(32), nullable=False),
        sa.Column("personnel_id", sa.String(36), sa.ForeignKey("personnel.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rank", sa.String(8), nullable=False),
        sa.Column("queue_pos", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completed_turns", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("skipped_turns", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("deferred_offs", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_served_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("station_id", "duty_code", "personnel_id", name="uq_rotation_queue_officer"),
    )
    op.create_index("ix_rotation_queue_station_duty", "rotation_queue_state", ["station_id", "duty_code"])

    op.create_table(
        "out_of_district_deployment",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("station_id", sa.Integer(), sa.ForeignKey("station.id", ondelete="CASCADE"), nullable=False),
        sa.Column("personnel_id", sa.String(36), sa.ForeignKey("personnel.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False, server_default="SCHEDULED"),
        sa.Column("destination", sa.String(200), nullable=False),
        sa.Column("authority", sa.String(160), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=True),
        sa.Column("depart_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("return_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("travel_hours", sa.SmallInteger(), nullable=False, server_default="2"),
        sa.Column("recovery_hours", sa.SmallInteger(), nullable=False, server_default="12"),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
        sa.Column("status_period_id", sa.Integer(), sa.ForeignKey("status_period.id", ondelete="SET NULL"), nullable=True),
        sa.Column("returned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ood_dep_station", "out_of_district_deployment", ["station_id"])
    op.create_index("ix_ood_dep_personnel", "out_of_district_deployment", ["personnel_id"])


def downgrade() -> None:
    op.drop_table("out_of_district_deployment")
    op.drop_table("rotation_queue_state")
