"""Address a notice to an individual login, including supervisors without a personnel ID."""
from alembic import op
import sqlalchemy as sa

revision = "007_notice_user"
down_revision = "006_duty_hours_outbox_sms"
branch_labels = None
depends_on = None


def upgrade():
    if "to_user_id" not in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("notification")}:
        op.add_column("notification", sa.Column("to_user_id", sa.String(36), nullable=True))


def downgrade():
    # Older versions cannot enforce per-login privacy. Do not silently widen notice access.
    if op.get_bind().scalar(sa.text("SELECT COUNT(*) FROM notification WHERE to_user_id IS NOT NULL")):
        raise RuntimeError("Archive individual notices before downgrading")
    with op.batch_alter_table("notification") as batch:
        batch.drop_column("to_user_id")
