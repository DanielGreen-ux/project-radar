"""Shared column types and time helpers for the models.

PostgreSQL stores these columns as TIMESTAMP WITH TIME ZONE and hands back
aware datetimes. SQLite has no such type: it stores the ISO string, ignores
the flag, and returns naive values. That difference is invisible in the model
definitions, which is exactly why it used to bite: application code assumed
aware UTC and got naive values back from SQLite.
"""

from datetime import datetime, timezone

from sqlalchemy import DateTime

TZ_DATETIME = DateTime(timezone=True)


def utcnow() -> datetime:
    """Aware UTC now. Used as a `default_factory` on timestamp columns."""
    return datetime.now(timezone.utc)
