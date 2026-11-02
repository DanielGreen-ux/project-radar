from datetime import datetime, timezone
from typing import Optional
from sqlmodel import SQLModel, Field, Column
from sqlalchemy import ForeignKey, Integer, Text
from app.models.types import TZ_DATETIME, utcnow


class ToolSuggestion(SQLModel, table=True):
    """
    A user-submitted suggestion for a new tool.

Review status values managed by the admin queue:
        pending, under_review, planned, in_dev, added, declined
    """
    __tablename__ = "tool_suggestions"

    id: Optional[int] = Field(default=None, primary_key=True)
    # Anonymous submissions are allowed while accounts are disabled; account deletion also sets this to NULL.
    user_id: Optional[int] = Field(
        default=None,
        sa_column=Column(
            Integer,
            ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )

    tool_name: Optional[str] = Field(default=None, max_length=100)
    category: str = Field(default="other", max_length=40)
    description: str
    reason: Optional[str] = None
    reference_url: Optional[str] = Field(default=None, max_length=500)
    email: Optional[str] = Field(default=None, max_length=200)

    status: str = Field(default="pending", max_length=40, index=True)
    # Latest editable internal note and reviewer metadata; never exposed publicly.
    admin_note: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    handled_by: Optional[str] = Field(default=None, max_length=100)
    updated_at: Optional[datetime] = Field(default=None, sa_column=Column(TZ_DATETIME, nullable=True))

    ip_hash: Optional[str] = Field(default=None, index=True)
    user_agent: Optional[str] = Field(default=None, max_length=500)

    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False, index=True))