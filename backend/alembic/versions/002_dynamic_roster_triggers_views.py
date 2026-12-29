"""Rev 002: dynamic, roster, derived tables, PostgreSQL EXCLUDE gist, triggers, and views.

Includes:
- status_period / assignment EXCLUDE gist overlap guards (PG16)
- day_status deferred conservation trigger: sum(buckets) == actual non-aux (PG16)
- mint_coff trigger on W/OFF cancellation (PG16)
- roster.state -> PUBLISHED drift & conservation guard trigger (PG16)
- override.reason_vec pgvector(384) column + HNSW cosine index (PG16)
- Views: v_strength, v_district_strength, v_rollcall_pool, v_repeat, v_shortage

Revision ID: 002_dynamic_roster_triggers_views
Revises: 001_static_semistatic_audit
Create Date: 2026-12-29
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "002_dynamic_roster_triggers_views"
down_revision: Union[str, None] = "001_static_semistatic_audit"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    op.create_table(
        "status_period",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("personnel_id", sa.String(36), sa.ForeignKey("personnel.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("during_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("during_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("location", sa.Text(), nullable=True),
        sa.Column("out_station", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("source", sa.String(32), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("ref_id", sa.Integer(), nullable=True),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("cancelled", sa.Boolean(), nullable=False, server_default="false"),
        sa.CheckConstraint("status NOT IN ('AVAILABLE','ACTIVE_DUTY')", name="ck_status_period_kind"),
    )
    op.create_table(
        "attendance",
        sa.Column("personnel_id", sa.String(36), sa.ForeignKey("personnel.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("on_date", sa.Date(), primary_key=True),
        sa.Column("rollcall_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("present", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("reported_from", sa.String(24), nullable=True),
        sa.Column("marked_by", sa.String(36), nullable=True),
    )
    op.create_table(
        "leave_balance",
        sa.Column("personnel_id", sa.String(36), sa.ForeignKey("personnel.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("year", sa.SmallInteger(), primary_key=True),
        sa.Column("kind", sa.String(16), primary_key=True),
        sa.Column("credit", sa.Numeric(5, 1), nullable=False, server_default="0.0"),
        sa.Column("used", sa.Numeric(5, 1), nullable=False, server_default="0.0"),
    )
    op.create_table(
        "leave_request",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("personnel_id", sa.String(36), sa.ForeignKey("personnel.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default="PENDING"),
        sa.Column("preflight", sa.JSON(), nullable=True),
        sa.Column("decided_by", sa.String(36), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("kind IN ('CL','EL','C_OFF','COM_LEAVE','W_OFF')", name="ck_leave_kind"),
        sa.CheckConstraint("state IN ('PENDING','APPROVED','REJECTED','CANCELLED')", name="ck_leave_state"),
    )
    op.create_table(
        "coff_credit",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("personnel_id", sa.String(36), sa.ForeignKey("personnel.id", ondelete="CASCADE"), nullable=False),
        sa.Column("earned_on", sa.Date(), nullable=False),
        sa.Column("expires_on", sa.Date(), nullable=False),
        sa.Column("source_status_period", sa.Integer(), nullable=True),
        sa.Column("state", sa.String(16), nullable=False, server_default="ESCROW"),
        sa.CheckConstraint("state IN ('ESCROW','REDEEMED','EXPIRED')", name="ck_coff_state"),
    )
    op.create_table(
        "duty_requirement",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("station_id", sa.Integer(), sa.ForeignKey("station.id"), nullable=False),
        sa.Column("template_id", sa.Integer(), sa.ForeignKey("duty_template.id"), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("dow", sa.JSON(), nullable=False),
        sa.Column("headcount", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.Column("priority", sa.SmallInteger(), nullable=False, server_default="50"),
    )
    op.create_table(
        "roster",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("station_id", sa.Integer(), sa.ForeignKey("station.id"), nullable=False),
        sa.Column("period", sa.String(16), nullable=False, server_default="WEEKLY"),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default="DRAFT"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("engine_version", sa.String(32), nullable=True),
        sa.Column("rule_config_version", sa.Integer(), nullable=True),
        sa.Column("snapshot_hash", sa.String(64), nullable=True),
        sa.Column("proposal_hash", sa.String(64), nullable=True),
        sa.Column("metrics_json", sa.JSON(), nullable=True),
        sa.Column("conservation_json", sa.JSON(), nullable=True),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("period IN ('DAILY','WEEKLY','MONTHLY')", name="ck_roster_period"),
        sa.CheckConstraint(
            "state IN ('DRAFT','PROPOSED','APPROVED','PUBLISHED','SUPERSEDED')",
            name="ck_roster_state",
        ),
    )
    op.create_table(
        "roster_version",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("roster_id", sa.Integer(), sa.ForeignKey("roster.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.Column("actor", sa.String(36), nullable=True),
        sa.Column("acting_for", sa.String(36), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "roster_slot",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("roster_id", sa.Integer(), sa.ForeignKey("roster.id", ondelete="CASCADE"), nullable=False),
        sa.Column("template_id", sa.Integer(), sa.ForeignKey("duty_template.id"), nullable=False),
        sa.Column("slot_key", sa.String(64), nullable=False),
        sa.Column("slot_ix", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("during_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("during_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("required", sa.JSON(), nullable=True),
    )
    op.create_table(
        "assignment",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("slot_id", sa.Integer(), sa.ForeignKey("roster_slot.id", ondelete="CASCADE"), nullable=False),
        sa.Column("personnel_id", sa.String(36), sa.ForeignKey("personnel.id"), nullable=False),
        sa.Column("member_role", sa.String(12), nullable=False, server_default="SOLO"),
        sa.Column("during_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("during_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("dual_charge", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("dual_charge_reason", sa.Text(), nullable=True),
        sa.Column("source", sa.String(16), nullable=False, server_default="ENGINE"),
        sa.Column("voided", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("explain", sa.JSON(), nullable=False),
        sa.CheckConstraint("member_role IN ('LEAD','PARTNER','SOLO')", name="ck_assign_role"),
        sa.CheckConstraint("source IN ('ENGINE','OVERRIDE','DOMINO','HARVEST','UNDERSTUDY')", name="ck_assign_src"),
        sa.CheckConstraint("NOT dual_charge OR dual_charge_reason IS NOT NULL", name="ck_assign_dual_reason"),
    )
    op.create_table(
        "unfilled_slot",
        sa.Column("slot_id", sa.Integer(), sa.ForeignKey("roster_slot.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("root_cause", sa.JSON(), nullable=False),
    )
    op.create_table(
        "approval",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("roster_id", sa.Integer(), sa.ForeignKey("roster.id", ondelete="CASCADE"), nullable=False),
        sa.Column("from_state", sa.String(16), nullable=False),
        sa.Column("to_state", sa.String(16), nullable=False),
        sa.Column("actor", sa.String(36), nullable=True),
        sa.Column("acting_for", sa.String(36), nullable=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
    )
    op.create_table(
        "override",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("roster_id", sa.Integer(), sa.ForeignKey("roster.id", ondelete="SET NULL"), nullable=True),
        sa.Column("station_id", sa.Integer(), sa.ForeignKey("station.id"), nullable=True),
        sa.Column("roster_version", sa.Integer(), nullable=True),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("slot_id", sa.Integer(), nullable=True),
        sa.Column("removed_personnel", sa.String(36), nullable=True),
        sa.Column("added_personnel", sa.String(36), nullable=True),
        sa.Column("actor", sa.String(36), nullable=False),
        sa.Column("acting_for", sa.String(36), nullable=True),
        sa.Column("reason_code", sa.String(32), nullable=False),
        sa.Column("reason_text", sa.Text(), nullable=False),
        sa.Column("burden_su_added", sa.Numeric(5, 2), nullable=False, server_default="0.00"),
        sa.Column("burden_su_removed", sa.Numeric(5, 2), nullable=False, server_default="0.00"),
        sa.Column("gates_violated", sa.JSON(), nullable=False),
        sa.Column("reason_vec", sa.JSON(), nullable=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("action IN ('ADD','REMOVE','SWAP','REPLACE','FORCE_SOFT')", name="ck_override_action"),
        sa.CheckConstraint("length(reason_text) >= 10", name="ck_override_reason_len"),
    )
    op.create_table(
        "day_status",
        sa.Column("station_id", sa.Integer(), sa.ForeignKey("station.id"), nullable=False),
        sa.Column("personnel_id", sa.String(36), sa.ForeignKey("personnel.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("block_start", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("bucket", sa.String(16), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("duty_label", sa.String(64), nullable=True),
        sa.Column("location", sa.Text(), nullable=True),
        sa.Column("assignment_id", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "bucket IN ('ACTIVE','REST','LEAVE_WOFF','ABSENT','AWAY','RESERVE')",
            name="ck_day_status_bucket",
        ),
    )
    op.create_table(
        "drift_flag",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("station_id", sa.Integer(), sa.ForeignKey("station.id"), nullable=False),
        sa.Column("block_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("code", sa.String(16), nullable=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("personnel_id", sa.String(36), nullable=True),
        sa.Column("detail", sa.JSON(), nullable=False),
        sa.Column("resolved_by", sa.String(36), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "kind IN ('MISSING','DOUBLE','UNRECORDED_TRANSITION','NOT_IN_ROLLCALL')",
            name="ck_drift_kind",
        ),
    )
    op.create_table(
        "strain_ledger",
        sa.Column("personnel_id", sa.String(36), sa.ForeignKey("personnel.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("on_date", sa.Date(), primary_key=True),
        sa.Column("su", sa.Numeric(5, 2), nullable=False, server_default="0.00"),
        sa.Column("nights", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("decayed", sa.Numeric(6, 2), nullable=False, server_default="0.00"),
    )
    op.create_table(
        "domino_plan",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("roster_id", sa.Integer(), sa.ForeignKey("roster.id", ondelete="CASCADE"), nullable=False),
        sa.Column("trigger_assignment", sa.Integer(), nullable=True),
        sa.Column("absent_personnel_id", sa.String(36), nullable=True),
        sa.Column("hops", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("chain", sa.JSON(), nullable=False),
        sa.Column("cost", sa.Numeric(8, 3), nullable=False, server_default="0.000"),
        sa.Column("state", sa.String(16), nullable=False, server_default="PROPOSED"),
        sa.Column("committed_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("state IN ('PROPOSED','COMMITTED','REJECTED')", name="ck_domino_state"),
    )
    op.create_table(
        "bandobast_event",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("during_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("during_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("location", sa.Text(), nullable=False),
        sa.Column("transit_hours", sa.SmallInteger(), nullable=False, server_default="2"),
        sa.Column("quota", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "harvest_draw",
        sa.Column("event_id", sa.Integer(), sa.ForeignKey("bandobast_event.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("personnel_id", sa.String(36), sa.ForeignKey("personnel.id"), primary_key=True),
        sa.Column("station_id", sa.Integer(), sa.ForeignKey("station.id"), nullable=False),
        sa.Column("explain", sa.JSON(), nullable=False),
    )
    op.create_table(
        "notification",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("to_personnel", sa.String(36), nullable=True),
        sa.Column("to_role", sa.String(24), nullable=True),
        sa.Column("station_id", sa.Integer(), nullable=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "broadcast",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("station_id", sa.Integer(), sa.ForeignKey("station.id"), nullable=True),
        sa.Column("author", sa.String(36), nullable=False),
        sa.Column("body_en", sa.Text(), nullable=False),
        sa.Column("body_kn", sa.Text(), nullable=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "report_job",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("code", sa.String(8), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("fmt", sa.String(8), nullable=False),
        sa.Column("file_path", sa.Text(), nullable=True),
        sa.Column("sha256", sa.LargeBinary(), nullable=True),
        sa.Column("sha256_hex", sa.String(64), nullable=True),
        sa.Column("by_user", sa.String(36), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="COMPLETED"),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
    )

    if dialect == "postgresql":
        # pgvector column for override reasons ONLY (never read by engine)
        op.execute(
            """
            ALTER TABLE override ADD COLUMN IF NOT EXISTS reason_vec_pg vector(384);
            CREATE INDEX IF NOT EXISTS idx_override_reason_vec_hnsw
                ON override USING hnsw (reason_vec_pg vector_cosine_ops);
            """
        )
        # EXCLUDE gist overlap constraints
        op.execute(
            """
            ALTER TABLE status_period
            ADD CONSTRAINT ex_status_period_overlap
            EXCLUDE USING gist (
                personnel_id WITH =,
                tstzrange(during_start, during_end) WITH &&
            ) WHERE (NOT cancelled);

            ALTER TABLE assignment
            ADD CONSTRAINT ex_assignment_overlap
            EXCLUDE USING gist (
                personnel_id WITH =,
                tstzrange(during_start, during_end) WITH &&
            ) WHERE (NOT voided AND NOT dual_charge);
            """
        )
        # Deferred conservation trigger on day_status
        op.execute(
            """
            CREATE OR REPLACE FUNCTION fn_check_day_status_conservation() RETURNS trigger AS $$
            DECLARE
                bucketed_n int;
                actual_n int;
                sid int;
                blk timestamptz;
            BEGIN
                sid := COALESCE(NEW.station_id, OLD.station_id);
                blk := COALESCE(NEW.block_start, OLD.block_start);
                SELECT COUNT(*) INTO bucketed_n
                  FROM day_status ds
                  JOIN personnel p ON p.id = ds.personnel_id
                 WHERE ds.station_id = sid AND ds.block_start = blk AND p.is_auxiliary = false AND p.active = true;
                SELECT COUNT(*) INTO actual_n
                  FROM personnel p
                 WHERE p.station_id = sid AND p.is_auxiliary = false AND p.active = true;
                IF bucketed_n <> actual_n THEN
                    RAISE EXCEPTION 'Conservation invariant violated for station % block %: bucketed=% actual=%',
                        sid, blk, bucketed_n, actual_n;
                END IF;
                RETURN NULL;
            END;
            $$ LANGUAGE plpgsql;

            DROP TRIGGER IF EXISTS trg_day_status_conservation ON day_status;
            CREATE CONSTRAINT TRIGGER trg_day_status_conservation
                AFTER INSERT OR UPDATE OR DELETE ON day_status
                DEFERRABLE INITIALLY DEFERRED
                FOR EACH ROW EXECUTE FUNCTION fn_check_day_status_conservation();
            """
        )
        # Auto C-OFF mint trigger when W/OFF is cancelled for duty
        op.execute(
            """
            CREATE OR REPLACE FUNCTION fn_mint_coff() RETURNS trigger AS $$
            BEGIN
                IF OLD.status = 'W_OFF' AND NEW.cancelled = true AND OLD.cancelled = false THEN
                    INSERT INTO coff_credit (personnel_id, earned_on, expires_on, source_status_period, state)
                    VALUES (NEW.personnel_id, CURRENT_DATE, CURRENT_DATE + INTERVAL '30 days', NEW.id, 'ESCROW');
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;

            DROP TRIGGER IF EXISTS trg_mint_coff ON status_period;
            CREATE TRIGGER trg_mint_coff
                AFTER UPDATE ON status_period
                FOR EACH ROW EXECUTE FUNCTION fn_mint_coff();
            """
        )
        # Publish guard trigger: block roster.state -> PUBLISHED if open drift_flag or conservation delta != 0
        op.execute(
            """
            CREATE OR REPLACE FUNCTION fn_guard_roster_publish() RETURNS trigger AS $$
            DECLARE
                open_drifts int;
                delta_val int;
            BEGIN
                IF NEW.state = 'PUBLISHED' AND OLD.state <> 'PUBLISHED' THEN
                    SELECT COUNT(*) INTO open_drifts
                      FROM drift_flag
                     WHERE station_id = NEW.station_id AND resolved_by IS NULL;
                    IF open_drifts > 0 THEN
                        RAISE EXCEPTION 'Cannot publish roster %: % unresolved drift flag(s)', NEW.id, open_drifts;
                    END IF;
                    delta_val := COALESCE((NEW.conservation_json->>'delta')::int, 0);
                    IF delta_val <> 0 THEN
                        RAISE EXCEPTION 'Cannot publish roster %: conservation delta=%', NEW.id, delta_val;
                    END IF;
                END IF;
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;

            DROP TRIGGER IF EXISTS trg_guard_roster_publish ON roster;
            CREATE TRIGGER trg_guard_roster_publish
                BEFORE UPDATE ON roster
                FOR EACH ROW EXECUTE FUNCTION fn_guard_roster_publish();
            """
        )
        # Views: v_strength, v_district_strength, v_rollcall_pool, v_repeat, v_shortage
        op.execute(
            """
            CREATE OR REPLACE VIEW v_strength AS
            SELECT
                s.id AS station_id,
                ss.rank,
                ss.sanctioned,
                COUNT(p.id) FILTER (WHERE p.active = true AND p.is_auxiliary = false) AS actual,
                ss.sanctioned - COUNT(p.id) FILTER (WHERE p.active = true AND p.is_auxiliary = false) AS vacant
            FROM station s
            JOIN station_sanction ss ON ss.station_id = s.id
            LEFT JOIN personnel p ON p.station_id = s.id AND p.rank = ss.rank AND p.active = true AND p.is_auxiliary = false
            GROUP BY s.id, ss.rank, ss.sanctioned;

            CREATE OR REPLACE VIEW v_district_strength AS
            SELECT
                st.subdivision_id,
                st.code AS station_code,
                st.name_en AS station_name_en,
                st.name_kn AS station_name_kn,
                vs.station_id,
                vs.rank,
                vs.sanctioned,
                vs.actual,
                vs.vacant
            FROM v_strength vs
            JOIN station st ON st.id = vs.station_id;

            CREATE OR REPLACE VIEW v_rollcall_pool AS
            SELECT DISTINCT
                ds.station_id,
                ds.block_start::date AS on_date,
                ds.personnel_id
            FROM day_status ds
            JOIN personnel p ON p.id = ds.personnel_id
            WHERE p.active = true
              AND p.is_auxiliary = false
              AND ds.bucket IN ('RESERVE');

            CREATE OR REPLACE VIEW v_repeat AS
            SELECT
                a.personnel_id,
                dt.code AS template_code,
                COUNT(*) AS n_in_window
            FROM assignment a
            JOIN roster_slot rs ON rs.id = a.slot_id
            JOIN duty_template dt ON dt.id = rs.template_id
            WHERE a.voided = false
              AND a.during_start >= NOW() - INTERVAL '14 days'
            GROUP BY a.personnel_id, dt.code;

            CREATE OR REPLACE VIEW v_shortage AS
            SELECT
                r.station_id,
                dt.code AS template_code,
                rs.during_start AS block_start,
                COUNT(us.slot_id) AS deficit
            FROM unfilled_slot us
            JOIN roster_slot rs ON rs.id = us.slot_id
            JOIN roster r ON r.id = rs.roster_id
            JOIN duty_template dt ON dt.id = rs.template_id
            GROUP BY r.station_id, dt.code, rs.during_start;
            """
        )
    elif dialect == "sqlite":
        # Portable views for SQLite
        op.execute(
            """
            CREATE VIEW IF NOT EXISTS v_strength AS
            SELECT
                s.id AS station_id,
                ss.rank AS rank,
                ss.sanctioned AS sanctioned,
                SUM(CASE WHEN p.id IS NOT NULL AND p.active = 1 AND p.is_auxiliary = 0 THEN 1 ELSE 0 END) AS actual,
                ss.sanctioned - SUM(CASE WHEN p.id IS NOT NULL AND p.active = 1 AND p.is_auxiliary = 0 THEN 1 ELSE 0 END) AS vacant
            FROM station s
            JOIN station_sanction ss ON ss.station_id = s.id
            LEFT JOIN personnel p ON p.station_id = s.id AND p.rank = ss.rank AND p.active = 1 AND p.is_auxiliary = 0
            GROUP BY s.id, ss.rank, ss.sanctioned;
            """
        )
        op.execute(
            """
            CREATE VIEW IF NOT EXISTS v_repeat AS
            SELECT
                a.personnel_id AS personnel_id,
                dt.code AS template_code,
                COUNT(*) AS n_in_window
            FROM assignment a
            JOIN roster_slot rs ON rs.id = a.slot_id
            JOIN duty_template dt ON dt.id = rs.template_id
            WHERE a.voided = 0
            GROUP BY a.personnel_id, dt.code;
            """
        )
        op.execute(
            """
            CREATE VIEW IF NOT EXISTS v_shortage AS
            SELECT
                r.station_id AS station_id,
                dt.code AS template_code,
                rs.during_start AS block_start,
                COUNT(us.slot_id) AS deficit
            FROM unfilled_slot us
            JOIN roster_slot rs ON rs.id = us.slot_id
            JOIN roster r ON r.id = rs.roster_id
            JOIN duty_template dt ON dt.id = rs.template_id
            GROUP BY r.station_id, dt.code, rs.during_start;
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    if dialect == "postgresql":
        for view in ["v_shortage", "v_repeat", "v_rollcall_pool", "v_district_strength", "v_strength"]:
            op.execute(f"DROP VIEW IF EXISTS {view};")
        op.execute("DROP TRIGGER IF EXISTS trg_guard_roster_publish ON roster;")
        op.execute("DROP FUNCTION IF EXISTS fn_guard_roster_publish();")
        op.execute("DROP TRIGGER IF EXISTS trg_mint_coff ON status_period;")
        op.execute("DROP FUNCTION IF EXISTS fn_mint_coff();")
        op.execute("DROP TRIGGER IF EXISTS trg_day_status_conservation ON day_status;")
        op.execute("DROP FUNCTION IF EXISTS fn_check_day_status_conservation();")
    elif dialect == "sqlite":
        for view in ["v_shortage", "v_repeat", "v_strength"]:
            op.execute(f"DROP VIEW IF EXISTS {view};")

    for table in [
        "report_job",
        "broadcast",
        "notification",
        "harvest_draw",
        "bandobast_event",
        "domino_plan",
        "strain_ledger",
        "drift_flag",
        "day_status",
        "override",
        "approval",
        "unfilled_slot",
        "assignment",
        "roster_slot",
        "roster_version",
        "roster",
        "duty_requirement",
        "coff_credit",
        "leave_request",
        "leave_balance",
        "attendance",
        "status_period",
    ]:
        op.drop_table(table)
