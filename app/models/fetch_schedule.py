"""Scheduled Web3.Career fetches and the record of what each run did.

Two tables, both new. A schedule is configuration; a run is history. Keeping
them apart means a failed run cannot be silently overwritten by the next one -
the history is the only way to tell "the fetch found nothing" from "the fetch
never happened", and those need different responses.
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, CheckConstraint, Column, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.models.types import TZ_DATETIME, utcnow


class FetchSchedule(SQLModel, table=True):
    __tablename__ = "fetch_schedules"
    __table_args__ = (
        UniqueConstraint("source_key", name="uq_fetch_schedule_source"),
        CheckConstraint("amount >= 1 AND amount <= 20", name="ck_fetch_schedule_amount"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    source_key: str = Field(sa_column=Column(String(80), nullable=False, index=True))

    # Off by default. A schedule created by opening the page must never start
    # fetching because someone looked at it.
    enabled: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, default=False, server_default="0"),
    )
    amount: int = Field(
        default=10, sa_column=Column(Integer, nullable=False, default=10, server_default="10")
    )
    cadence: str = Field(
        default="daily",
        sa_column=Column(String(20), nullable=False, default="daily", server_default="daily"),
    )
    # "HH:MM" in the schedule's own timezone, not UTC. A time an admin types has
    # to mean the time on their clock.
    run_at_local: str = Field(
        default="08:00",
        sa_column=Column(String(5), nullable=False, default="08:00", server_default="08:00"),
    )
    timezone: str = Field(
        default="Africa/Lagos",
        sa_column=Column(
            String(64), nullable=False, default="Africa/Lagos", server_default="Africa/Lagos"
        ),
    )
    # The only thing the runner reads. Derived from the three fields above.
    next_run_at: Optional[datetime] = Field(
        default=None, sa_column=Column(TZ_DATETIME, nullable=True, index=True)
    )
    last_run_at: Optional[datetime] = Field(
        default=None, sa_column=Column(TZ_DATETIME, nullable=True)
    )
    last_status: Optional[str] = Field(
        default=None, sa_column=Column(String(40), nullable=True)
    )
    last_summary: Optional[str] = Field(
        default=None, sa_column=Column(Text, nullable=True)
    )

    created_by: str = Field(sa_column=Column(String(100), nullable=False))
    created_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False)
    )
    updated_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False)
    )


class FetchRun(SQLModel, table=True):
    """One row per attempt, manual or scheduled."""

    __tablename__ = "fetch_runs"
    __table_args__ = (
        Index("ix_fetch_runs_source_time", "source_key", "created_at"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    source_key: str = Field(sa_column=Column(String(80), nullable=False))

    # "manual" or "scheduled". Two different promises: someone was watching the
    # manual one, nobody was watching the scheduled one.
    trigger: str = Field(sa_column=Column(String(20), nullable=False))

    status: str = Field(sa_column=Column(String(40), nullable=False))
    requested: int = Field(
        default=0, sa_column=Column(Integer, nullable=False, default=0, server_default="0")
    )
    fetched: int = Field(
        default=0, sa_column=Column(Integer, nullable=False, default=0, server_default="0")
    )
    staged: int = Field(
        default=0, sa_column=Column(Integer, nullable=False, default=0, server_default="0")
    )
    refreshed: int = Field(
        default=0, sa_column=Column(Integer, nullable=False, default=0, server_default="0")
    )
    rejected: int = Field(
        default=0, sa_column=Column(Integer, nullable=False, default=0, server_default="0")
    )
    summary: str = Field(default="", sa_column=Column(Text, nullable=False, default=""))

    schedule_id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("fetch_schedules.id", ondelete="SET NULL"), nullable=True),
    )
    created_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False)
    )
