from datetime import datetime, timezone
from typing import Optional
from sqlmodel import SQLModel, Field, Column
from sqlalchemy import ForeignKey, Integer
from app.models.types import TZ_DATETIME, utcnow


class ToolSuggestion(SQLModel, table=True):
    """
    A user-submitted suggestion for a new tool.

    Statuses (managed in Phase 14):
        pending -> under_review -> planned -> in_dev -> added
                                                 -> declined
    """
    __tablename__ = "tool_suggestions"

    id: Optional[int] = Field(default=None, primary_key=True)
    # Nullable for existing rows; new suggestions are tied to the signed-in author.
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

    ip_hash: Optional[str] = Field(default=None, index=True)
    user_agent: Optional[str] = Field(default=None, max_length=500)

    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False, index=True))