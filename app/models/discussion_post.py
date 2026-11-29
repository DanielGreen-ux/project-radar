"""A question or update attached to one opportunity.

Separate from CommunityReport on purpose. A report says what happened to you; a
discussion asks or answers something about the listing. They share a moderation
vocabulary but not a lifetime, and folding them into one table would make every
query filter by kind.
"""
from datetime import datetime
from typing import Optional, TYPE_CHECKING

from sqlmodel import SQLModel, Field, Relationship, Column
from sqlalchemy import Enum as SAEnum, ForeignKey, Integer

from app.models.enums import DiscussionModeration
from app.models.types import TZ_DATETIME, utcnow

if TYPE_CHECKING:
    from app.models.opportunity import Opportunity


class DiscussionPost(SQLModel, table=True):
    __tablename__ = "discussion_posts"

    id: Optional[int] = Field(default=None, primary_key=True)
    opportunity_id: int = Field(foreign_key="opportunities.id", index=True)

    # Nullable so a post outlives its author's account.
    user_id: Optional[int] = Field(
        default=None,
        sa_column=Column(
            Integer,
            ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )

    # Public pseudonym copied from the account at submission time. Never read
    # from the request body, so nobody can post under someone else's name.
    display_name: Optional[str] = Field(default=None, max_length=40)

    body: str

    moderation_state: DiscussionModeration = Field(
        default=DiscussionModeration.PENDING,
        sa_column=Column(
            SAEnum(
                DiscussionModeration,
                # The type in Postgres was created from the VALUES
                # (pending/approved/...), but Enum binds NAMES by default
                # (PENDING/APPROVED). Without this every insert and every
                # filtered read fails with InvalidTextRepresentationError.
                values_callable=lambda enum_cls: [m.value for m in enum_cls],
            ),
            index=True,
        ),
    )
    moderator_note: Optional[str] = None

    ip_hash: Optional[str] = None    # Hashed, never the raw IP
    user_agent: Optional[str] = None

    created_at: datetime = Field(default_factory=utcnow,
                                 sa_column=Column(TZ_DATETIME, nullable=False, index=True))
    updated_at: datetime = Field(default_factory=utcnow,
                                 sa_column=Column(TZ_DATETIME, nullable=False))

    opportunity: Optional["Opportunity"] = Relationship(back_populates="discussion_posts")
