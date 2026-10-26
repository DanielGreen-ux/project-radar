from datetime import datetime
from typing import Optional

from sqlalchemy import Column, ForeignKey, Integer, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.models.types import TZ_DATETIME, utcnow


class CommunityReportFlag(SQLModel, table=True):
    """A signed-in account's request for human review of a public report.

    Creating a flag never changes the linked report's moderation state or
    public visibility. A nullable user link supports account deletion without
    erasing the flag or its append-only audit history.
    """

    __tablename__ = "community_report_flags"
    __table_args__ = (
        UniqueConstraint(
            "report_id", "user_id", name="uq_community_report_flags_report_user"
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    report_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("community_reports.id", ondelete="CASCADE"),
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

    reason: str = Field(max_length=40)
    details: Optional[str] = Field(default=None, max_length=1000)
    ip_hash: Optional[str] = Field(default=None, max_length=128, index=True)
    user_agent: Optional[str] = Field(default=None, max_length=500)

    # Null while the request is waiting for a human reviewer.
    reviewed_at: Optional[datetime] = Field(
        default=None, sa_column=Column(TZ_DATETIME, nullable=True, index=True)
    )
    reviewed_by: Optional[str] = Field(default=None, max_length=100)
    review_note: Optional[str] = None
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(TZ_DATETIME, nullable=False, index=True),
    )
