"""One row per "tell me when this person publishes"."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlmodel import Field, SQLModel


class NotificationAlert(SQLModel, table=True):
    __tablename__ = "notification_alerts"

    id: Optional[int] = Field(default=None, primary_key=True)
    watcher_id: int = Field(foreign_key="users.id", index=True)
    publisher_id: int = Field(foreign_key="users.id", index=True)
    created_at: datetime
