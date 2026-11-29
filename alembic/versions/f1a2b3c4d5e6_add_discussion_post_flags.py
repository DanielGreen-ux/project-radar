"""add discussion_post_flags

One row per account per post. A flag never changes the post's state; it is a
request for a human to look.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f1a2b3c4d5e6"
down_revision: Union[str, None] = "d7f1a4c92b30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "discussion_post_flags",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("post_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("reason", sa.String(length=40), nullable=False),
        sa.Column("details", sa.String(length=1000), nullable=True),
        sa.Column("ip_hash", sa.String(length=128), nullable=True),
        sa.Column("user_agent", sa.String(length=500), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewed_by", sa.String(length=100), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["post_id"], ["discussion_posts.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "post_id", "user_id", name="uq_discussion_post_flags_post_user"
        ),
    )
    op.create_index(
        "ix_discussion_post_flags_post_id", "discussion_post_flags", ["post_id"]
    )
    op.create_index(
        "ix_discussion_post_flags_user_id", "discussion_post_flags", ["user_id"]
    )
    op.create_index(
        "ix_discussion_post_flags_created_at", "discussion_post_flags", ["created_at"]
    )
    op.create_index(
        "ix_discussion_post_flags_reviewed_at",
        "discussion_post_flags",
        ["reviewed_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_discussion_post_flags_reviewed_at",
                  table_name="discussion_post_flags")
    op.drop_index("ix_discussion_post_flags_created_at",
                  table_name="discussion_post_flags")
    op.drop_index("ix_discussion_post_flags_user_id",
                  table_name="discussion_post_flags")
    op.drop_index("ix_discussion_post_flags_post_id",
                  table_name="discussion_post_flags")
    op.drop_table("discussion_post_flags")
