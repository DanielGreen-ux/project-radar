"""Console page for scheduling the Web3.Career fetch.

A schedule is configuration, not permission: it still needs the same approval
step as a manual fetch before any record becomes a listing.
"""
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_session
from app.models import AdminUser
from app.models.fetch_schedule import FetchRun, FetchSchedule
from app.models.types import utcnow
from app.routes.admin_intake import verify_csrf
from app.services.auth import current_admin
from app.services.discovery.web3career_staging import MAX_ITEMS_PER_RUN
from app.services.discovery.web3career_staging import SOURCE_KEY as WEB3CAREER_SOURCE_KEY
from zoneinfo import ZoneInfo

from app.services.fetch_schedule import (
    DEFAULT_TIMEZONE,
    SUPPORTED_CADENCES,
    ScheduleValueError,
    get_schedule,
    parse_run_at,
    next_run_at,
    validate_timezone,
)
from app.templates_config import templates

router = APIRouter(prefix=settings.admin_url_prefix, tags=["admin-fetch-schedule"])

RECENT_RUN_LIMIT = 10


async def _render(request, admin, session, *, error=None, message=None, status_code=200):
    schedule = await get_schedule(session, WEB3CAREER_SOURCE_KEY)
    runs = (
        await session.execute(
            select(FetchRun)
            .where(FetchRun.source_key == WEB3CAREER_SOURCE_KEY)
            .order_by(FetchRun.created_at.desc(), FetchRun.id.desc())
            .limit(RECENT_RUN_LIMIT)
        )
    ).scalars().all()
    return templates.TemplateResponse(
        "admin/fetch_schedule.html",
        {
            "request": request,
            "admin": admin,
            "schedule": schedule,
            "runs": runs,
            "error": error,
            "message": message,
            "max_amount": MAX_ITEMS_PER_RUN,
            "default_timezone": DEFAULT_TIMEZONE,
            "supported_cadences": SUPPORTED_CADENCES,
            "next_run_preview": (
                next_run_at(schedule.run_at_local, schedule.timezone, utcnow())
                if schedule is not None and schedule.enabled
                else None
            ),
            # The same instant in the clock the admin typed it in. A UTC-only
            # display is arithmetically right and practically confusing.
            "next_run_local": (
                next_run_at(schedule.run_at_local, schedule.timezone, utcnow())
                .astimezone(ZoneInfo(schedule.timezone))
                .strftime("%d %b %Y %H:%M")
                if schedule is not None and schedule.enabled
                else None
            ),
            "next_run_relative": (
                _relative(next_run_at(schedule.run_at_local, schedule.timezone, utcnow()))
                if schedule is not None and schedule.enabled
                else None
            ),
        },
        status_code=status_code,
    )


@router.get("/fetch-review/schedule", response_class=HTMLResponse)
async def fetch_schedule_page(
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    saved: str | None = None,
    rolled: str | None = None,
):
    if not settings.generic_intake_queue_enabled:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="Not found")
    message = None
    if saved == "1":
        message = "Schedule saved."
        if rolled == "1":
            message = (
                "Schedule saved, but that time has already passed today in this "
                "timezone, so the next run is tomorrow at the same time. To test "
                "sooner, pick a time a few minutes ahead."
            )
    return await _render(request, admin, session, message=message)


@router.post("/fetch-review/schedule")
async def save_fetch_schedule(
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    _csrf: None = Depends(verify_csrf),
    amount: int = Form(10),
    run_at_local: str = Form("08:00"),
    timezone_name: str = Form(DEFAULT_TIMEZONE),
    enabled: str = Form(""),
):
    if not settings.generic_intake_queue_enabled:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="Not found")

    try:
        if not 1 <= amount <= MAX_ITEMS_PER_RUN:
            raise ScheduleValueError(f"Choose between 1 and {MAX_ITEMS_PER_RUN} records.")
        zone = validate_timezone(timezone_name)
        computed_next = next_run_at(run_at_local, zone, utcnow())
    except ScheduleValueError as exc:
        return await _render(request, admin, session, error=str(exc), status_code=422)

    schedule = await get_schedule(session, WEB3CAREER_SOURCE_KEY)
    if schedule is None:
        schedule = FetchSchedule(
            source_key=WEB3CAREER_SOURCE_KEY, created_by=admin.username
        )
        session.add(schedule)

    is_enabled = (enabled or "").strip() in {"1", "on", "true", "yes"}
    schedule.enabled = is_enabled
    schedule.amount = amount
    schedule.run_at_local = run_at_local.strip()
    schedule.timezone = zone
    schedule.cadence = "daily"
    # Only recompute when enabling or changing the time. Leaving a disabled
    # schedule's next_run_at in the past is harmless, but a stale future value
    # would fire the moment someone re-enabled it.
    schedule.next_run_at = computed_next if is_enabled else None
    schedule.updated_at = utcnow()
    await session.commit()

    # Did the time they typed already pass today in their own timezone? The
    # arithmetic rolls to tomorrow either way, but silence about it reads as a
    # bug. Say it plainly instead.
    rolled = _rolled_to_tomorrow(run_at_local, zone)
    suffix = "&rolled=1" if rolled else ""
    return RedirectResponse(
        url=f"{settings.admin_url_prefix}/fetch-review/schedule?saved=1{suffix}",
        status_code=303,
    )


def _relative(target) -> str:
    """A plain-language gap. Approximate is fine; the exact instant is adjacent."""
    delta = target - utcnow()
    seconds = int(delta.total_seconds())
    # Under a minute counts as due: "in 0 minutes" is a nonsense thing to show
    # a person, and a run this close is about to happen anyway.
    if seconds < 60:
        return "due now"
    minutes = seconds // 60
    if minutes < 60:
        return f"in {minutes} minute{'s' if minutes != 1 else ''}"
    hours = minutes // 60
    if hours < 24:
        rest = minutes % 60
        return f"in {hours}h {rest}m" if rest else f"in {hours}h"
    days = hours // 24
    return f"in {days} day{'s' if days != 1 else ''}"


def _rolled_to_tomorrow(run_at_local: str, zone_name: str) -> bool:
    """True when today's occurrence of this local time has already passed."""
    try:
        hour, minute = parse_run_at(run_at_local)
        local_now = utcnow().astimezone(ZoneInfo(zone_name))
    except (ScheduleValueError, Exception):  # noqa: BLE001 - never block a save on this
        return False
    return (hour, minute) <= (local_now.hour, local_now.minute)
