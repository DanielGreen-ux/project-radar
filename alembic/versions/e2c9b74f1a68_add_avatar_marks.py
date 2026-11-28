"""Add built-in avatar marks.

Both columns are nullable with no default: NULL means "not chosen", which keeps
rendering the initial exactly as before. No backfill, no data migration.

Revision ID: e2c9b74f1a68
Revises: d8f1a52c7e30
Create Date: 2026-11-28 12:27:42
"""
from alembic import op
import sqlalchemy as sa

revision = "e2c9b74f1a68"
down_revision = "d8f1a52c7e30"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("avatar_mark", sa.Integer(), nullable=True))
    op.add_column("users", sa.Column("avatar_colour", sa.Integer(), nullable=True))
    op.add_column("community_reports", sa.Column("avatar_mark", sa.Integer(), nullable=True))
    op.add_column("community_reports", sa.Column("avatar_colour", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("community_reports", "avatar_colour")
    op.drop_column("community_reports", "avatar_mark")
    op.drop_column("users", "avatar_colour")
    op.drop_column("users", "avatar_mark")
