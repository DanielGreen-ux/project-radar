"""One row per notification delivered to an account.

The subscription table (`notification_alerts`) answers "who asked to be told
about this publisher". This table is the inbox itself: one row per person who
should see one notification. Rows are written once, at the human publication
action, never at import time.

Public-visibility rule: rows that reference an opportunity are only ever shown
to the user when that opportunity is currently public. The query in
app/services/notification_inbox.py enforces this at read time, so an alert can
never name a listing that is no longer public. Nothing here stores listing
titles, so there is no copied text to leak later.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import Integer, ForeignKey
from sqlmodel import Column, Field, SQLModel

from app.models.types import TZ_DATETIME, utcnow

NOTIFICATION_KINDS = ("yours", "publisher", "community")


class Notification(SQLModel, table=True):
    __tablename__ = "notifications"

    id: Optional[int] = Field(default=None, primary_key=True)
    recipient_id: int = Field(foreign_key="users.id", index=True, nullable=False)
    kind: str = Field(max_length=20, index=True)  # yours | publisher | community

    # The publisher behind a "publisher" alert (the account whose listing went
    # out). Kept for display ("Name published ..."). Nullable in case the
    # publisher's account is later deleted (SET NULL).
    actor_id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )

    # The listing this is about, when any. SET NULL so deleting a listing does
    # not delete the history that someone was notified.
    opportunity_id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("opportunities.id", ondelete="SET NULL"), nullable=True, index=True),
    )

    # The community report whose resolution produced a "community" alert.
    report_id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("community_reports.id", ondelete="SET NULL"), nullable=True),
    )

    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(TZ_DATETIME, nullable=False, index=True),
    )
    read_at: Optional[datetime] = Field(default=None, sa_column=Column(TZ_DATETIME, nullable=True))
    # Soft dismiss: hidden from the inbox but restorable via Undo, and kept for
    # the audit-friendly history. Nothing is hard-deleted by the UI.
    dismissed_at: Optional[datetime] = Field(default=None, sa_column=Column(TZ_DATETIME, nullable=True))
