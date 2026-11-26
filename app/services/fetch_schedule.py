"""Scheduled-fetch behaviour, shared by the console and the cron entrypoint.

The maths here is deliberately small and testable: turn a local time and a
timezone into the next UTC instant, one time. Everything else is plumbing.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.fetch_schedule import FetchRun, FetchSchedule
from app.models.types import utcnow

DEFAULT_TIMEZONE = "Africa/Lagos"
CADENCE_DAILY = "daily"
SUPPORTED_CADENCES = (CADENCE_DAILY,)
TRIGGER_MANUAL = "manual"
TRIGGER_SCHEDULED = "scheduled"

RUN_OK = "ok"
RUN_NO_NEW_ITEMS = "no_new_items"
RUN_AUTH_REJECTED = "auth_rejected"
RUN_CONFIGURATION = "configuration"
RUN_TRANSPORT = "transport"
RUN_FAILED = "failed"


class ScheduleValueError(ValueError):
    """A schedule the admin typed cannot be honoured, with a safe message."""


def parse_run_at(value: str) -> tuple[int, int]:
    """"HH:MM" -> (hour, minute). Raises ScheduleValueError."""
    raw = (value or "").strip()
    if ":" not in raw:
        raise ScheduleValueError("Enter the time as HH:MM, for example 08:00.")
    hour_text, _, minute_text = raw.partition(":")
    try:
        hour, minute = int(hour_text), int(minute_text)
    except ValueError as exc:
        raise ScheduleValueError("Enter the time as HH:MM, for example 08:00.") from exc
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ScheduleValueError("That is not a real time of day.")
    return hour, minute


def validate_timezone(name: str) -> str:
    raw = (name or "").strip() or DEFAULT_TIMEZONE
    try:
        ZoneInfo(raw)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ScheduleValueError(
            "That timezone is not recognised. Use a name like Africa/Lagos or Europe/London."
        ) from exc
    return raw


def next_run_at(run_at_local: str, timezone_name: str, after: datetime) -> datetime:
    """The next UTC instant matching this local time, strictly after `after`.

    Strictly after, not at-or-after: a run that starts at exactly 08:00 must not
    immediately re-queue itself for the same 08:00.
    """
    hour, minute = parse_run_at(run_at_local)
    zone = ZoneInfo(validate_timezone(timezone_name))
    if after.tzinfo is None:
        after = after.replace(tzinfo=timezone.utc)
    local_now = after.astimezone(zone)
    candidate = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= local_now:
        candidate = candidate + timedelta(days=1)
    return candidate.astimezone(timezone.utc)


async def get_schedule(session: AsyncSession, source_key: str) -> FetchSchedule | None:
    return (
        await session.execute(
            select(FetchSchedule).where(FetchSchedule.source_key == source_key)
        )
    ).scalars().first()


async def claim_due_schedule(session: AsyncSession, now: datetime | None = None) -> FetchSchedule | None:
    """Take the next due schedule, or None.

    FOR UPDATE SKIP LOCKED rather than FOR UPDATE: Railway cron can overlap with
    a deploy, and a second run finding the row locked should do nothing at all
    rather than wait and then run the same fetch a second time.
    """
    current = now or utcnow()
    return (
        await session.execute(
            select(FetchSchedule)
            .where(
                FetchSchedule.enabled.is_(True),
                FetchSchedule.next_run_at.is_not(None),
                FetchSchedule.next_run_at <= current,
            )
            .order_by(FetchSchedule.next_run_at.asc())
            .with_for_update(skip_locked=True)
            .limit(1)
        )
    ).scalars().first()


def record_run(
    session: AsyncSession,
    *,
    source_key: str,
    trigger: str,
    status: str,
    summary: str,
    requested: int = 0,
    fetched: int = 0,
    staged: int = 0,
    refreshed: int = 0,
    rejected: int = 0,
    schedule_id: int | None = None,
) -> FetchRun:
    """Stage a run row on the session. The caller commits with everything else."""
    run = FetchRun(
        source_key=source_key,
        trigger=trigger,
        status=status,
        summary=summary[:2000],
        requested=requested,
        fetched=fetched,
        staged=staged,
        refreshed=refreshed,
        rejected=rejected,
        schedule_id=schedule_id,
    )
    session.add(run)
    return run


def advance_schedule(schedule: FetchSchedule, *, now: datetime | None = None) -> None:
    """Push next_run_at forward after a run, however that run went.

    A failed run still advances. Otherwise a broken fetch retries every cron
    tick, which is how an API allowance disappears overnight.
    """
    current = now or utcnow()
    schedule.last_run_at = current
    schedule.next_run_at = next_run_at(
        schedule.run_at_local, schedule.timezone, current + timedelta(seconds=1)
    )
    schedule.updated_at = current
