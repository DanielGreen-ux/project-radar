"""The notifications inbox: fan-out at publication time, read at render time.

Two rules are load-bearing and are enforced here, not in templates:

1. Alerts are written ONLY when a human publishes (the publication seam calls
   fan_out_publication_alerts). Discovery imports and row inserts never call
   it, so nobody is notified about something that merely appeared.
2. An alert naming a listing is shown ONLY while that listing is public,
   using the same public_opportunity_clause the rest of the site uses. A
   listing that was withdrawn or never approved exposes nothing - the
   notification row simply doesn't render.

Chronological, newest first. No ranking, no promotion, no scores.
"""
from __future__ import annotations

from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notification import Notification
from app.models.notification_alert import NotificationAlert
from app.models.opportunity import Opportunity
from app.models.enums import OpportunityStatus
from app.models.types import utcnow
from app.services.opportunity_visibility import public_opportunity_clause

MAX_INBOX_ITEMS = 50


async def fan_out_publication_alerts(
    session: AsyncSession,
    opportunity: Opportunity,
) -> int:
    """Write one notification row per interested account.

    Two audiences:
      - the publisher themselves ("yours") - only when the listing has an
        owning account;
      - everyone watching that publisher ("publisher").

    Idempotent per (recipient, opportunity, kind): re-activating a listing
    after a draft cycle does not duplicate alerts.
    """
    # Defensive: even if a caller reaches here outside a status transition,
    # never fan out for a listing that is not currently live.
    if getattr(opportunity, "status", None) != OpportunityStatus.ACTIVE:
        return 0
    publisher_id = opportunity.created_by_user_id
    if publisher_id is None:
        return 0

    recipients: set[int] = set()

    existing = await session.execute(
        select(NotificationAlert.watcher_id).where(
            NotificationAlert.publisher_id == publisher_id
        )
    )
    recipients.update(int(row[0]) for row in existing.fetchall())
    recipients.discard(int(publisher_id))

    created = 0
    already = await session.execute(
        select(Notification.recipient_id, Notification.kind).where(
            Notification.opportunity_id == opportunity.id,
            Notification.kind.in_(("yours", "publisher")),
        )
    )
    existing_pairs = {(int(r[0]), r[1]) for r in already.fetchall()}

    def add(recipient_id: int, kind: str) -> None:
        nonlocal created
        if (int(recipient_id), kind) in existing_pairs:
            return
        existing_pairs.add((int(recipient_id), kind))
        session.add(Notification(
            recipient_id=int(recipient_id),
            kind=kind,
            actor_id=int(publisher_id),
            opportunity_id=opportunity.id,
            created_at=utcnow(),
        ))
        created += 1

    add(int(publisher_id), "yours")
    for watcher_id in sorted(recipients):
        add(watcher_id, "publisher")

    return created


async def create_community_alert(
    session: AsyncSession,
    *,
    reporter_id: Optional[int],
    report_id: int,
) -> bool:
    """One "your report was resolved" notification. Anonymous reporters have no
    account to notify, so nothing is written for them."""
    if not reporter_id:
        return False
    existing = await session.execute(
        select(Notification.id).where(
            Notification.recipient_id == reporter_id,
            Notification.report_id == report_id,
            Notification.kind == "community",
        )
    )
    if existing.scalars().first() is not None:
        return False
    session.add(Notification(
        recipient_id=int(reporter_id),
        kind="community",
        report_id=int(report_id),
        created_at=utcnow(),
    ))
    return True


def _public_opportunity_ids_query():
    # Public == currently live listing + passes the intake/discovery visibility gate.
    return select(Opportunity.id).where(
        Opportunity.status == OpportunityStatus.ACTIVE,
        public_opportunity_clause(Opportunity.id),
    )


async def list_notifications(
    session: AsyncSession,
    user_id: int,
    *,
    unread_only: bool = False,
    category: str = "all",
    limit: int = MAX_INBOX_ITEMS,
) -> list[Notification]:
    """Newest first; only rows that are safe to show."""
    query = (
        select(Notification)
        .where(Notification.recipient_id == user_id)
        .where(Notification.dismissed_at.is_(None))
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(limit)
    )
    if unread_only:
        query = query.where(Notification.read_at.is_(None))
    if category in ("yours", "publisher", "community"):
        query = query.where(Notification.kind == category)

    # Opportunity-linked rows render only while the listing is public.
    query = query.where(
        (Notification.opportunity_id.is_(None))
        | Notification.opportunity_id.in_(_public_opportunity_ids_query())
    )
    result = await session.execute(query)
    return list(result.scalars().all())


async def unread_count(session: AsyncSession, user_id: int) -> int:
    result = await session.execute(
        select(func.count(Notification.id)).where(
            Notification.recipient_id == user_id,
            Notification.read_at.is_(None),
            Notification.dismissed_at.is_(None),
            (Notification.opportunity_id.is_(None))
            | Notification.opportunity_id.in_(_public_opportunity_ids_query()),
        )
    )
    return int(result.scalar_one() or 0)


async def mark_read(
    session: AsyncSession, user_id: int, notification_id: int
) -> bool:
    result = await session.execute(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.recipient_id == user_id,
        )
    )
    row = result.scalars().first()
    if row is None:
        return False
    if row.read_at is None:
        row.read_at = utcnow()
        session.add(row)
        await session.commit()
    return True


async def mark_all_read(session: AsyncSession, user_id: int) -> int:
    result = await session.execute(
        select(Notification).where(
            Notification.recipient_id == user_id,
            Notification.read_at.is_(None),
        )
    )
    rows = list(result.scalars().all())
    now = utcnow()
    for row in rows:
        row.read_at = now
        session.add(row)
    if rows:
        await session.commit()
    return len(rows)


async def dismiss(
    session: AsyncSession, user_id: int, notification_id: int
) -> bool:
    result = await session.execute(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.recipient_id == user_id,
        )
    )
    row = result.scalars().first()
    if row is None:
        return False
    row.dismissed_at = utcnow()
    session.add(row)
    await session.commit()
    return True


async def undismiss(
    session: AsyncSession, user_id: int, notification_id: int
) -> bool:
    result = await session.execute(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.recipient_id == user_id,
        )
    )
    row = result.scalars().first()
    if row is None:
        return False
    row.dismissed_at = None
    session.add(row)
    await session.commit()
    return True


async def mark_unread(
    session: AsyncSession, user_id: int, notification_id: int
) -> bool:
    result = await session.execute(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.recipient_id == user_id,
        )
    )
    row = result.scalars().first()
    if row is None:
        return False
    row.read_at = None
    session.add(row)
    await session.commit()
    return True
