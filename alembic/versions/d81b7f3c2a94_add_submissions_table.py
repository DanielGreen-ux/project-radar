"""add submissions table

Revision ID: d81b7f3c2a94
Revises: c4f1a9e27b30
Create Date: 2026-10-23 23:55:00

One table for everything the public sends: feedback, corrections and
disputes, and opportunity suggestions. The reading workflow is identical for
all three, so they share a row shape with optional type-specific fields.

Development databases may already contain this table because older app
startup used SQLModel.metadata.create_all(). Reuse a compatible table and
create only missing indexes rather than failing or replacing its data.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


revision: str = "d81b7f3c2a94"
down_revision: Union[str, None] = "c4f1a9e27b30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_SUBMISSION_COLUMNS = {
    "id", "kind", "status", "subject", "body", "contact_email",
    "opportunity_url", "related_opportunity_id", "related_report_id",
    "proposed_name", "proposed_url", "admin_note", "handled_by",
    "ip_hash", "user_agent", "created_at", "updated_at",
}


def _ensure_index(table: str, name: str, columns: list[str]) -> None:
    inspector = sa.inspect(op.get_bind())
    existing = {index["name"] for index in inspector.get_indexes(table)}
    if name not in existing:
        op.create_index(name, table, columns, unique=False)


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("submissions"):
        kind_enum = sa.Enum("FEEDBACK", "DISPUTE", "OPPORTUNITY", name="submissionkind")
        status_enum = sa.Enum("NEW", "READ", "ACTIONED", "REJECTED", name="submissionstatus")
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

    inspector = sa.inspect(op.get_bind())
    existing_columns = {column["name"] for column in inspector.get_columns("submissions")}
    missing_columns = _SUBMISSION_COLUMNS - existing_columns
    if missing_columns:
        raise RuntimeError(
            "The existing submissions table is not compatible with migration "
            f"{revision}; missing columns: {', '.join(sorted(missing_columns))}. "
            "No existing rows were removed. Back up the database and inspect its schema."
        )

    for name, columns in (
        ("ix_submissions_kind", ["kind"]),
        ("ix_submissions_status", ["status"]),
        ("ix_submissions_created_at", ["created_at"]),
        ("ix_submissions_ip_hash", ["ip_hash"]),
        ("ix_submissions_related_opportunity_id", ["related_opportunity_id"]),
        ("ix_submissions_related_report_id", ["related_report_id"]),
    ):
        _ensure_index("submissions", name, columns)


def downgrade() -> None:
    op.drop_table("submissions")
    sa.Enum(name="submissionkind").drop(op.get_bind(), checkfirst=True)
    sa.Enum(name="submissionstatus").drop(op.get_bind(), checkfirst=True)
