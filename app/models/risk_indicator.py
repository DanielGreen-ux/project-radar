from datetime import datetime, timezone
from typing import Optional, TYPE_CHECKING
from sqlmodel import SQLModel, Field, Relationship, Column
from sqlalchemy import Enum as SAEnum

from app.models.types import TZ_DATETIME, utcnow
from app.models.enums import RiskSeverity, SourceType

if TYPE_CHECKING:
    from app.models.opportunity import Opportunity


class RiskIndicator(SQLModel, table=True):
    __tablename__ = "risk_indicators"

    id: Optional[int] = Field(default=None, primary_key=True)
    opportunity_id: int = Field(foreign_key="opportunities.id", index=True)

    # Short machine key, e.g. "recent_domain", "aggressive_deposit"
    code: str = Field(index=True)
    label: str                       # Human-readable, e.g. "Recently registered domain"
    detail: Optional[str] = None     # Evidence: "Domain registered 12 days ago"

    severity: RiskSeverity = Field(
        default=RiskSeverity.MEDIUM,
        sa_column=Column(SAEnum(RiskSeverity)),
    )
    source: SourceType = Field(
        default=SourceType.AUTOMATED,
        sa_column=Column(SAEnum(SourceType)),
    )

    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False))

    opportunity: Optional["Opportunity"] = Relationship(back_populates="risk_indicators")