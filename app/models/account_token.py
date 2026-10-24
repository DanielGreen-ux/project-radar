from datetime import datetime
from typing import Optional

from sqlmodel import Field, SQLModel, Column
from sqlalchemy import ForeignKey, Integer

from app.models.types import TZ_DATETIME, utcnow


class AccountToken(SQLModel, table=True):
    """Hashed, single-use account action token (never store the bearer token)."""

    __tablename__ = "account_tokens"

    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    purpose: str = Field(max_length=32, index=True)
    token_hash: str = Field(max_length=64, unique=True, index=True)
    pending_email: Optional[str] = Field(default=None, max_length=254)
    created_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False)
    )
    expires_at: datetime = Field(sa_column=Column(TZ_DATETIME, nullable=False, index=True))
    consumed_at: Optional[datetime] = Field(
        default=None, sa_column=Column(TZ_DATETIME, nullable=True)
    )
