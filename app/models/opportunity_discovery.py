"""Isolated, human-reviewed opportunity-discovery pilot tables.

The collector is deliberately limited to these tables. It has no foreign keys
into account, admin, or public-contribution data, and it never stores API
response bodies or agency contact fields.
"""
from datetime import datetime, timedelta
from typing import Any, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlmodel import Field, SQLModel

from app.models.types import TZ_DATETIME, utcnow


class OpportunityDiscoveryControl(SQLModel, table=True):
    __tablename__ = "opportunity_discovery_control"

    # A single row is inserted by the migration. All switches default to off.
    id: int = Field(default=1, primary_key=True)
    global_enabled: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, default=False, server_default=text("false")),
    )
    privacy_notice_confirmed: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, default=False, server_default=text("false")),
    )
    retention_policy_confirmed: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, default=False, server_default=text("false")),
    )
    audience_gate_confirmed: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, default=False, server_default=text("false")),
    )
    min_explicit_non_us_share: float = Field(
        default=0.20,
        sa_column=Column(Float, nullable=False, default=0.20, server_default=text("0.20")),
    )
    updated_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(TZ_DATETIME, nullable=False),
    )
    updated_by: Optional[str] = Field(default=None, sa_column=Column(String(100), nullable=True))


class OpportunityDiscoverySource(SQLModel, table=True):
    __tablename__ = "opportunity_discovery_sources"
    __table_args__ = (
        UniqueConstraint("source_key", name="uq_opportunity_discovery_sources_source_key"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    source_key: str = Field(sa_column=Column(String(40), nullable=False))
    name: str = Field(sa_column=Column(String(120), nullable=False))
    api_base_url: str = Field(sa_column=Column(String(255), nullable=False))
    terms_url: str = Field(sa_column=Column(String(500), nullable=False))
    docs_url: str = Field(sa_column=Column(String(500), nullable=False))
    enabled: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, default=False, server_default=text("false")),
    )
    terms_reviewed_at: Optional[datetime] = Field(
        default=None, sa_column=Column(TZ_DATETIME, nullable=True)
    )
    terms_reviewed_by: Optional[str] = Field(default=None, sa_column=Column(String(100), nullable=True))
    # The reset is a human acknowledgement; the collector only reads it.
    circuit_reset_at: Optional[datetime] = Field(
        default=None, sa_column=Column(TZ_DATETIME, nullable=True)
    )
    circuit_reset_by: Optional[str] = Field(default=None, sa_column=Column(String(100), nullable=True))
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(TZ_DATETIME, nullable=False),
    )
    updated_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(TZ_DATETIME, nullable=False),
    )


class OpportunityDiscoveryRun(SQLModel, table=True):
    __tablename__ = "opportunity_discovery_runs"
    __table_args__ = (
        Index(
            "uq_opportunity_discovery_one_active_run",
            text("(1)"),
            unique=True,
            postgresql_where=text("status IN ('queued', 'running')"),
            sqlite_where=text("status IN ('queued', 'running')"),
        ),
        Index("ix_opportunity_discovery_runs_source_requested", "source_id", "requested_at"),
        Index("ix_opportunity_discovery_runs_status_expires", "status", "expires_at"),
        CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed', 'cancelled', 'expired')",
            name="ck_opportunity_discovery_runs_status",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    source_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("opportunity_discovery_sources.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        )
    )
    status: str = Field(
        default="queued",
        sa_column=Column(String(24), nullable=False, default="queued", index=True),
    )
    requested_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(TZ_DATETIME, nullable=False),
    )
    requested_by: str = Field(sa_column=Column(String(100), nullable=False))
    expires_at: datetime = Field(
        default_factory=lambda: utcnow() + timedelta(hours=24),
        sa_column=Column(TZ_DATETIME, nullable=False),
    )
    started_at: Optional[datetime] = Field(default=None, sa_column=Column(TZ_DATETIME, nullable=True))
    finished_at: Optional[datetime] = Field(default=None, sa_column=Column(TZ_DATETIME, nullable=True))
    cursor_before: int = Field(default=0, sa_column=Column(Integer, nullable=False, default=0))
    cursor_after: Optional[int] = Field(default=None, sa_column=Column(Integer, nullable=True))
    requested_limit: int = Field(default=20, sa_column=Column(Integer, nullable=False, default=20))
    audience_review_override: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, default=False, server_default=text("false")),
    )
    parser_version: str = Field(default="grantsgov-v1", sa_column=Column(String(40), nullable=False))
    http_status: Optional[int] = Field(default=None, sa_column=Column(Integer, nullable=True))
    error_code: Optional[str] = Field(default=None, sa_column=Column(String(40), nullable=True))
    failure_streak: int = Field(default=0, sa_column=Column(Integer, nullable=False, default=0))
    counters: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSON, nullable=False, default=dict),
    )


