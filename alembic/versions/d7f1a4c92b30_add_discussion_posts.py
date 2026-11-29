"""Add discussion posts.

Revision ID: d7f1a4c92b30
Revises: a7d3e91c4b28
"""
from alembic import op
import sqlalchemy as sa


revision = "d7f1a4c92b30"
down_revision = "a7d3e91c4b28"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "discussion_posts",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("opportunity_id", sa.Integer(),
                  sa.ForeignKey("opportunities.id"), nullable=False),
        # Inline, not op.create_foreign_key: that call is unsupported on SQLite
        # and would leave the migration half-applied after the table exists.
        sa.Column("user_id", sa.Integer(),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("display_name", sa.String(length=40), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("moderation_state",
                  sa.Enum("pending", "approved", "rejected", "removed",
                          name="discussionmoderation"),
                  nullable=False),
        sa.Column("moderator_note", sa.Text(), nullable=True),
        sa.Column("ip_hash", sa.String(), nullable=True),
        sa.Column("user_agent", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_discussion_posts_opportunity_id", "discussion_posts", ["opportunity_id"])
    op.create_index("ix_discussion_posts_user_id", "discussion_posts", ["user_id"])
    op.create_index("ix_discussion_posts_moderation_state", "discussion_posts", ["moderation_state"])
    op.create_index("ix_discussion_posts_created_at", "discussion_posts", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_discussion_posts_created_at", table_name="discussion_posts")
    op.drop_index("ix_discussion_posts_moderation_state", table_name="discussion_posts")
    op.drop_index("ix_discussion_posts_user_id", table_name="discussion_posts")
    op.drop_index("ix_discussion_posts_opportunity_id", table_name="discussion_posts")
    op.drop_table("discussion_posts")
    sa.Enum(name="discussionmoderation").drop(op.get_bind(), checkfirst=True)
