"""One row per "tell me when this person publishes".

The timestamp is declared with an explicit timezone-aware column type rather
than a bare annotation. A bare `created_at: datetime` is mapped by whichever
SQLModel version is installed, and on the deployment that mapping was a naive
TIMESTAMP - so asyncpg was told to bind an aware datetime as
"TIMESTAMP WITHOUT TIME ZONE" and refused:

    invalid input for query argument $3: datetime(...tzinfo=timezone.utc)
    (can't subtract offset-naive and offset-aware datetimes)

The database column is timestamptz. This says so, the same way
app/models/discussion_post.py does.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlmodel import Field, SQLModel, Column

from app.models.types import TZ_DATETIME, utcnow


class NotificationAlert(SQLModel, table=True):
    __tablename__ = "notification_alerts"

    id: Optional[int] = Field(default=None, primary_key=True)
    watcher_id: int = Field(foreign_key="users.id", index=True, nullable=False)
    publisher_id: int = Field(foreign_key="users.id", index=True, nullable=False)
    created_at: datetime = Field(
        default_factory=utcnow,
        sa_column=Column(TZ_DATETIME, nullable=False),
    )
