"""Add requirement metadata/cancel fields and roster parent_roster_id without replacing existing data."""
from alembic import op
import sqlalchemy as sa

revision = "004_requirements_and_roster_lifecycle"
down_revision = "003_incidents"


def upgrade():
    conn = op.get_bind()
    req_cols = {c["name"] for c in sa.inspect(conn).get_columns("duty_requirement")}
    for name, col in (
        ("location", sa.Column("location", sa.Text(), nullable=True)),
        ("rank_mix", sa.Column("rank_mix", sa.JSON(), nullable=True)),
        ("skill_overrides", sa.Column("skill_overrides", sa.JSON(), nullable=True)),
        ("holidays", sa.Column("holidays", sa.JSON(), nullable=True)),
        ("cancelled", sa.Column("cancelled", sa.Boolean(), nullable=False, server_default=sa.false())),
    ):
        if name not in req_cols:
            op.add_column("duty_requirement", col)

    roster_cols = {c["name"] for c in sa.inspect(conn).get_columns("roster")}
    if "parent_roster_id" not in roster_cols:
        op.add_column("roster", sa.Column("parent_roster_id", sa.Integer(), nullable=True))


def downgrade():
    for name in ("cancelled", "holidays", "skill_overrides", "rank_mix", "location"):
        op.drop_column("duty_requirement", name)
    op.drop_column("roster", "parent_roster_id")
