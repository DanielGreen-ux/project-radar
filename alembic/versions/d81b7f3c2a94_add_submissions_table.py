"""add submissions table

Revision ID: d81b7f3c2a94
Revises: c4f1a9e27b30
Create Date: 2026-10-23 23:55:00.000000

One table for everything the public sends: feedback, corrections and
disputes, and opportunity suggestions. The reading workflow is identical for
all three, so they share a row shape with optional type-specific fields.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = 'd81b7f3c2a94'
down_revision: Union[str, None] = 'c4f1a9e27b30'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    kind_enum = sa.Enum(
        "FEEDBACK", "DISPUTE", "OPPORTUNITY", name="submissionkind"
    )
    status_enum = sa.Enum(
        "NEW", "READ", "ACTIONED", "REJECTED", name="submissionstatus"
    )

    op.create_table(
        "submissions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", kind_enum, nullable=False),
        sa.Column("status", status_enum, nullable=False),
        sa.Column("subject", sqlmodel.sql.sqltypes.AutoString(length=200), nullable=True),
        sa.Column("body", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("contact_email", sqlmodel.sql.sqltypes.AutoString(length=200), nullable=True),
        sa.Column("opportunity_url", sqlmodel.sql.sqltypes.AutoString(length=500), nullable=True),
        sa.Column("related_opportunity_id", sa.Integer(), nullable=True),
        sa.Column("related_report_id", sa.Integer(), nullable=True),
        sa.Column("proposed_name", sqlmodel.sql.sqltypes.AutoString(length=200), nullable=True),
        sa.Column("proposed_url", sqlmodel.sql.sqltypes.AutoString(length=500), nullable=True),
        sa.Column("admin_note", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("handled_by", sqlmodel.sql.sqltypes.AutoString(length=100), nullable=True),
        sa.Column("ip_hash", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("user_agent", sqlmodel.sql.sqltypes.AutoString(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["related_opportunity_id"], ["opportunities.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_submissions_kind", "submissions", ["kind"], unique=False)
    op.create_index("ix_submissions_status", "submissions", ["status"], unique=False)
    op.create_index("ix_submissions_created_at", "submissions", ["created_at"], unique=False)
    op.create_index("ix_submissions_ip_hash", "submissions", ["ip_hash"], unique=False)
    op.create_index(
        "ix_submissions_related_opportunity_id",
        "submissions",
        ["related_opportunity_id"],
        unique=False,
    )
    op.create_index(
        "ix_submissions_related_report_id", "submissions", ["related_report_id"], unique=False
    )


def downgrade() -> None:
    op.drop_table("submissions")
    sa.Enum(name="submissionkind").drop(op.get_bind(), checkfirst=True)
    sa.Enum(name="submissionstatus").drop(op.get_bind(), checkfirst=True)
