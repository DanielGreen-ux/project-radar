"""Add a shared append-only moderation audit stream.

Revision ID: a7d042ce9c51
Revises: f42a91d8b6c0
Create Date: 2026-10-25
"""
from alembic import op
import sqlalchemy as sa


revision = "a7d042ce9c51"
down_revision = "f42a91d8b6c0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        # SQLAlchemy stores enum member names (e.g. REMOVED) in this native type.
        # The value is only used by application code after this migration commits.
        op.execute("ALTER TYPE reportmoderation ADD VALUE IF NOT EXISTS 'REMOVED'")

    op.create_table(
        "moderation_audit_events",
        sa.Column("id", sa.Integer(), nullable=False),
        # A polymorphic subject reference deliberately has no foreign key: retain
        # the snapshot/history if a subject row is later deleted under an approved
        # retention or privacy process. Correction requests will use this same log.
        sa.Column("subject_type", sa.String(length=40), nullable=False),
        sa.Column("subject_id", sa.Integer(), nullable=False),
        sa.Column("previous_status", sa.String(length=32), nullable=True),
        sa.Column("new_status", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("subject_text_snapshot", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_moderation_audit_events_subject_time",
        "moderation_audit_events",
        ["subject_type", "subject_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        removed_count = bind.execute(
            sa.text(
                "SELECT COUNT(*) FROM community_reports "
                "WHERE moderation_state = 'REMOVED'"
            )
        ).scalar_one()
    else:
        # SQLAlchemy Enum stores member names on SQLite as well; tolerate either
        # representation in a hand-migrated development database.
        removed_count = bind.execute(
            sa.text(
                "SELECT COUNT(*) FROM community_reports "
                "WHERE moderation_state IN ('REMOVED', 'removed')"
            )
        ).scalar_one()
    if removed_count:
        raise RuntimeError(
            "Cannot downgrade report moderation audit while removed reports exist; "
            "that would make their status unreadable. Preserve the data and keep this revision."
        )

    op.drop_index(
        "ix_moderation_audit_events_subject_time",
        table_name="moderation_audit_events",
    )
    op.drop_table("moderation_audit_events")
    # PostgreSQL enum labels cannot be removed safely in-place. The unused REMOVED
    # label is intentionally left behind; existing statuses remain compatible.
