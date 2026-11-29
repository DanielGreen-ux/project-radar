"""A reader's request for a human to look at a discussion post.

Deliberately the same shape as CommunityReportFlag: one row per account per
post, a short reason, optional detail, and review bookkeeping. A flag never
changes the post's moderation state and never hides it - it raises a hand, it
does not act. A nullable user link means an account can be deleted without
erasing the fact that someone objected.
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import Column, ForeignKey, Integer, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.models.types import TZ_DATETIME, utcnow


class DiscussionPostFlag(SQLModel, table=True):
    __tablename__ = "discussion_post_flags"
    __table_args__ = (
        UniqueConstraint(
            "post_id", "user_id", name="uq_discussion_post_flags_post_user"
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    post_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("discussion_posts.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    user_id: Optional[int] = Field(
        default=None,
        sa_column=Column(
            Integer,
            ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )

    # Short machine-readable reason, plus whatever the reader wanted to add.
    reason: str = Field(max_length=40)
    details: Optional[str] = Field(default=None, max_length=1000)

    ip_hash: Optional[str] = Field(default=None, max_length=128, index=True)
    user_agent: Optional[str] = Field(default=None, max_length=500)

    # Null while the report is waiting for a human.
    reviewed_at: Optional[datetime] = Field(
        default=None, sa_column=Column(TZ_DATETIME, nullable=True, index=True)
    )
    reviewed_by: Optional[str] = Field(default=None, max_length=100)
    review_note: Optional[str] = None

    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(TZ_DATETIME, nullable=False, index=True),
    )


# What a reader can pick. Keys are stored; the labels are shown.
FLAG_REASONS = {
    "scam": "Looks like a scam or a funnel",
    "false": "This is not true",
    "personal": "Names or targets a person",
    "spam": "Spam or advertising",
    "other": "Something else",
}
