from datetime import datetime, timezone

from fastapi import APIRouter, Request, Depends, Query
from fastapi.responses import HTMLResponse
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_session
from app.models import (
    CommunityReport,
    Opportunity,
    OpportunityStatus,
    ReportModeration,
    ReportType,
)
from app.templates_config import templates


router = APIRouter(tags=["community"])


REPORT_TYPE_LABELS = {
    "payment_received": "Payment received",
    "withdrawal_issue": "Withdrawal issue",
    "account_problem": "Account problem",
    "referral_reward": "Referral reward",
    "suspicious_activity": "Suspicious activity",
    "platform_closed": "Platform closed",
    "other": "Other",
}

REPORT_FILTERS = [
    ("all", "All"),
    ("withdrawal_issue", "Withdrawal issue"),
    ("payment_received", "Payment received"),
    ("suspicious_activity", "Suspicious activity"),
]

# Only these types can be selected through ?type=. Other report types
# still appear under "All".
VALID_FILTER_KEYS = {key for key, _ in REPORT_FILTERS if key != "all"}


def _relative_time(dt: datetime) -> str:
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    delta = datetime.now(timezone.utc) - dt
    secs = int(delta.total_seconds())
    if secs < 60:
        return "just now"
    mins = secs // 60
    if mins < 60:
        return f"{mins}m ago"
    hours = mins // 60
    if hours < 24:
        return f"{hours}h ago"
    days = hours // 24
    if days < 7:
        return f"{days}d ago"
    weeks = days // 7
    if weeks < 5:
        return f"{weeks}w ago"
    months = days // 30
    if months < 12:
        return f"{months}mo ago"
    return f"{days // 365}y ago"


@router.get("/community", response_class=HTMLResponse)
async def community_page(
    request: Request,
    session: AsyncSession = Depends(get_session),
    report_type: str | None = Query(None, alias="type"),
):
    # ---------- Pulse (sidebar) ----------
    # TODO: if OpportunityStatus has draft/pending values, filter on the
    # published status instead of "not closed".
    opp_result = await session.execute(
        select(Opportunity)
        .where(Opportunity.status != OpportunityStatus.CLOSED)
        .order_by(desc(Opportunity.created_at))
        .limit(3)
    )
    recent_opps = opp_result.scalars().all()

    pulse_reports_result = await session.execute(
        select(CommunityReport)
        .options(selectinload(CommunityReport.opportunity))
        .where(CommunityReport.moderation_state == ReportModeration.APPROVED)
        .order_by(desc(CommunityReport.created_at))
        .limit(3)
    )
    pulse_reports = pulse_reports_result.scalars().all()

    activities = []
    for o in recent_opps:
        activities.append({
            "kind": "opportunity",
            "created_at": o.created_at,
            "label": "New opportunity published",
            "context": o.name,
        })
    for r in pulse_reports:
        activities.append({
            "kind": "report",
            "created_at": r.created_at,
            "label": f"Report published · {REPORT_TYPE_LABELS.get(r.report_type.value, r.report_type.value)}",
            "context": r.opportunity.name if r.opportunity else "Unknown opportunity",
        })
    activities.sort(key=lambda a: a["created_at"], reverse=True)
    pulse_activities = activities[:4]
    for a in pulse_activities:
        a["time_ago"] = _relative_time(a["created_at"])

    # ---------- Reports (main column) ----------
    current_type = report_type if report_type in VALID_FILTER_KEYS else "all"

    reports_query = (
        select(CommunityReport)
        .options(selectinload(CommunityReport.opportunity))
        .where(CommunityReport.moderation_state == ReportModeration.APPROVED)
        .order_by(desc(CommunityReport.created_at))
        .limit(5)  # keep the list level with the sidebar until a full reports page exists
    )
    if current_type != "all":
        reports_query = reports_query.where(
            CommunityReport.report_type == ReportType(current_type)
        )

    reports_result = await session.execute(reports_query)
    reports_raw = reports_result.scalars().all()

    # Build display list
    reports_display = []
    for r in reports_raw:
        reports_display.append({
            "id": r.id,
            "display_name": r.display_name,
            "report_type_value": r.report_type.value,
            "report_type_label": REPORT_TYPE_LABELS.get(r.report_type.value, r.report_type.value),
            "body": r.body,
            "time_ago": _relative_time(r.created_at),
            "opportunity_slug": r.opportunity.slug if r.opportunity else None,
            "opportunity_name": r.opportunity.name if r.opportunity else None,
        })

    # Filter chips
    filters_display = []
    for key, label in REPORT_FILTERS:
        filters_display.append({
            "key": key,
            "label": label,
            "active": current_type == key,
        })

    return templates.TemplateResponse(
        "community.html",
        {
            "request": request,
            "pulse_activities": pulse_activities,
            "reports_list": reports_display,
            "filters": filters_display,
            "current_type": current_type,
        },
    )