"""Merge 2 heads into a single head.

Revision ID: f0a1b2c3d4e5
Revises: b8c9d0e1f2a3, e9c2a7b41d10

Written by alembic_merge. Two migrations grew from the same ancestor, so
`alembic upgrade head` could not choose an order. This revision has both as
parents and changes nothing itself: an empty upgrade, so the schema is
untouched and only the graph is repaired.
"""
from alembic import op
import sqlalchemy as sa


revision = "f0a1b2c3d4e5"
down_revision = ("b8c9d0e1f2a3", "e9c2a7b41d10")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
