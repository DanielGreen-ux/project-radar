"""Images attached to a public submission, pending human review.

Kept in its own table rather than a column on ``Submission`` so that a
submission can carry more than one image later without another migration, and so
that the review state of each image is explicit.

Nothing here is public. An attachment becomes readable at ``/media/{id}`` only
when an admin sets ``status`` to ``APPROVED``; the storage object itself is
private in both backends.
"""

from datetime import datetime
from enum import Enum
from typing import Optional

from sqlalchemy import Enum as SAEnum, ForeignKey, Integer
from sqlmodel import Column, Field, SQLModel

from app.models.types import TZ_DATETIME, utcnow


class AttachmentStatus(str, Enum):
    PENDING = "pending"    # uploaded, waiting for a human
    APPROVED = "approved"  # reviewed and allowed to be shown publicly
    REJECTED = "rejected"  # reviewed and refused; the stored object is deleted


class SubmissionAttachment(SQLModel, table=True):
    __tablename__ = "submission_attachments"

    id: Optional[int] = Field(default=None, primary_key=True)

    submission_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("submissions.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
    )

    # Storage key, never a public URL: the location can change without touching
    # this row, and a pending image cannot be reached by guessing a URL.
    object_key: str = Field(index=True, unique=True, max_length=200)

    mime: str = Field(default="image/webp", max_length=60)
    byte_size: int = Field(default=0)
    width: int = Field(default=0)
    height: int = Field(default=0)
    # Hash of the stored (re-encoded) bytes: dedupe and abuse tracing.
    sha256: str = Field(default="", index=True, max_length=64)

    status: AttachmentStatus = Field(
        default=AttachmentStatus.PENDING,
        sa_column=Column(SAEnum(AttachmentStatus), nullable=False, index=True),
    )

    review_note: Optional[str] = Field(default=None, max_length=500)
    reviewed_by: Optional[str] = Field(default=None, max_length=100)
    reviewed_at: Optional[datetime] = Field(default=None, sa_column=Column(TZ_DATETIME, nullable=True))

    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(TZ_DATETIME, nullable=False, index=True),
    )
