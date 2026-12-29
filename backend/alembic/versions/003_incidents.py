"""Add station locations and incident records without replacing existing data."""
from alembic import op
import sqlalchemy as sa
from backend.app.models.incidents import Incident, IncidentEvent

revision = "003_incidents"
down_revision = "002_dynamic_roster_triggers_views"


def upgrade():
    conn = op.get_bind()
    names = {c["name"] for c in sa.inspect(conn).get_columns("station")}
    for name, kind in (("latitude", sa.Float()), ("longitude", sa.Float()), ("location_source", sa.String(16))):
        if name not in names:
            op.add_column("station", sa.Column(name, kind))
    Incident.__table__.create(conn, checkfirst=True)
    IncidentEvent.__table__.create(conn, checkfirst=True)


def downgrade():
    op.drop_table("incident_event")
    op.drop_table("incident")
    for name in ("latitude", "longitude", "location_source"):
        op.drop_column("station", name)
