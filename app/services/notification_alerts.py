"""Who asked to be told when a publisher publishes.

One row per (person being watched, person watching). No follower graph, no feed,
no score: the table exists to answer two questions - "does this account get
alerts from that one" and "how many people get alerts from this publisher" - and
nothing else. The count is shown as a fact on the profile, never used to sort,
rank or promote anyone.

Delivery is not built yet. This module is the storage the button writes to, so
the button can be honest about what it does the day it ships.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

ALERTS_TABLE = "notification_alerts"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def alert_count(session: AsyncSession, publisher_id: int) -> int:
    """How many accounts asked to be told about this publisher."""
    from app.models.notification_alert import NotificationAlert

    result = await session.execute(
        select(func.count(NotificationAlert.id))
        .where(NotificationAlert.publisher_id == publisher_id)
    )
    return int(result.scalar_one() or 0)


async def is_getting_alerts(session: AsyncSession, watcher_id, publisher_id: int) -> bool:
    from app.models.notification_alert import NotificationAlert

    if not watcher_id or watcher_id == publisher_id:
        return False
    result = await session.execute(
        select(NotificationAlert.id)
        .where(NotificationAlert.watcher_id == watcher_id)
        .where(NotificationAlert.publisher_id == publisher_id)
    )
    return result.scalars().first() is not None


async def toggle_alerts(session: AsyncSession, watcher_id: int, publisher_id: int) -> bool:
    """Subscribe, or unsubscribe if already subscribed. Returns the new state."""
    from app.models.notification_alert import NotificationAlert

    existing = await session.execute(
        select(NotificationAlert)
        .where(NotificationAlert.watcher_id == watcher_id)
        .where(NotificationAlert.publisher_id == publisher_id)
    )
    row = existing.scalars().first()
    if row:
        await session.execute(
            delete(NotificationAlert).where(NotificationAlert.id == row.id)
        )
        await session.commit()
        return False
    session.add(NotificationAlert(
        watcher_id=watcher_id,
        publisher_id=publisher_id,
        created_at=_utcnow(),
    ))
    await session.commit()
    return True
