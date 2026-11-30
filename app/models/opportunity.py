from datetime import datetime, timezone
from typing import Optional, List, TYPE_CHECKING
from sqlmodel import SQLModel, Field, Relationship, Column
from sqlalchemy import Enum as SAEnum, Integer, ForeignKey

from app.models.types import TZ_DATETIME, utcnow
from app.models.enums import OpportunityStatus, VerificationStatus

if TYPE_CHECKING:
    from app.models.discussion_post import DiscussionPost
    from app.models.category import Category
    from app.models.risk_indicator import RiskIndicator
    from app.models.source import Source
    from app.models.community_report import CommunityReport
    from app.models.analysis_run import AnalysisRun


class Opportunity(SQLModel, table=True):
    __tablename__ = "opportunities"

    id: Optional[int] = Field(default=None, primary_key=True)

    # Core info
    name: str = Field(index=True)
    slug: str = Field(index=True, unique=True)
    description: str
    official_url: Optional[str] = None 
    how_it_works: Optional[str] = None
    icon_url: Optional[str] = None
    requirements: Optional[str] = None
    reward_info: Optional[str] = None

    # Classification
    category_id: Optional[int] = Field(
        default=None, foreign_key="categories.id", index=True
    )

    # Status & verification
    status: OpportunityStatus = Field(
        default=OpportunityStatus.NEEDS_VERIFICATION,
        sa_column=Column(SAEnum(OpportunityStatus), index=True),
    )
    verification_status: VerificationStatus = Field(
        default=VerificationStatus.UNVERIFIED,
        sa_column=Column(SAEnum(VerificationStatus), index=True),
    )

    # Risk summary (aggregated from RiskIndicator rows)
    risk_score: Optional[int] = Field(default=None, ge=0, le=10)
    risk_level: Optional[str] = Field(default=None)

    # Metadata
    requires_deposit: bool = Field(default=False)
    requires_kyc: Optional[bool] = Field(default=None)
    is_free: bool = Field(default=True)

    # Timestamps
    date_discovered: datetime = Field(default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False))
    last_checked_at: Optional[datetime] = Field(default=None, sa_column=Column(TZ_DATETIME, nullable=True))
    # When an admin last set verification_status to verified/partially_verified.
    # Cleared if the record is moved back to unverified/disputed.
    verified_at: Optional[datetime] = Field(default=None, sa_column=Column(TZ_DATETIME, nullable=True))
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False))
    updated_at: datetime = Field(default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False))

    # The account that published this listing, when there is one. Carried from
    # the source submission. SET NULL rather than CASCADE: deleting an account
    # must not delete the listings other people are relying on.
    created_by_user_id: Optional[int] = Field(
        default=None,
        sa_column=Column(
            Integer,
            ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )

    # Relationships
    category: Optional["Category"] = Relationship(back_populates="opportunities")
    risk_indicators: List["RiskIndicator"] = Relationship(
        back_populates="opportunity",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )
    sources: List["Source"] = Relationship(
        back_populates="opportunity",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )
    reports: List["CommunityReport"] = Relationship(
        back_populates="opportunity",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )
    discussion_posts: List["DiscussionPost"] = Relationship(
        back_populates="opportunity",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )
    analysis_runs: List["AnalysisRun"] = Relationship(
        back_populates="opportunity",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )