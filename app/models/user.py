from datetime import datetime
from typing import Optional

from sqlmodel import Field, SQLModel, Column
from sqlalchemy import Integer

from app.models.types import TZ_DATETIME, utcnow


class User(SQLModel, table=True):
    """Ordinary Radar contributor account; intentionally separate from AdminUser."""

    __tablename__ = "users"

    id: Optional[int] = Field(default=None, primary_key=True)
    email: str = Field(max_length=254, unique=True, index=True)
    password_hash: str
    # A pseudonym is optional. If set, it may appear next to a public community report.
    display_name: Optional[str] = Field(default=None, max_length=40)
    # Storage key for an uploaded picture. NULL means use initials.
    avatar_image_key: Optional[str] = Field(default=None, max_length=200)
    # NULL means "not chosen", so every existing account keeps its initial.
    avatar_mark: Optional[int] = Field(default=None, sa_column=Column(Integer, nullable=True))
    avatar_colour: Optional[int] = Field(default=None, sa_column=Column(Integer, nullable=True))
    is_active: bool = Field(default=True, nullable=False, index=True)
    email_verified_at: Optional[datetime] = Field(
        default=None, sa_column=Column(TZ_DATETIME, nullable=True)
    )
    session_version: int = Field(default=0, nullable=False)
    last_login_at: Optional[datetime] = Field(
        default=None, sa_column=Column(TZ_DATETIME, nullable=True)
    )
    created_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False, index=True)
    )
    updated_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False)
    )