class OpportunityDiscoveryCandidate(SQLModel, table=True):
    __tablename__ = "opportunity_discovery_candidates"
    __table_args__ = (
        UniqueConstraint(
            "source_id", "fingerprint", name="uq_opportunity_discovery_candidate_fingerprint"
        ),
        UniqueConstraint(
            "source_id", "source_record_id", name="uq_opportunity_discovery_candidate_source_record"
        ),
        Index("ix_opportunity_discovery_candidates_status_created", "status", "first_seen_at"),
        Index("ix_opportunity_discovery_candidates_linked_opportunity", "linked_opportunity_id"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    source_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("opportunity_discovery_sources.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        )
    )
    last_run_id: Optional[int] = Field(
        default=None,
        sa_column=Column(
            Integer,
            ForeignKey("opportunity_discovery_runs.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    # Public source IDs are kept only to build the official listing link and
    # request the next detail response. The keyed fingerprint is for dedupe.
    source_record_id: Optional[str] = Field(default=None, sa_column=Column(String(40), nullable=True))
    opportunity_number: Optional[str] = Field(default=None, sa_column=Column(String(100), nullable=True))
    fingerprint: str = Field(sa_column=Column(String(64), nullable=False, index=True))
    content_hash: str = Field(sa_column=Column(String(80), nullable=False))
    approved_content_hash: Optional[str] = Field(default=None, sa_column=Column(String(80), nullable=True))

    title: str = Field(sa_column=Column(String(300), nullable=False))
    agency_name: Optional[str] = Field(default=None, sa_column=Column(String(200), nullable=True))
    agency_code: Optional[str] = Field(default=None, sa_column=Column(String(40), nullable=True))
    source_url: str = Field(sa_column=Column(String(600), nullable=False))
    destination_url: str = Field(sa_column=Column(String(600), nullable=False))
    destination_host: str = Field(sa_column=Column(String(255), nullable=False))
    effective_host: str = Field(sa_column=Column(String(255), nullable=False))
    approved_destination_url: Optional[str] = Field(default=None, sa_column=Column(String(600), nullable=True))
    approved_destination_host: Optional[str] = Field(default=None, sa_column=Column(String(255), nullable=True))
    approved_effective_host: Optional[str] = Field(default=None, sa_column=Column(String(255), nullable=True))

    # Source wording is kept as plain text only after markup/contact checks.
    eligibility_text: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    applicant_types: list[dict[str, str]] = Field(
        default_factory=list,
        sa_column=Column(JSON, nullable=False, default=list),
    )
    is_explicit_non_us: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, default=False, server_default=text("false")),
    )
    is_individual_eligible: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, default=False, server_default=text("false")),
    )
    eligibility_route: Optional[str] = Field(default=None, sa_column=Column(String(32), nullable=True))

    # Grants.gov date-only/zone-unspecified values remain verbatim. The UTC
    # instant stays NULL unless a reliable source timezone is available.
    deadline_text: Optional[str] = Field(default=None, sa_column=Column(String(120), nullable=True))
    deadline_timezone: Optional[str] = Field(default=None, sa_column=Column(String(80), nullable=True))
    deadline_utc: Optional[datetime] = Field(default=None, sa_column=Column(TZ_DATETIME, nullable=True))
    source_updated_text: Optional[str] = Field(default=None, sa_column=Column(String(120), nullable=True))
    source_status: Optional[str] = Field(default=None, sa_column=Column(String(32), nullable=True))

    status: str = Field(
        default="pending",
        sa_column=Column(String(24), nullable=False, default="pending", index=True),
    )
    review_reason_code: Optional[str] = Field(default=None, sa_column=Column(String(40), nullable=True))
    reviewed_at: Optional[datetime] = Field(default=None, sa_column=Column(TZ_DATETIME, nullable=True))
    reviewed_by: Optional[str] = Field(default=None, sa_column=Column(String(100), nullable=True))
    linked_opportunity_id: Optional[int] = Field(default=None, sa_column=Column(Integer, nullable=True, index=True))
    first_seen_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(TZ_DATETIME, nullable=False),
    )
    last_checked_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(TZ_DATETIME, nullable=False),
    )


