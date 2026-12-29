"""Rev 001: static, semi-static, auth, and append-only audit_log with SHA-256 hash chain.

On PostgreSQL 16, creates extensions (pgcrypto, btree_gist, vector), enums,
EXCLUDE gist on station_charge, and audit_log chain + immutability triggers.
On SQLite dev databases, creates equivalent portable tables via SQLAlchemy.

Revision ID: 001_static_semistatic_audit
Revises: None
Create Date: 2026-12-29
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "001_static_semistatic_audit"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    if dialect == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto;")
        op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist;")
        op.execute("CREATE EXTENSION IF NOT EXISTS vector;")

        op.execute(
            """
            DO $$ BEGIN
                CREATE TYPE rank_t AS ENUM ('PI','PSI','ASI','HC','PC','HG');
            EXCEPTION WHEN duplicate_object THEN NULL; END $$;
            DO $$ BEGIN
                CREATE TYPE gender_t AS ENUM ('M','F');
            EXCEPTION WHEN duplicate_object THEN NULL; END $$;
            DO $$ BEGIN
                CREATE TYPE cadre_t AS ENUM ('CIVIL','ARMED','AUX');
            EXCEPTION WHEN duplicate_object THEN NULL; END $$;
            DO $$ BEGIN
                CREATE TYPE role_t AS ENUM ('SP','DYSP','DCRB','SHO','ACTING_PSI','SW','ASW','PERSONNEL','SYSADMIN');
            EXCEPTION WHEN duplicate_object THEN NULL; END $$;
            """
        )

    op.create_table(
        "district",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name_en", sa.Text(), nullable=False),
        sa.Column("name_kn", sa.Text(), nullable=False),
    )
    op.create_table(
        "subdivision",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("district_id", sa.Integer(), sa.ForeignKey("district.id"), nullable=False),
        sa.Column("name_en", sa.Text(), nullable=False),
        sa.Column("name_kn", sa.Text(), nullable=False),
    )
    op.create_table(
        "station",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("subdivision_id", sa.Integer(), sa.ForeignKey("subdivision.id"), nullable=False),
        sa.Column("code", sa.String(32), unique=True, nullable=False),
        sa.Column("name_en", sa.Text(), nullable=False),
        sa.Column("name_kn", sa.Text(), nullable=False),
        sa.Column("rule_config_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("rule_config_version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.create_table(
        "station_sanction",
        sa.Column("station_id", sa.Integer(), sa.ForeignKey("station.id"), primary_key=True),
        sa.Column("rank", sa.String(8), primary_key=True),
        sa.Column("sanctioned", sa.SmallInteger(), nullable=False),
        sa.CheckConstraint("sanctioned >= 0", name="ck_sanction_nonneg"),
        sa.CheckConstraint("rank <> 'HG'", name="ck_sanction_no_hg"),
    )
    op.create_table(
        "case_head_count",
        sa.Column("station_id", sa.Integer(), sa.ForeignKey("station.id"), primary_key=True),
        sa.Column("on_date", sa.Date(), primary_key=True),
        sa.Column("head", sa.String(16), primary_key=True),
        sa.Column("n", sa.Integer(), nullable=False, server_default="0"),
        sa.CheckConstraint("head IN ('FIR','UDR','KP_ACT','DP','FA')", name="ck_case_head"),
    )
    op.create_table(
        "duty_template",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("station_id", sa.Integer(), sa.ForeignKey("station.id"), nullable=True),
        sa.Column("code", sa.String(48), nullable=False),
        sa.Column("name_en", sa.Text(), nullable=False),
        sa.Column("name_kn", sa.Text(), nullable=True),
        sa.Column("category", sa.String(24), nullable=False),
        sa.Column("criticality", sa.String(24), nullable=False),
        sa.Column("start_t", sa.Time(), nullable=False),
        sa.Column("end_t", sa.Time(), nullable=False),
        sa.Column("is_night", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("strain_su", sa.Numeric(4, 2), nullable=False, server_default="1.00"),
        sa.Column("allowed_ranks", sa.JSON(), nullable=False),
        sa.Column("skill_req", sa.JSON(), nullable=False),
        sa.Column("gender_req", sa.String(2), nullable=True),
        sa.Column("min_service_yrs", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("composition", sa.JSON(), nullable=True),
        sa.Column("court_scaling", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("handover_chain", sa.String(32), nullable=True),
        sa.Column("priority", sa.SmallInteger(), nullable=False, server_default="50"),
        sa.UniqueConstraint("station_id", "code", name="uq_duty_tpl_station_code"),
    )
    op.create_table(
        "personnel",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("station_id", sa.Integer(), sa.ForeignKey("station.id"), nullable=False),
        sa.Column("belt_no", sa.String(32), nullable=False),
        sa.Column("official_id", sa.String(64), unique=True, nullable=False),
        sa.Column("name_en", sa.Text(), nullable=False),
        sa.Column("name_kn", sa.Text(), nullable=True),
        sa.Column("rank", sa.String(8), nullable=False),
        sa.Column("gender", sa.String(2), nullable=False),
        sa.Column("cadre", sa.String(12), nullable=False, server_default="CIVIL"),
        sa.Column("is_auxiliary", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("doj", sa.Date(), nullable=False),
        sa.Column("phone_enc", sa.LargeBinary(), nullable=True),
        sa.Column("address_enc", sa.LargeBinary(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("display_label", sa.String(64), nullable=True),
        sa.UniqueConstraint("station_id", "rank", "belt_no", name="uq_personnel_belt"),
    )
    op.create_table(
        "personnel_skill",
        sa.Column("personnel_id", sa.String(36), sa.ForeignKey("personnel.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("skill", sa.String(16), primary_key=True),
        sa.CheckConstraint("skill IN ('CCTNS','DRIVER','CRIME','SW','SB','COMPUTER','LO')", name="ck_personnel_skill"),
    )
    op.create_table(
        "service_event",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("personnel_id", sa.String(36), sa.ForeignKey("personnel.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("from_station", sa.Integer(), nullable=True),
        sa.Column("to_station", sa.Integer(), nullable=True),
        sa.Column("from_rank", sa.String(8), nullable=True),
        sa.Column("to_rank", sa.String(8), nullable=True),
        sa.Column("effective_start", sa.Date(), nullable=False),
        sa.Column("effective_end", sa.Date(), nullable=True),
        sa.Column("order_ref", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "kind IN ('TRANSFER','PROMOTION','DEPUTATION','TRAINING','OOD','REVERSION')",
            name="ck_service_event_kind",
        ),
    )
    op.create_table(
        "continuity_pin",
        sa.Column("station_id", sa.Integer(), sa.ForeignKey("station.id"), primary_key=True),
        sa.Column("post_code", sa.String(48), primary_key=True),
        sa.Column("personnel_id", sa.String(36), sa.ForeignKey("personnel.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("role", sa.String(16), nullable=False, server_default="ANCHOR"),
        sa.Column("ord", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.CheckConstraint("role IN ('ANCHOR','UNDERSTUDY')", name="ck_pin_role"),
    )
    op.create_table(
        "station_charge",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("station_id", sa.Integer(), sa.ForeignKey("station.id"), nullable=False),
        sa.Column("personnel_id", sa.String(36), sa.ForeignKey("personnel.id"), nullable=False),
        sa.Column("acting", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("during_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("during_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
    )
    op.create_table(
        "app_user",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("username", sa.String(64), unique=True, nullable=False),
        sa.Column("pwd_argon2", sa.Text(), nullable=False),
        sa.Column("personnel_id", sa.String(36), sa.ForeignKey("personnel.id"), nullable=True),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column("mfa_secret_enc", sa.LargeBinary(), nullable=True),
        sa.Column("disabled", sa.Boolean(), nullable=False, server_default="false"),
        sa.CheckConstraint(
            "role IN ('SP','DYSP','DCRB','SHO','ACTING_PSI','SW','ASW','PERSONNEL','SYSADMIN')",
            name="ck_app_user_role",
        ),
    )
    op.create_table(
        "user_scope",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False),
        sa.Column("station_id", sa.Integer(), sa.ForeignKey("station.id"), nullable=True),
        sa.Column("subdivision_id", sa.SmallInteger(), nullable=True),
        sa.Column("district_id", sa.SmallInteger(), nullable=True),
    )
    op.create_table(
        "audit_log",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor", sa.String(36), nullable=True),
        sa.Column("actor_role", sa.String(24), nullable=True),
        sa.Column("acting_for", sa.String(36), nullable=True),
        sa.Column("station_id", sa.Integer(), nullable=True),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("entity", sa.String(64), nullable=False),
        sa.Column("entity_id", sa.String(64), nullable=True),
        sa.Column("before", sa.JSON(), nullable=True),
        sa.Column("after", sa.JSON(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("ip", sa.String(64), nullable=True),
        sa.Column("prev_hash", sa.LargeBinary(), nullable=True),
        sa.Column("row_hash", sa.LargeBinary(), nullable=False),
        sa.Column("payload_canonical", sa.Text(), nullable=True),
    )

    if dialect == "postgresql":
        # Non-overlapping station charge windows
        op.execute(
            """
            ALTER TABLE station_charge
            ADD CONSTRAINT ex_station_charge_overlap
            EXCLUDE USING gist (
                station_id WITH =,
                tstzrange(during_start, COALESCE(during_end, 'infinity'::timestamptz)) WITH &&
            );
            """
        )
        # Append-only SHA-256 hash chain + immutability triggers
        op.execute("REVOKE UPDATE, DELETE, TRUNCATE ON audit_log FROM PUBLIC;")
        op.execute(
            """
            CREATE OR REPLACE FUNCTION fn_audit_chain() RETURNS trigger AS $$
            DECLARE
                last_h bytea;
                payload bytea;
            BEGIN
                PERFORM pg_advisory_xact_lock(7001);
                SELECT row_hash INTO last_h FROM audit_log ORDER BY id DESC LIMIT 1;
                IF last_h IS NULL THEN
                    last_h := decode(repeat('00', 32), 'hex');
                END IF;
                NEW.prev_hash := last_h;
                IF NEW.payload_canonical IS NOT NULL THEN
                    payload := convert_to(NEW.payload_canonical, 'UTF8');
                ELSE
                    payload := convert_to(jsonb_build_object(
                        'at', NEW.at, 'actor', NEW.actor, 'actor_role', NEW.actor_role,
                        'acting_for', NEW.acting_for, 'station_id', NEW.station_id,
                        'action', NEW.action, 'entity', NEW.entity, 'entity_id', NEW.entity_id,
                        'before', NEW.before, 'after', NEW.after, 'reason', NEW.reason
                    )::text, 'UTF8');
                END IF;
                NEW.row_hash := digest(NEW.prev_hash || payload, 'sha256');
                RETURN NEW;
            END;
            $$ LANGUAGE plpgsql;

            DROP TRIGGER IF EXISTS trg_audit_chain ON audit_log;
            CREATE TRIGGER trg_audit_chain
                BEFORE INSERT ON audit_log
                FOR EACH ROW EXECUTE FUNCTION fn_audit_chain();

            CREATE OR REPLACE FUNCTION fn_audit_immutable() RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'audit_log is append-only; UPDATE/DELETE forbidden';
            END;
            $$ LANGUAGE plpgsql;

            DROP TRIGGER IF EXISTS trg_audit_immutable ON audit_log;
            CREATE TRIGGER trg_audit_immutable
                BEFORE UPDATE OR DELETE ON audit_log
                FOR EACH ROW EXECUTE FUNCTION fn_audit_immutable();
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_audit_immutable ON audit_log;")
        op.execute("DROP TRIGGER IF EXISTS trg_audit_chain ON audit_log;")
        op.execute("DROP FUNCTION IF EXISTS fn_audit_immutable();")
        op.execute("DROP FUNCTION IF EXISTS fn_audit_chain();")

    for table in [
        "audit_log",
        "user_scope",
        "app_user",
        "station_charge",
        "continuity_pin",
        "service_event",
        "personnel_skill",
        "personnel",
        "duty_template",
        "case_head_count",
        "station_sanction",
        "station",
        "subdivision",
        "district",
    ]:
        op.drop_table(table)
