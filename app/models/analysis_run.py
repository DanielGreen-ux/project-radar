from datetime import datetime, timezone
from typing import Optional, List, TYPE_CHECKING
from sqlmodel import SQLModel, Field, Column, Relationship

from app.models.types import TZ_DATETIME, utcnow
from app.models.enums import RiskLevel

if TYPE_CHECKING:
    from app.models.opportunity import Opportunity
    from app.models.source import Source


class AnalysisRun(SQLModel, table=True):
    """
    Logs every URL/opportunity analysis. Feeds 'Last checked' timestamps
    and provides historical audit trail.
    """
    __tablename__ = "analysis_runs"

    id: Optional[int] = Field(default=None, primary_key=True)
    opportunity_id: Optional[int] = Field(
        default=None, foreign_key="opportunities.id", index=True
    )

    target_url: str = Field(index=True)

    # Raw results (JSON-encoded string for MVP; upgrade to JSON column later)
    https_available: Optional[bool] = None
    redirect_chain: Optional[str] = None       # JSON list as text
    domain_age_days: Optional[int] = None
    registrar: Optional[str] = None
    hosting_country: Optional[str] = None
    page_title: Optional[str] = None
    page_description: Optional[str] = None
    raw_signals: Optional[str] = None          # JSON blob of all detected signals

    # Aggregate
    risk_score: Optional[int] = Field(default=None, ge=0, le=10)
    risk_level: Optional[RiskLevel] = Field(default=None)
    indicators_count: int = Field(default=0)

    # Meta
    duration_ms: Optional[int] = None
    error: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False, index=True))

    opportunity: Optional["Opportunity"] = Relationship(back_populates="analysis_runs")
    sources: List["Source"] = Relationship(back_populates="analysis_run")