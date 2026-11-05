"""add submission attachments

Revision ID: 9f2c7a41d6b3
Revises: __SET_ME__
Create Date: 2026-11-05 12:00:00

One row per image a member of the public attached to a submission. The bytes
live in object storage; this table holds the key and the review state.

``down_revision`` was a placeholder, now set to the branch head. This file was written against
a snapshot that did not include every migration in the staging branch, so the
parent is filled in on the machine that owns the branch:

    python -m scripts.set_attachment_migration_parent

That command reads the local alembic history (files only, no database) and
rewrites the line below to the current head.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


revision: str = "9f2c7a41d6b3"
down_revision: Union[str, None] = "c3e4a91f7b62"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TABLE = "submission_attachments"

_EXPECTED_COLUMNS = {
    "id",
    "submission_id",
    "object_key",
    "mime",
    "byte_size",
    "width",
    "height",
    "sha256",
    "status",
    "review_note",
    "reviewed_by",
    "reviewed_at",
    "created_at",
}


def _ensure_index(table: str, name: str, columns: list[str], unique: bool = False) -> None:
    inspector = sa.inspect(op.get_bind())
    existing = {index["name"] for index in inspector.get_indexes(table)}
    if name not in existing:
        op.create_index(name, table, columns, unique=unique)


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())

    if not inspector.has_table(_TABLE):
        status_enum = sa.Enum("PENDING", "APPROVED", "REJECTED", name="attachmentstatus")
        op.create_table(
            _TABLE,
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("submission_id", sa.Integer(), nullable=False),
            sa.Column("object_key", sqlmodel.sql.sqltypes.AutoString(length=200), nullable=False),
            sa.Column("mime", sqlmodel.sql.sqltypes.AutoString(length=60), nullable=False),
            sa.Column("byte_size", sa.Integer(), nullable=False),
            sa.Column("width", sa.Integer(), nullable=False),
            sa.Column("height", sa.Integer(), nullable=False),
            sa.Column("sha256", sqlmodel.sql.sqltypes.AutoString(length=64), nullable=False),
            sa.Column("status", status_enum, nullable=False),
            sa.Column("review_note", sqlmodel.sql.sqltypes.AutoString(length=500), nullable=True),
            sa.Column("reviewed_by", sqlmodel.sql.sqltypes.AutoString(length=100), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["submission_id"], ["submissions.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )

    inspector = sa.inspect(op.get_bind())
    existing_columns = {column["name"] for column in inspector.get_columns(_TABLE)}
    missing_columns = _EXPECTED_COLUMNS - existing_columns
    if missing_columns:
        raise RuntimeError(
            f"The existing {_TABLE} table is not compatible with migration {revision}; "
            f"missing columns: {', '.join(sorted(missing_columns))}. "
            "No existing rows were removed. Back up the database and inspect its schema."
        )

    _ensure_index(_TABLE, f"ix_{_TABLE}_submission_id", ["submission_id"])
    _ensure_index(_TABLE, f"ix_{_TABLE}_status", ["status"])
    _ensure_index(_TABLE, f"ix_{_TABLE}_created_at", ["created_at"])
    _ensure_index(_TABLE, f"ix_{_TABLE}_sha256", ["sha256"])
    _ensure_index(_TABLE, f"ix_{_TABLE}_object_key", ["object_key"], unique=True)


def downgrade() -> None:
    op.drop_table(_TABLE)
    sa.Enum(name="attachmentstatus").drop(op.get_bind(), checkfirst=True)
