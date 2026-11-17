"""add default-off generic opportunity intake review queue

Revision ID: b1c7a4e9d503
Revises: f6a20261028
Create Date: 2026-10-29

Creates permission configuration and private candidate-review tables only.
No source rows are seeded, no source is enabled, and this migration is prepared
but intentionally not applied as part of the authorized local-only work.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b1c7a4e9d503"
down_revision: Union[str, None] = "f6a20261028"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "opportunity_intake_sources",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source_key", sa.String(length=80), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("permission_reference", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("terms_reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("terms_reviewed_by", sa.String(length=100), nullable=True),
        sa.Column("allowed_fields", sa.JSON(), nullable=False),
        sa.Column("max_items_per_run", sa.Integer(), nullable=False, server_default=sa.text("25")),
        sa.Column("max_runs_per_day", sa.Integer(), nullable=False, server_default=sa.text("2")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("source_key", name="uq_opportunity_intake_source_key"),
        sa.CheckConstraint(
            "max_items_per_run >= 1 AND max_items_per_run <= 100",
            name="ck_opportunity_intake_source_item_limit",
        ),
        sa.CheckConstraint(
            "max_runs_per_day >= 1 AND max_runs_per_day <= 24",
            name="ck_opportunity_intake_source_daily_limit",
        ),
    )
    op.create_index(
        "ix_opportunity_intake_sources_source_key",
        "opportunity_intake_sources",
        ["source_key"],
        unique=False,
    )

    op.create_table(
        "opportunity_intake_candidates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "source_id",
            sa.Integer(),
            sa.ForeignKey("opportunity_intake_sources.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("source_key", sa.String(length=80), nullable=False),
        sa.Column("source_name", sa.String(length=200), nullable=False),
        sa.Column("permission_reference", sa.String(length=500), nullable=False),
        sa.Column("terms_reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("terms_reviewed_by", sa.String(length=100), nullable=False),
        sa.Column("source_record_id", sa.String(length=255), nullable=True),
        sa.Column("fingerprint", sa.String(length=80), nullable=False),
        sa.Column("content_hash", sa.String(length=80), nullable=False),
        sa.Column("approved_content_hash", sa.String(length=80), nullable=True),
        sa.Column("approved_destination_url", sa.String(length=1000), nullable=True),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("how_it_works", sa.Text(), nullable=True),
        sa.Column("requirements", sa.Text(), nullable=True),
        sa.Column("reward_info", sa.String(length=60), nullable=True),
        sa.Column(
            "category_id",
            sa.Integer(),
            sa.ForeignKey("categories.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("source_url", sa.String(length=1000), nullable=False),
        sa.Column("destination_url", sa.String(length=1000), nullable=False),
        sa.Column("eligibility_text", sa.Text(), nullable=True),
        sa.Column("eligibility_scope", sa.String(length=40), nullable=False, server_default="unknown"),
        sa.Column("deadline_text", sa.String(length=120), nullable=True),
        sa.Column("deadline_timezone", sa.String(length=80), nullable=True),
        sa.Column("source_status", sa.String(length=40), nullable=True),
        sa.Column("source_status_state", sa.String(length=12), nullable=False, server_default="unknown"),
        sa.Column("source_closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_free", sa.Boolean(), nullable=True),
        sa.Column("requires_deposit", sa.Boolean(), nullable=True),
        sa.Column("requires_kyc", sa.Boolean(), nullable=True),
        sa.Column(
            "linked_opportunity_id",
            sa.Integer(),
            sa.ForeignKey("opportunities.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="queued"),
        sa.Column("public_approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewed_by", sa.String(length=100), nullable=True),
        sa.Column("review_reason_code", sa.String(length=80), nullable=True),
        sa.Column("review_reason", sa.Text(), nullable=True),
        sa.Column(
            "duplicate_of_candidate_id",
            sa.Integer(),
            sa.ForeignKey("opportunity_intake_candidates.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "source_id", "fingerprint", name="uq_opportunity_intake_source_fingerprint"
        ),
        sa.UniqueConstraint(
            "source_id", "source_record_id", name="uq_opportunity_intake_source_record"
        ),
        sa.UniqueConstraint(
            "linked_opportunity_id", name="uq_opportunity_intake_linked_opportunity"
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'draft_created', 'draft_needs_review', 'needs_re_review', "
            "'listed', 'rejected', 'duplicate', 'stale', 'expired')",
            name="ck_opportunity_intake_candidate_status",
        ),
        sa.CheckConstraint(
            "eligibility_scope IN ('explicit_nigeria', 'nigeria_state_limited', "
            "'general_international', 'unknown')",
            name="ck_opportunity_intake_eligibility_scope",
        ),
        sa.CheckConstraint(
            "source_status_state IN ('open', 'closed', 'unknown')",
            name="ck_opportunity_intake_source_status_state",
        ),
    )
    op.create_index(
        "ix_opportunity_intake_candidates_source_id",
        "opportunity_intake_candidates",
        ["source_id"],
        unique=False,
    )
    op.create_index(
        "ix_opportunity_intake_status_first_seen",
        "opportunity_intake_candidates",
        ["status", "first_seen_at"],
        unique=False,
    )
    op.create_index(
        "ix_opportunity_intake_candidates_linked_opportunity_id",
        "opportunity_intake_candidates",
        ["linked_opportunity_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_opportunity_intake_candidates_linked_opportunity_id",
        table_name="opportunity_intake_candidates",
    )
    op.drop_index(
        "ix_opportunity_intake_status_first_seen",
        table_name="opportunity_intake_candidates",
    )
    op.drop_index(
        "ix_opportunity_intake_candidates_source_id",
        table_name="opportunity_intake_candidates",
    )
    op.drop_table("opportunity_intake_candidates")
    op.drop_index(
        "ix_opportunity_intake_sources_source_key",
        table_name="opportunity_intake_sources",
    )
    op.drop_table("opportunity_intake_sources")
