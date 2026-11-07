"""Source-agnostic private staging rows for generic opportunity intake.

This model is deliberately separate from the Grants.gov discovery pilot. It is
not a fetcher: an authorized, default-off adapter may pass only normalized data
to the staging service. Linked Opportunity drafts remain private until an
administrator explicitly approves them.
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlmodel import Field, SQLModel

from app.models.types import TZ_DATETIME, utcnow


class OpportunityIntakeCandidate(SQLModel, table=True):
    __tablename__ = "opportunity_intake_candidates"
    __table_args__ = (
        UniqueConstraint(
            "source_id", "fingerprint", name="uq_opportunity_intake_source_fingerprint"
        ),
        UniqueConstraint(
            "source_id", "source_record_id", name="uq_opportunity_intake_source_record"
        ),
        UniqueConstraint(
            "linked_opportunity_id", name="uq_opportunity_intake_linked_opportunity"
        ),
        Index("ix_opportunity_intake_status_first_seen", "status", "first_seen_at"),
        Index("ix_opportunity_intake_candidates_linked_opportunity_id", "linked_opportunity_id"),
        CheckConstraint(
            "source_status_state IN ('open', 'closed', 'unknown')",
            name="ck_opportunity_intake_source_status_state",
        ),
        CheckConstraint(
            "status IN ('queued', 'draft_created', 'draft_needs_review', 'needs_re_review', "
            "'listed', 'rejected', 'duplicate', 'stale', 'expired')",
            name="ck_opportunity_intake_candidate_status",
        ),
        CheckConstraint(
            "eligibility_scope IN ('explicit_nigeria', 'nigeria_state_limited', "
            "'general_international', 'unknown')",
            name="ck_opportunity_intake_eligibility_scope",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)

    # Snapshot the authorization evidence on each candidate so later source
    # configuration edits do not rewrite the history of how it was staged.
    source_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("opportunity_intake_sources.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        )
    )
    source_key: str = Field(sa_column=Column(String(80), nullable=False))
    source_name: str = Field(sa_column=Column(String(200), nullable=False))
    permission_reference: str = Field(sa_column=Column(String(500), nullable=False))
    terms_reviewed_at: datetime = Field(sa_column=Column(TZ_DATETIME, nullable=False))
    terms_reviewed_by: str = Field(sa_column=Column(String(100), nullable=False))

    # Source identity and deduplication. Raw response bodies are never stored.
    source_record_id: Optional[str] = Field(
        default=None, sa_column=Column(String(255), nullable=True)
    )
    fingerprint: str = Field(sa_column=Column(String(80), nullable=False))
    content_hash: str = Field(sa_column=Column(String(80), nullable=False))
    approved_content_hash: Optional[str] = Field(
        default=None, sa_column=Column(String(80), nullable=True)
    )
    approved_destination_url: Optional[str] = Field(
        default=None, sa_column=Column(String(1000), nullable=True)
    )

    # Normalized allowlisted text and proposed classification.
    title: str = Field(sa_column=Column(String(300), nullable=False))
    description: str = Field(sa_column=Column(Text, nullable=False))
    how_it_works: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    requirements: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    reward_info: Optional[str] = Field(default=None, sa_column=Column(String(60), nullable=True))
    category_id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("categories.id", ondelete="SET NULL"), nullable=True),
    )

    # Exact reviewed source and application links. The staging service permits
    # public HTTPS URLs only and rejects local/private destinations.
    source_url: str = Field(sa_column=Column(String(1000), nullable=False))
    destination_url: str = Field(sa_column=Column(String(1000), nullable=False))
    eligibility_text: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    eligibility_scope: str = Field(
        default="unknown",
        sa_column=Column(String(40), nullable=False, default="unknown", server_default="unknown"),
    )
    deadline_text: Optional[str] = Field(default=None, sa_column=Column(String(120), nullable=True))
    deadline_timezone: Optional[str] = Field(default=None, sa_column=Column(String(80), nullable=True))
    source_status: Optional[str] = Field(default=None, sa_column=Column(String(40), nullable=True))
    source_status_state: str = Field(
        default="unknown",
        sa_column=Column(String(12), nullable=False, default="unknown", server_default="unknown"),
    )
    # Once a source closure has withdrawn a previously approved listing, a
    # later open fetch does not republish it. Explicit admin approval clears it.
    source_closed_at: Optional[datetime] = Field(
        default=None, sa_column=Column(TZ_DATETIME, nullable=True)
    )
    is_free: Optional[bool] = Field(default=None, sa_column=Column(Boolean, nullable=True))
    requires_deposit: Optional[bool] = Field(default=None, sa_column=Column(Boolean, nullable=True))
    requires_kyc: Optional[bool] = Field(default=None, sa_column=Column(Boolean, nullable=True))

    # A linked Opportunity is created only when core fields validate. It is
    # hidden by the shared public-visibility predicate until explicit approval.
    linked_opportunity_id: Optional[int] = Field(
        default=None,
        sa_column=Column(
            Integer,
            ForeignKey("opportunities.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    status: str = Field(
        default="queued",
        sa_column=Column(String(32), nullable=False, default="queued", server_default="queued"),
    )
    public_approved_at: Optional[datetime] = Field(
        default=None, sa_column=Column(TZ_DATETIME, nullable=True)
    )
    first_seen_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False)
    )
    last_checked_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False)
    )
    reviewed_at: Optional[datetime] = Field(default=None, sa_column=Column(TZ_DATETIME, nullable=True))
    reviewed_by: Optional[str] = Field(default=None, sa_column=Column(String(100), nullable=True))
    review_reason_code: Optional[str] = Field(default=None, sa_column=Column(String(80), nullable=True))
    review_reason: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    duplicate_of_candidate_id: Optional[int] = Field(
        default=None,
        sa_column=Column(
            Integer,
            ForeignKey("opportunity_intake_candidates.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    created_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False)
    )
    updated_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False)
    )