class OpportunityDiscoverySeenKey(SQLModel, table=True):
    """Minimal keyed history used for unique-source and audience-fit metrics."""

    __tablename__ = "opportunity_discovery_seen_keys"
    __table_args__ = (
        UniqueConstraint("source_id", "fingerprint", name="uq_opportunity_discovery_seen_fingerprint"),
        Index("ix_opportunity_discovery_seen_source_first", "source_id", "first_seen_at"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    source_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("opportunity_discovery_sources.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        )
    )
    last_run_id: Optional[int] = Field(
        default=None,
        sa_column=Column(
            Integer,
            ForeignKey("opportunity_discovery_runs.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        )
    )
    fingerprint: str = Field(sa_column=Column(String(64), nullable=False))
    is_explicit_non_us: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, default=False, server_default=text("false")),
    )
    is_individual_eligible: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, default=False, server_default=text("false")),
    )
    is_ambiguous: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, default=False, server_default=text("false")),
    )
    first_seen_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(TZ_DATETIME, nullable=False),
    )
    last_seen_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(TZ_DATETIME, nullable=False),
    )


class OpportunityDiscoveryCandidateEvent(SQLModel, table=True):
    """Append-only, minimized machine event log; never contains payload text."""

    __tablename__ = "opportunity_discovery_candidate_events"
    __table_args__ = (
        Index("ix_opportunity_discovery_candidate_events_candidate_time", "candidate_id", "created_at"),
        Index("ix_opportunity_discovery_candidate_events_run", "run_id"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    candidate_id: Optional[int] = Field(
        default=None,
        sa_column=Column(
            Integer,
            ForeignKey("opportunity_discovery_candidates.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        )
    )
    run_id: Optional[int] = Field(
        default=None,
        sa_column=Column(
            Integer,
            ForeignKey("opportunity_discovery_runs.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        )
    )
    event_type: str = Field(sa_column=Column(String(40), nullable=False))
    previous_status: Optional[str] = Field(default=None, sa_column=Column(String(24), nullable=True))
    new_status: Optional[str] = Field(default=None, sa_column=Column(String(24), nullable=True))
    previous_hash: Optional[str] = Field(default=None, sa_column=Column(String(80), nullable=True))
    new_hash: Optional[str] = Field(default=None, sa_column=Column(String(80), nullable=True))
    review_minutes: Optional[int] = Field(default=None, sa_column=Column(Integer, nullable=True))
    worthwhile_to_list: Optional[bool] = Field(default=None, sa_column=Column(Boolean, nullable=True))
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(TZ_DATETIME, nullable=False),
    )


__all__ = [
    "OpportunityDiscoveryControl",
    "OpportunityDiscoverySource",
    "OpportunityDiscoveryRun",
    "OpportunityDiscoveryCandidate",
    "OpportunityDiscoverySeenKey",
    "OpportunityDiscoveryCandidateEvent",
]
