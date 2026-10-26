"""Private, one-vote-per-account/report usefulness records."""
from datetime import datetime

from sqlalchemy import Column, ForeignKey, Index, Integer
from sqlmodel import Field, SQLModel

from app.models.types import TZ_DATETIME, utcnow


class CommunityReportVote(SQLModel, table=True):
    """A positive vote; the composite key makes duplicate adds impossible."""

    __tablename__ = "community_report_votes"
    __table_args__ = (
        Index("ix_community_report_votes_report_id", "report_id"),
    )

    user_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        )
    )
    report_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("community_reports.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        )
    )
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(TZ_DATETIME, nullable=False),
    )


class CommunityReportVoteSuppression(SQLModel, table=True):
    """Soft exclusion of one account's votes; audit details live separately."""

    __tablename__ = "community_report_vote_suppressions"

    user_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        )
    )
    suppressed_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(TZ_DATETIME, nullable=False),
    )
