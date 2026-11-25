"""Opportunities a visitor has kept for later.

One row per (user, opportunity). A unique constraint rather than a check in the
route: two taps on a slow connection must not produce two rows.
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import Column, ForeignKey, Integer, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.models.types import TZ_DATETIME, utcnow


class SavedOpportunity(SQLModel, table=True):
    __tablename__ = "saved_opportunities"
    __table_args__ = (
        UniqueConstraint("user_id", "opportunity_id", name="uq_saved_user_opportunity"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)

    # Cascade on delete: removing an account should not leave orphans behind.
    user_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    opportunity_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("opportunities.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )

    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(TZ_DATETIME, nullable=False, index=True),
    )
