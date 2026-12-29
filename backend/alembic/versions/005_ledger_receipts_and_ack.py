"""Add assignment.acknowledged_at and workload_receipt table for idempotent workload accounting."""
from alembic import op
import sqlalchemy as sa
from backend.app.models.dynamic import WorkloadReceipt

revision = "005_ledger_receipts_and_ack"
down_revision = "004_requirements_and_roster_lifecycle"


def upgrade():
    conn = op.get_bind()
    asn_cols = {c["name"] for c in sa.inspect(conn).get_columns("assignment")}
    if "acknowledged_at" not in asn_cols:
        op.add_column("assignment", sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True))
    WorkloadReceipt.__table__.create(conn, checkfirst=True)


def downgrade():
    op.drop_table("workload_receipt")
    op.drop_column("assignment", "acknowledged_at")
