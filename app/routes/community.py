from datetime import datetime, timezone

from fastapi import APIRouter, Request, Depends, Query
from fastapi.responses import HTMLResponse
from sqlalchemy import select, desc, func, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import settings
from app.database import get_session
from app.models import (
    CommunityReport,
    Opportunity,
    OpportunityStatus,
    ReportModeration,
    ReportType,
)
from app.services.report_types import (
    REPORT_TYPE_FILTERS,
    REPORT_TYPE_LABELS,
    normalized_report_type,
)
from app.services.report_votes import public_vote_context, user_can_vote
from app.routes.people import fetch_members
from app.templates_config import templates
from app.services.opportunity_visibility import public_opportunity_clause


router = APIRouter(tags=["community"])


REPORT_FILTERS = REPORT_TYPE_FILTERS
PUBLIC_REPORT_PAGE_SIZE = 20
# Keep All and four high-use categories visible in the compact filter row.
COMMUNITY_PRIMARY_FILTER_KEYS = (
    "all",
    "withdrawal_issue",
    "payment_received",
    "suspicious_activity",
    "account_problem",
)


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



def _community_report_filter_groups(
    current_type: str,
) -> tuple[list[dict], list[dict], bool, str | None]:
    labels = dict(REPORT_FILTERS)

    def item(key: str) -> dict:
        return {
            "key": key,
            "label": "All" if key == "all" else labels[key],
            "active": current_type == key,
        }

    primary = [item(key) for key in COMMUNITY_PRIMARY_FILTER_KEYS]
    more = [
        item(key)
        for key, _ in REPORT_FILTERS
        if key not in COMMUNITY_PRIMARY_FILTER_KEYS
    ]
    active_label = next((entry["label"] for entry in more if entry["active"]), None)
    return primary, more, active_label is not None, active_label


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
        .where(public_opportunity_clause(Opportunity.id))
        .order_by(desc(Opportunity.created_at))
        .limit(3)
    )
    recent_opps = opp_result.scalars().all()

    pulse_reports_result = await session.execute(
        select(CommunityReport)
        .options(selectinload(CommunityReport.opportunity))
        .where(CommunityReport.moderation_state == ReportModeration.APPROVED)
        .where(
            or_(
                CommunityReport.opportunity_id.is_(None),
                public_opportunity_clause(CommunityReport.opportunity_id),
            )
        )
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

    # ---------- Members (directory teaser; desktop grid + mobile strip) ----------
    members = await fetch_members(session, limit=8)

    # ---------- Reports (main column) ----------
    current_type = normalized_report_type(report_type)

    reports_query = (
        select(CommunityReport)
        .options(selectinload(CommunityReport.opportunity))
        .where(CommunityReport.moderation_state == ReportModeration.APPROVED)
        .where(
            or_(
                CommunityReport.opportunity_id.is_(None),
                public_opportunity_clause(CommunityReport.opportunity_id),
            )
        )
        .order_by(desc(CommunityReport.created_at), desc(CommunityReport.id))
        .limit(5)  # Show a preview here; the complete archive is available below.
    )
    if current_type != "all":
        reports_query = reports_query.where(
            CommunityReport.report_type == ReportType(current_type)
        )

    reports_result = await session.execute(reports_query)
    reports_raw = reports_result.scalars().all()
    current_user = getattr(request.state, "current_user", None)
    vote_counts, current_user_vote_ids = await public_vote_context(
        session,
        [report.id for report in reports_raw],
        current_user.id if current_user else None,
    )

    # Build display list
    reports_display = []
    for r in reports_raw:
        reports_display.append({
            "id": r.id,
            "user_id": r.user_id,
            "display_name": r.display_name,
            "report_type_value": r.report_type.value,
            "report_type_label": REPORT_TYPE_LABELS.get(r.report_type.value, r.report_type.value),
            "body": r.body,
            "time_ago": _relative_time(r.created_at),
            "opportunity_slug": r.opportunity.slug if r.opportunity else None,
            "opportunity_name": r.opportunity.name if r.opportunity else None,
        })

    filters_display, more_filters_display, more_active, more_active_label = (
        _community_report_filter_groups(current_type)
    )

    return templates.TemplateResponse(
        "community.html",
        {
            "request": request,
            "pulse_activities": pulse_activities,
            "members": members,
            "reports_list": reports_display,
            "filters": filters_display,
            "more_filters": more_filters_display,
            "more_active": more_active,
            "more_active_label": more_active_label,
            "current_type": current_type,
            "report_vote_counts": vote_counts,
            "current_user_vote_ids": current_user_vote_ids,
            "votes_enabled": settings.accounts_enabled and settings.community_votes_enabled,
            "can_cast_votes": user_can_vote(current_user) if current_user else False,
        },
    )


@router.get("/community/reports", response_class=HTMLResponse)
async def community_reports_archive(
    request: Request,
    session: AsyncSession = Depends(get_session),
    report_type: str | None = Query(None, alias="type"),
    page: int = Query(1, ge=1),
):
    current_type = normalized_report_type(report_type)
    filters, more_filters, more_active, more_active_label = _community_report_filter_groups(
        current_type
    )
    conditions = [
        CommunityReport.moderation_state == ReportModeration.APPROVED,
        or_(
            CommunityReport.opportunity_id.is_(None),
            public_opportunity_clause(CommunityReport.opportunity_id),
        ),
    ]
    if current_type != "all":
        conditions.append(CommunityReport.report_type == ReportType(current_type))

    total_reports = await session.scalar(
        select(func.count(CommunityReport.id)).where(*conditions)
    )
    total_reports = total_reports or 0
    page_count = max(
        1, (total_reports + PUBLIC_REPORT_PAGE_SIZE - 1) // PUBLIC_REPORT_PAGE_SIZE
    )
    current_page = min(page, page_count)
    reports_result = await session.execute(
        select(CommunityReport)
        .options(selectinload(CommunityReport.opportunity))
        .where(*conditions)
        .order_by(desc(CommunityReport.created_at), desc(CommunityReport.id))
        .offset((current_page - 1) * PUBLIC_REPORT_PAGE_SIZE)
        .limit(PUBLIC_REPORT_PAGE_SIZE)
    )
    reports = reports_result.scalars().all()
    current_user = getattr(request.state, "current_user", None)
    vote_counts, current_user_vote_ids = await public_vote_context(
        session,
        [report.id for report in reports],
        current_user.id if current_user else None,
    )

    return templates.TemplateResponse(
        "community/reports.html",
        {
            "request": request,
            "reports": reports,
            "filters": filters,
            "more_filters": more_filters,
            "more_active": more_active,
            "more_active_label": more_active_label,
            "current_type": current_type,
            "report_vote_counts": vote_counts,
            "current_user_vote_ids": current_user_vote_ids,
            "votes_enabled": settings.accounts_enabled and settings.community_votes_enabled,
            "can_cast_votes": user_can_vote(current_user) if current_user else False,
            "current_category_label": next(
                label for key, label in REPORT_TYPE_FILTERS if key == current_type
            ),
            "report_type_labels": REPORT_TYPE_LABELS,
            "total_reports": total_reports,
            "current_page": current_page,
            "page_count": page_count,
            "start_index": (
                (current_page - 1) * PUBLIC_REPORT_PAGE_SIZE + 1 if total_reports else 0
            ),
            "end_index": min(current_page * PUBLIC_REPORT_PAGE_SIZE, total_reports),
        },
    )
