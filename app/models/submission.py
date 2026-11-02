from datetime import datetime
from enum import Enum
from typing import Optional

from sqlmodel import SQLModel, Field, Column
from sqlalchemy import Enum as SAEnum, ForeignKey, Integer

from app.models.types import TZ_DATETIME, utcnow


class SubmissionKind(str, Enum):
    """What the person is sending. One table, three routes in."""

    FEEDBACK = "feedback"        # something is broken, confusing, or missing
    DISPUTE = "dispute"          # a listing or a community report is wrong
    OPPORTUNITY = "opportunity"  # a new opportunity to consider listing


class SubmissionStatus(str, Enum):
    NEW = "new"
    READ = "read"
    ACTIONED = "actioned"
    REJECTED = "rejected"


class Submission(SQLModel, table=True):
    """
    Anything the public sends through the feedback form.

    Deliberately one table rather than three: the reading workflow is the same
    for all of them (open the console, read, decide, note why), and splitting
    would triple the admin surface for no gain. The optional fields carry the
    type-specific extras.
    """

    __tablename__ = "submissions"

    id: Optional[int] = Field(default=None, primary_key=True)
    # Nullable for historical rows, anonymous correction requests, and public-only
    # opportunity suggestions submitted without an ordinary account.
    user_id: Optional[int] = Field(
        default=None,
        sa_column=Column(
            Integer,
            ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )

    kind: SubmissionKind = Field(
        default=SubmissionKind.FEEDBACK,
        sa_column=Column(SAEnum(SubmissionKind), nullable=False, index=True),
    )
    status: SubmissionStatus = Field(
        default=SubmissionStatus.NEW,
        sa_column=Column(SAEnum(SubmissionStatus), nullable=False, index=True),
    )

    # What they wrote
    subject: Optional[str] = Field(default=None, max_length=200)
    body: str
    contact_email: Optional[str] = Field(default=None, max_length=200)

    # Disputes: which listing or report is in question
    opportunity_url: Optional[str] = Field(default=None, max_length=500)
    related_opportunity_id: Optional[int] = Field(
        default=None, foreign_key="opportunities.id", index=True
    )
    related_report_id: Optional[int] = Field(default=None, index=True)

    # Opportunities: what it is called, where it lives
    proposed_name: Optional[str] = Field(default=None, max_length=200)
    proposed_url: Optional[str] = Field(default=None, max_length=500)

    # Review trail. The note is the point: six months later the reason for a
    # decision is worth more than the decision.
    admin_note: Optional[str] = None
    handled_by: Optional[str] = Field(default=None, max_length=100)

    # Anti-spam, same approach as community reports: never a raw address
    ip_hash: Optional[str] = Field(default=None, index=True)
    user_agent: Optional[str] = Field(default=None, max_length=500)

    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(TZ_DATETIME, nullable=False, index=True),
    )
    updated_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(TZ_DATETIME, nullable=False),
    )
