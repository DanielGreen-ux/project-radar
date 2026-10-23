from datetime import datetime, timezone
from typing import Optional
from sqlmodel import SQLModel, Field, Column
from app.models.types import TZ_DATETIME, utcnow


class AdminUser(SQLModel, table=True):
    __tablename__ = "admin_users"

    id: Optional[int] = Field(default=None, primary_key=True)
    username: str = Field(index=True, unique=True)
    password_hash: str
    email: Optional[str] = None
    is_active: bool = Field(default=True)
    last_login_at: Optional[datetime] = Field(default=None, sa_column=Column(TZ_DATETIME, nullable=True))
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False))
    updated_at: datetime = Field(default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False))