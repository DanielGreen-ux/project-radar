"""Add saved_opportunities

Revision ID: d4e7c21b9a05
Revises: b1c7a4e9d503
Create Date: 2026-11-25

A saved opportunity is a (user, listing) pair. The unique constraint is the
point: the route can be tapped twice on a slow connection, and the database is
the only place that can stop two rows being written.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d4e7c21b9a05"
down_revision = "b1c7a4e9d503"
branch_labels = None
depends_on = None

_TABLE = "saved_opportunities"


def _has_table(name: str) -> bool:
    inspector = sa.inspect(op.get_bind())
    return name in inspector.get_table_names()


def upgrade() -> None:
    if _has_table(_TABLE):
        # Somebody created it by hand. Leave their data alone.
        return

    op.create_table(
        _TABLE,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("opportunity_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["opportunity_id"], ["opportunities.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "opportunity_id", name="uq_saved_user_opportunity"),
    )
    op.create_index("ix_saved_opportunities_user_id", _TABLE, ["user_id"])
    op.create_index("ix_saved_opportunities_opportunity_id", _TABLE, ["opportunity_id"])
    op.create_index("ix_saved_opportunities_created_at", _TABLE, ["created_at"])


def downgrade() -> None:
    if not _has_table(_TABLE):
        return
    op.drop_index("ix_saved_opportunities_created_at", table_name=_TABLE)
    op.drop_index("ix_saved_opportunities_opportunity_id", table_name=_TABLE)
    op.drop_index("ix_saved_opportunities_user_id", table_name=_TABLE)
    op.drop_table(_TABLE)
