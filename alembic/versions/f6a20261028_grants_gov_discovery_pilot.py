"""add isolated Grants.gov opportunity-discovery pilot tables

Revision ID: f6a20261028
Revises: c3e4a91f7b62
Create Date: 2026-10-28

All collection switches are seeded off. The collector role is provisioned
separately and is limited to discovery configuration reads plus candidate/run
writes; it cannot access accounts, admins, or public contribution tables.
"""
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f6a20261028"
down_revision: Union[str, None] = "9f2c7a41d6b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _json_type():
    # Generic JSON works on PostgreSQL and SQLite (as JSON text for QA).
    return sa.JSON()


def upgrade() -> None:
    op.create_table(
        "opportunity_discovery_control",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("global_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("privacy_notice_confirmed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("retention_policy_confirmed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("audience_gate_confirmed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("min_explicit_non_us_share", sa.Float(), nullable=False, server_default=sa.text("0.20")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.String(length=100), nullable=True),
    )

    op.create_table(
        "opportunity_discovery_sources",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_key", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("api_base_url", sa.String(length=255), nullable=False),
        sa.Column("terms_url", sa.String(length=500), nullable=False),
        sa.Column("docs_url", sa.String(length=500), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("terms_reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("terms_reviewed_by", sa.String(length=100), nullable=True),
        sa.Column("circuit_reset_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("circuit_reset_by", sa.String(length=100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("source_key", name="uq_opportunity_discovery_sources_source_key"),
    )

    op.create_table(
        "opportunity_discovery_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "source_id",
            sa.Integer(),
            sa.ForeignKey("opportunity_discovery_sources.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("requested_by", sa.String(length=100), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cursor_before", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("cursor_after", sa.Integer(), nullable=True),
        sa.Column("requested_limit", sa.Integer(), nullable=False, server_default=sa.text("20")),
        sa.Column("audience_review_override", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("parser_version", sa.String(length=40), nullable=False),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("error_code", sa.String(length=40), nullable=True),
        sa.Column("failure_streak", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("counters", _json_type(), nullable=False),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed', 'cancelled', 'expired')",
            name="ck_opportunity_discovery_runs_status",
        ),
    )

    op.create_table(
        "opportunity_discovery_candidates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "source_id",
            sa.Integer(),
            sa.ForeignKey("opportunity_discovery_sources.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "last_run_id",
            sa.Integer(),
            sa.ForeignKey("opportunity_discovery_runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("source_record_id", sa.String(length=40), nullable=True),
        sa.Column("opportunity_number", sa.String(length=100), nullable=True),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("content_hash", sa.String(length=80), nullable=False),
        sa.Column("approved_content_hash", sa.String(length=80), nullable=True),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("agency_name", sa.String(length=200), nullable=True),
        sa.Column("agency_code", sa.String(length=40), nullable=True),
        sa.Column("source_url", sa.String(length=600), nullable=False),
        sa.Column("destination_url", sa.String(length=600), nullable=False),
        sa.Column("destination_host", sa.String(length=255), nullable=False),
        sa.Column("effective_host", sa.String(length=255), nullable=False),
        sa.Column("approved_destination_url", sa.String(length=600), nullable=True),
        sa.Column("approved_destination_host", sa.String(length=255), nullable=True),
        sa.Column("approved_effective_host", sa.String(length=255), nullable=True),
        sa.Column("eligibility_text", sa.Text(), nullable=True),
        sa.Column("applicant_types", _json_type(), nullable=False),
        sa.Column("is_explicit_non_us", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_individual_eligible", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("eligibility_route", sa.String(length=32), nullable=True),
        sa.Column("deadline_text", sa.String(length=120), nullable=True),
        sa.Column("deadline_timezone", sa.String(length=80), nullable=True),
        sa.Column("deadline_utc", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_updated_text", sa.String(length=120), nullable=True),
        sa.Column("source_status", sa.String(length=32), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("review_reason_code", sa.String(length=40), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewed_by", sa.String(length=100), nullable=True),
        # Intentionally no FK to opportunities: the collector must not need
        # REFERENCES/SELECT privileges on public listing or user tables.
        sa.Column("linked_opportunity_id", sa.Integer(), nullable=True),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "source_id", "fingerprint", name="uq_opportunity_discovery_candidate_fingerprint"
        ),
        sa.UniqueConstraint(
            "source_id", "source_record_id", name="uq_opportunity_discovery_candidate_source_record"
        ),
    )

    op.create_table(
        "opportunity_discovery_seen_keys",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "source_id",
            sa.Integer(),
            sa.ForeignKey("opportunity_discovery_sources.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "last_run_id",
            sa.Integer(),
            sa.ForeignKey("opportunity_discovery_runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("is_explicit_non_us", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_individual_eligible", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_ambiguous", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("source_id", "fingerprint", name="uq_opportunity_discovery_seen_fingerprint"),
    )

    op.create_table(
        "opportunity_discovery_candidate_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "candidate_id",
            sa.Integer(),
            sa.ForeignKey("opportunity_discovery_candidates.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "run_id",
            sa.Integer(),
            sa.ForeignKey("opportunity_discovery_runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("previous_status", sa.String(length=24), nullable=True),
        sa.Column("new_status", sa.String(length=24), nullable=True),
        sa.Column("previous_hash", sa.String(length=80), nullable=True),
        sa.Column("new_hash", sa.String(length=80), nullable=True),
        sa.Column("review_minutes", sa.Integer(), nullable=True),
        sa.Column("worthwhile_to_list", sa.Boolean(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_index("ix_opportunity_discovery_runs_source_id", "opportunity_discovery_runs", ["source_id"])
    op.create_index("ix_opportunity_discovery_runs_status", "opportunity_discovery_runs", ["status"])
    op.create_index("ix_opportunity_discovery_runs_source_requested", "opportunity_discovery_runs", ["source_id", "requested_at"])
    op.create_index("ix_opportunity_discovery_runs_status_expires", "opportunity_discovery_runs", ["status", "expires_at"])
    op.create_index(
        "uq_opportunity_discovery_one_active_run",
        "opportunity_discovery_runs",
        [sa.text("(1)")],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running')"),
        sqlite_where=sa.text("status IN ('queued', 'running')"),
    )
    op.create_index("ix_opportunity_discovery_candidates_source_id", "opportunity_discovery_candidates", ["source_id"])
    op.create_index("ix_opportunity_discovery_candidates_last_run_id", "opportunity_discovery_candidates", ["last_run_id"])
    op.create_index("ix_opportunity_discovery_candidates_fingerprint", "opportunity_discovery_candidates", ["fingerprint"])
    op.create_index("ix_opportunity_discovery_candidates_status", "opportunity_discovery_candidates", ["status"])
    op.create_index("ix_opportunity_discovery_candidates_linked_opportunity_id", "opportunity_discovery_candidates", ["linked_opportunity_id"])
    op.create_index("ix_opportunity_discovery_candidates_status_created", "opportunity_discovery_candidates", ["status", "first_seen_at"])
    op.create_index("ix_opportunity_discovery_seen_keys_source_id", "opportunity_discovery_seen_keys", ["source_id"])
    op.create_index("ix_opportunity_discovery_seen_keys_last_run_id", "opportunity_discovery_seen_keys", ["last_run_id"])
    op.create_index("ix_opportunity_discovery_seen_keys_source_first", "opportunity_discovery_seen_keys", ["source_id", "first_seen_at"])
    op.create_index("ix_opportunity_discovery_candidate_events_candidate_id", "opportunity_discovery_candidate_events", ["candidate_id"])
    op.create_index("ix_opportunity_discovery_candidate_events_run_id", "opportunity_discovery_candidate_events", ["run_id"])
    op.create_index("ix_opportunity_discovery_candidate_events_candidate_time", "opportunity_discovery_candidate_events", ["candidate_id", "created_at"])
    op.create_index("ix_opportunity_discovery_candidate_events_run", "opportunity_discovery_candidate_events", ["run_id"])

    # Worker-side status auditing uses a PostgreSQL SECURITY DEFINER trigger.
    # The local SQLite QA path does not run the discovery worker; admin-side
    # actions continue to be audited by the web application with the
    # authenticated admin actor. Keep this DDL confined to PostgreSQL so a
    # development SQLite database can complete the versioned migration chain.
    if op.get_bind().dialect.name == "postgresql":
        op.execute("""
            CREATE OR REPLACE FUNCTION public.audit_opportunity_discovery_run_status()
            RETURNS trigger
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path = pg_catalog, public
            AS $body$
            DECLARE
                actor_text text;
                reason_text text;
            BEGIN
                IF TG_OP = 'UPDATE' AND NEW.status IS DISTINCT FROM OLD.status THEN
                    IF NEW.status IN ('running', 'completed', 'failed', 'expired')
                       OR (NEW.status = 'cancelled'
                           AND NEW.error_code IS DISTINCT FROM 'admin_cancelled') THEN
                        IF NEW.error_code = 'request_expired_admin' THEN
                            RETURN NEW;
                        END IF;
                        actor_text := 'system:discovery-worker';
                        reason_text := COALESCE(NEW.error_code, 'worker_status_transition');
                        INSERT INTO public.moderation_audit_events (
                            subject_type, subject_id, previous_status, new_status,
                            reason, actor, subject_text_snapshot, created_at
                        ) VALUES (
                            'opportunity_discovery_run', NEW.id, OLD.status, NEW.status,
                            left(reason_text, 1000), actor_text,
                            format('Discovery run ID: %s; status: %s -> %s',
                                   NEW.id, OLD.status, NEW.status),
                            CURRENT_TIMESTAMP
                        );
                    END IF;
                END IF;
                RETURN NEW;
            END;
            $body$;
        """)
        op.execute("""
            REVOKE ALL ON FUNCTION public.audit_opportunity_discovery_run_status() FROM PUBLIC
        """)
        op.execute("""
            CREATE TRIGGER trg_opportunity_discovery_run_status_audit
            AFTER UPDATE OF status ON public.opportunity_discovery_runs
            FOR EACH ROW
            WHEN (OLD.status IS DISTINCT FROM NEW.status)
            EXECUTE FUNCTION public.audit_opportunity_discovery_run_status()
        """)

    now = datetime.now(timezone.utc)
    controls = sa.table(
        "opportunity_discovery_control",
        sa.column("id", sa.Integer),
        sa.column("global_enabled", sa.Boolean),
        sa.column("privacy_notice_confirmed", sa.Boolean),
        sa.column("retention_policy_confirmed", sa.Boolean),
        sa.column("audience_gate_confirmed", sa.Boolean),
        sa.column("min_explicit_non_us_share", sa.Float),
        sa.column("updated_at", sa.DateTime(timezone=True)),
        sa.column("updated_by", sa.String),
    )
    op.bulk_insert(
        controls,
        [{
            "id": 1,
            "global_enabled": False,
            "privacy_notice_confirmed": False,
            "retention_policy_confirmed": False,
            "audience_gate_confirmed": False,
            "min_explicit_non_us_share": 0.20,
            "updated_at": now,
            "updated_by": None,
        }],
    )

    sources = sa.table(
        "opportunity_discovery_sources",
        sa.column("id", sa.Integer),
        sa.column("source_key", sa.String),
        sa.column("name", sa.String),
        sa.column("api_base_url", sa.String),
        sa.column("terms_url", sa.String),
        sa.column("docs_url", sa.String),
        sa.column("enabled", sa.Boolean),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    op.bulk_insert(
        sources,
        [{
            "id": 1,
            "source_key": "grants-gov",
            "name": "Grants.gov",
            "api_base_url": "https://api.grants.gov",
            "terms_url": "https://grants.gov/api/terms-conditions",
            "docs_url": "https://grants.gov/api/api-guide",
            "enabled": False,
            "created_at": now,
            "updated_at": now,
        }],
    )


def downgrade() -> None:
    raise RuntimeError(
        "Refusing to drop Grants.gov discovery candidates, review events, or source history. "
        "Preserve/backup these records and use a reviewed data-retention process before any rollback."
    )
