from datetime import datetime
from typing import Optional

from sqlalchemy import Column, Index, Text
from sqlmodel import Field, SQLModel

from app.models.types import TZ_DATETIME, utcnow


class ModerationAuditEvent(SQLModel, table=True):
    """Append-only snapshot of a moderation status transition.

    `subject_type` + `subject_id` identify a community report today and allow a
    platform-correction request to use the same audit stream later. There is no
    subject foreign key so the log survives deletion of a primary record under
    an approved retention/privacy process. The application exposes events
    read-only; status changes and their events share one transaction.
    """

    __tablename__ = "moderation_audit_events"
    __table_args__ = (
        Index(
            "ix_moderation_audit_events_subject_time",
            "subject_type",
            "subject_id",
            "created_at",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    subject_type: str = Field(max_length=40)
    subject_id: int
    previous_status: Optional[str] = Field(default=None, max_length=32)
    new_status: str = Field(max_length=32)
    reason: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    actor: str = Field(sa_column=Column(Text, nullable=False))
    subject_text_snapshot: str = Field(sa_column=Column(Text, nullable=False))
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(TZ_DATETIME, nullable=False),
    )
