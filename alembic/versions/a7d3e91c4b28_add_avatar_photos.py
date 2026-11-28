"""Add avatar photo keys.

Revision ID: a7d3e91c4b28
Revises: e2c9b74f1a68
"""
from alembic import op
import sqlalchemy as sa

revision = "a7d3e91c4b28"
down_revision = "e2c9b74f1a68"
branch_labels = None
depends_on = None

_COLUMN = sa.Column("avatar_image_key", sa.String(length=200), nullable=True)


def upgrade() -> None:
    op.add_column("users", _COLUMN.copy())
    # Snapshot, exactly like display_name: a report must not grow a face that
    # did not belong to the account when it was filed.
    op.add_column("community_reports", _COLUMN.copy())


def downgrade() -> None:
    op.drop_column("community_reports", "avatar_image_key")
    op.drop_column("users", "avatar_image_key")
