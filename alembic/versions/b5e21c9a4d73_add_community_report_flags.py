"""add signed-in community report flags

Revision ID: b5e21c9a4d73
Revises: a7d042ce9c51
Create Date: 2026-10-25

Flags are separate review requests. They do not change report moderation state
or public visibility. A downgrade is intentionally refused so a rollback cannot
discard moderation requests or their audit trail.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


revision: str = "b5e21c9a4d73"
down_revision: Union[str, None] = "a7d042ce9c51"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TABLE = "community_report_flags"
_EXPECTED_COLUMNS = {
    "id", "report_id", "user_id", "reason", "details", "ip_hash",
    "user_agent", "reviewed_at", "reviewed_by", "review_note", "created_at",
}


def _ensure_index(name: str, columns: list[str]) -> None:
    inspector = sa.inspect(op.get_bind())
    existing = {index["name"] for index in inspector.get_indexes(_TABLE)}
    if name not in existing:
        op.create_index(name, _TABLE, columns, unique=False)


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(_TABLE):
        op.create_table(
            _TABLE,
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("report_id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=True),
            sa.Column("reason", sqlmodel.sql.sqltypes.AutoString(length=40), nullable=False),
            sa.Column("details", sqlmodel.sql.sqltypes.AutoString(length=1000), nullable=True),
            sa.Column("ip_hash", sqlmodel.sql.sqltypes.AutoString(length=128), nullable=True),
            sa.Column("user_agent", sqlmodel.sql.sqltypes.AutoString(length=500), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("reviewed_by", sqlmodel.sql.sqltypes.AutoString(length=100), nullable=True),
            sa.Column("review_note", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["report_id"], ["community_reports.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("report_id", "user_id", name="uq_community_report_flags_report_user"),
        )

    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns(_TABLE)}
    missing = _EXPECTED_COLUMNS - columns
    if missing:
        raise RuntimeError(
            f"Existing {_TABLE} table is incomplete; missing columns: "
            f"{', '.join(sorted(missing))}. No rows were removed. Back up and inspect the database."
        )

    for name, columns in (
        ("ix_community_report_flags_report_id", ["report_id"]),
        ("ix_community_report_flags_user_id", ["user_id"]),
        ("ix_community_report_flags_ip_hash", ["ip_hash"]),
        ("ix_community_report_flags_reviewed_at", ["reviewed_at"]),
        ("ix_community_report_flags_created_at", ["created_at"]),
    ):
        _ensure_index(name, columns)


def downgrade() -> None:
    raise RuntimeError(
        "Refusing to drop community report flags because that would erase "
        "review requests. Back up and explicitly preserve/export the table before rollback."
    )
