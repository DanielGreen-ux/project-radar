"""Default-off authorization records for future generic opportunity adapters.

Creating a source row does not fetch anything. Every row is disabled by default,
and staging refuses to run unless the global feature gate and this source-level
permission record are both complete and enabled.
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, CheckConstraint, Column, Integer, JSON, String, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.models.types import TZ_DATETIME, utcnow


class OpportunityIntakeSource(SQLModel, table=True):
    __tablename__ = "opportunity_intake_sources"
    __table_args__ = (
        UniqueConstraint("source_key", name="uq_opportunity_intake_source_key"),
        CheckConstraint(
            "max_items_per_run >= 1 AND max_items_per_run <= 100",
            name="ck_opportunity_intake_source_item_limit",
        ),
        CheckConstraint(
            "max_runs_per_day >= 1 AND max_runs_per_day <= 24",
            name="ck_opportunity_intake_source_daily_limit",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    source_key: str = Field(sa_column=Column(String(80), nullable=False, index=True))
    name: str = Field(sa_column=Column(String(200), nullable=False))
    enabled: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, default=False, server_default="0"),
    )
    permission_reference: str = Field(
        default="", sa_column=Column(String(500), nullable=False, default="")
    )
    terms_reviewed_at: Optional[datetime] = Field(
        default=None, sa_column=Column(TZ_DATETIME, nullable=True)
    )
    terms_reviewed_by: Optional[str] = Field(
        default=None, sa_column=Column(String(100), nullable=True)
    )
    # Only normalized, explicitly approved fields may be passed to the staging
    # service. The array is configuration metadata, not a raw source payload.
    allowed_fields: list[str] = Field(
        default_factory=list,
        sa_column=Column(JSON, nullable=False, default=list),
    )
    # Future adapters must enforce both limits before fetching. No worker is
    # included in this implementation.
    max_items_per_run: int = Field(
        default=25,
        ge=1,
        le=100,
        sa_column=Column(Integer, nullable=False, default=25, server_default="25"),
    )
    max_runs_per_day: int = Field(
        default=2,
        ge=1,
        le=24,
        sa_column=Column(Integer, nullable=False, default=2, server_default="2"),
    )
    created_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False)
    )
    updated_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False)
    )
