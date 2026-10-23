from datetime import datetime, timezone
from typing import Optional, TYPE_CHECKING
from sqlmodel import SQLModel, Field, Relationship, Column
from sqlalchemy import Enum as SAEnum

from app.models.types import TZ_DATETIME, utcnow
from app.models.enums import SourceType

if TYPE_CHECKING:
    from app.models.opportunity import Opportunity
    from app.models.analysis_run import AnalysisRun


class Source(SQLModel, table=True):
    __tablename__ = "sources"

    id: Optional[int] = Field(default=None, primary_key=True)

    # Can attach to an opportunity AND/OR an analysis run
    opportunity_id: Optional[int] = Field(
        default=None, foreign_key="opportunities.id", index=True
    )
    analysis_run_id: Optional[int] = Field(
        default=None, foreign_key="analysis_runs.id", index=True
    )

    source_type: SourceType = Field(
        default=SourceType.COMMUNITY,
        sa_column=Column(SAEnum(SourceType)),
    )
    url: Optional[str] = None
    title: Optional[str] = None
    notes: Optional[str] = None

    # Trust metadata
    is_verified: bool = Field(default=False)
    last_checked_at: Optional[datetime] = Field(default=None, sa_column=Column(TZ_DATETIME, nullable=True))
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False))

    opportunity: Optional["Opportunity"] = Relationship(back_populates="sources")
    analysis_run: Optional["AnalysisRun"] = Relationship(back_populates="sources")