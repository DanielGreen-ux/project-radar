from datetime import datetime, timezone
from typing import Optional, TYPE_CHECKING
from sqlmodel import SQLModel, Field, Relationship, Column
from sqlalchemy import Enum as SAEnum

from app.models.types import TZ_DATETIME, utcnow
from app.models.enums import ReportType, ReportModeration

if TYPE_CHECKING:
    from app.models.opportunity import Opportunity


class CommunityReport(SQLModel, table=True):
    __tablename__ = "community_reports"

    id: Optional[int] = Field(default=None, primary_key=True)
    opportunity_id: int = Field(foreign_key="opportunities.id", index=True)

    # Reserved for post-MVP user accounts
    user_id: Optional[int] = Field(default=None, index=True)

    # Optional public display name (for anonymous reports)
    display_name: Optional[str] = None

    report_type: ReportType = Field(
        sa_column=Column(SAEnum(ReportType), index=True),
    )
    body: str

    # Moderation
    moderation_state: ReportModeration = Field(
        default=ReportModeration.PENDING,
        sa_column=Column(SAEnum(ReportModeration), index=True),
    )
    moderator_note: Optional[str] = None

    # Anti-spam / trust signals
    ip_hash: Optional[str] = None    # Hashed, never the raw IP
    user_agent: Optional[str] = None

    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False, index=True))
    updated_at: datetime = Field(default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False))

    opportunity: Optional["Opportunity"] = Relationship(back_populates="reports")