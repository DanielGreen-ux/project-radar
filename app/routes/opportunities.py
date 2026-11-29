from fastapi import APIRouter, Request, Depends, Query, HTTPException
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, or_, and_
from sqlalchemy.orm import selectinload

from app.database import get_session
from app.services.user_auth import get_request_user
from app.config import settings
from app.models import Opportunity, SavedOpportunity, Category, OpportunityStatus, ReportModeration, ReportType
from app.models.discussion_post_flag import FLAG_REASONS
from app.models.opportunity_discovery import OpportunityDiscoveryCandidate
from app.templates_config import templates
from app.services.listing_prose import split_description_facts
from app.services.link_policy import destination_rel, source_requires_followed_destination
from app.services.report_types import (
    REPORT_TYPE_FILTERS,
    REPORT_TYPE_LABELS,
    REPORT_TYPE_OPTIONS,
    normalized_report_type,
)
from app.services.times import relative_time
from app.services.opportunity_visibility import public_opportunity_clause

router = APIRouter(prefix="/opportunities", tags=["opportunities"])


STATUS_META = {
    "active":              {"label": "Active",           "color": "text-green-400 border-green-400/30 bg-green-400/10"},
    "needs_verification":  {"label": "Needs Verification","color": "text-yellow-400 border-yellow-400/30 bg-yellow-400/10"},
    "closed":              {"label": "Closed",           "color": "text-red-400 border-red-400/30 bg-red-400/10"},
    "high_risk":           {"label": "High Risk",        "color": "text-red-400 border-red-400/30 bg-red-400/10"},
    "information_only":    {"label": "Information Only", "color": "text-blue-400 border-blue-400/30 bg-blue-400/10"},
}

PER_PAGE = 12

PRIMARY_SLUGS = {"crypto", "airdrop", "referral", "jobs", "freelance", "course"}

def compute_risk_level(score):
    """Map a 0–10 risk_score to a label. Returns None if no score."""
    if score is None:
        return None
    if score <= 3:
        return "low"
    if score <= 7:
        return "medium"
    return "high"


@router.get("", response_class=HTMLResponse)
async def list_opportunities(
    request: Request,
    session: AsyncSession = Depends(get_session),
    category: str | None = Query(None),
    status: str | None = Query(None),
    risk_level: str | None = Query(None),
    sort: str = Query("newest"),
    q: str | None = Query(None),
    page: int = Query(1, ge=1),
):
    # --- Build the base query ---
    public_clause = public_opportunity_clause(Opportunity.id)
    query = (
        select(Opportunity)
        .options(selectinload(Opportunity.category))
        .where(public_clause)
    )
    count_query = select(func.count(Opportunity.id)).where(public_clause)

    # Category filter
    if category:
        query = query.join(Category).where(Category.slug == category)
        count_query = count_query.join(Category).where(Category.slug == category)

    # Status filter
    if status:
        try:
            status_enum = OpportunityStatus(status)
            query = query.where(Opportunity.status == status_enum)
            count_query = count_query.where(Opportunity.status == status_enum)
        except ValueError:
            pass

    # Risk level filter (derived from risk_score)
    if risk_level == "low":
        clause = or_(
            Opportunity.risk_score.is_(None),
            Opportunity.risk_score <= 3,
        )
        query = query.where(clause)
        count_query = count_query.where(clause)
    elif risk_level == "medium":
        clause = and_(
            Opportunity.risk_score >= 4,
            Opportunity.risk_score <= 7,
        )
        query = query.where(clause)
        count_query = count_query.where(clause)
    elif risk_level == "high":
        clause = Opportunity.risk_score >= 8
        query = query.where(clause)
        count_query = count_query.where(clause)

    # Text search
    if q and q.strip():
        term = f"%{q.strip().lower()}%"
        search_clause = or_(
            func.lower(Opportunity.name).like(term),
            func.lower(Opportunity.description).like(term),
        )
        query = query.where(search_clause)
        count_query = count_query.where(search_clause)

    # --- Total count ---
    total = (await session.execute(count_query)).scalar_one()

    # --- Sort ---
    if sort == "oldest":
        query = query.order_by(Opportunity.created_at.asc())
    elif sort == "name":
        query = query.order_by(func.lower(Opportunity.name).asc())
    else:
        query = query.order_by(Opportunity.created_at.desc())

    # --- Paginate ---
    offset = (page - 1) * PER_PAGE
    query = query.offset(offset).limit(PER_PAGE)
    result = await session.execute(query)
    opportunities = result.scalars().all()

    total_pages = max(1, (total + PER_PAGE - 1) // PER_PAGE)

    # --- Categories for filter pills ---
    cat_result = await session.execute(select(Category).order_by(Category.name))
    categories = cat_result.scalars().all()

    primary_cats = [c for c in categories if c.slug in PRIMARY_SLUGS]
    other_cats = [c for c in categories if c.slug not in PRIMARY_SLUGS]

    # Compute risk level per opportunity (for display in cards)
    risk_levels = {opp.id: compute_risk_level(opp.risk_score) for opp in opportunities}
    # Compute relative times and risk indicator counts for each card
    opp_times = {
        opp.id: relative_time(opp.updated_at or opp.created_at)
        for opp in opportunities
    }

    # Count risk indicators per opportunity (already loaded? no — need to load)
    # We need to count without triggering N+1. Let's do a single grouped query.
    from app.models import RiskIndicator
    opp_ids = [opp.id for opp in opportunities]
    risk_counts = {}
    if opp_ids:
        count_result = await session.execute(
            select(RiskIndicator.opportunity_id, func.count(RiskIndicator.id))
            .where(RiskIndicator.opportunity_id.in_(opp_ids))
            .group_by(RiskIndicator.opportunity_id)
        )
        risk_counts = {row[0]: row[1] for row in count_result.all()}

    discovery_candidates: dict[int, OpportunityDiscoveryCandidate] = {}
    if opp_ids:
        discovery_result = await session.execute(
            select(OpportunityDiscoveryCandidate)
            .where(OpportunityDiscoveryCandidate.linked_opportunity_id.in_(opp_ids))
            .order_by(OpportunityDiscoveryCandidate.id.desc())
        )
        for candidate in discovery_result.scalars().all():
            if candidate.linked_opportunity_id not in discovery_candidates:
                discovery_candidates[candidate.linked_opportunity_id] = candidate
    return templates.TemplateResponse(
        "opportunities/list.html",
        {
            "request": request,
            "opportunities": opportunities,
            "status_meta": STATUS_META,
            "categories": categories,
            "primary_categories": primary_cats,
            "other_categories": other_cats,
            "total": total,
            "page": page,
            "total_pages": total_pages,
            "per_page": PER_PAGE,
            "selected_category": category,
            "selected_status": status,
            "selected_risk": risk_level,
            "selected_sort": sort,
            "search_query": q or "",
            "risk_levels": risk_levels,
            "opp_times": opp_times,
            "risk_counts": risk_counts,
            "discovery_candidates": discovery_candidates,
        },
    )


@router.get("/{slug}", response_class=HTMLResponse)
async def opportunity_detail(
    slug: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    result = await session.execute(
        select(Opportunity)
        .options(
            selectinload(Opportunity.category),
            selectinload(Opportunity.risk_indicators),
            selectinload(Opportunity.sources),
            selectinload(Opportunity.reports),
            selectinload(Opportunity.discussion_posts),
            selectinload(Opportunity.analysis_runs),
        )
        .where(Opportunity.slug == slug)
        .where(public_opportunity_clause(Opportunity.id))
    )
    opportunity = result.scalars().first()

    if not opportunity:
        raise HTTPException(status_code=404, detail="Opportunity not found")

    # Whether this visitor has saved the listing, for the button state. Skipped
    # entirely when signed out, so anonymous traffic costs no query.
    is_saved = False
    _viewer = get_request_user(request)
    if _viewer is not None and settings.accounts_enabled:
        is_saved = (
            await session.execute(
                select(SavedOpportunity.id).where(
                    SavedOpportunity.user_id == _viewer.id,
                    SavedOpportunity.opportunity_id == opportunity.id,
                )
            )
        ).scalar_one_or_none() is not None

    discovery_candidate = (
        await session.execute(
            select(OpportunityDiscoveryCandidate)
            .where(OpportunityDiscoveryCandidate.linked_opportunity_id == opportunity.id)
            .order_by(OpportunityDiscoveryCandidate.id.desc())
            .limit(1)
        )
    ).scalars().first()

    # Only show approved community reports publicly
    approved_reports = [
        r for r in opportunity.reports
        if r.moderation_state.value == "approved"
    ]
    approved_reports.sort(key=lambda r: r.created_at, reverse=True)

    total_approved = len(approved_reports)
    approved_reports = approved_reports[:3]

    # Same rule as reports: nothing public until a moderator approves it.
    discussion_posts = [
        p for p in opportunity.discussion_posts
        if p.moderation_state.value == "approved"
    ]
    discussion_posts.sort(key=lambda p: (p.created_at, p.id or 0))
    total_discussions = len(discussion_posts)
    discussion_posts_hidden = max(0, total_discussions - 10)
    discussion_posts = discussion_posts[:10]

    # Sort risk indicators by severity (high first)
    severity_order = {"high": 0, "medium": 1, "low": 2, "info": 3}
    sorted_risks = sorted(
        opportunity.risk_indicators,
        key=lambda r: severity_order.get(r.severity.value, 99),
    )

    # Provenance: every status on the page carries a date, so show where each
    # date comes from rather than an undated "verified" badge.
    latest_run = (
        max(opportunity.analysis_runs, key=lambda r: r.created_at)
        if opportunity.analysis_runs
        else None
    )
    analysis_checked_at = (
        latest_run.created_at if latest_run else opportunity.last_checked_at
    )
    official_checked_at = max(
        (
            s.last_checked_at
            for s in opportunity.sources
            if s.source_type.value == "official" and s.last_checked_at is not None
        ),
        default=None,
    )

    # Tiered link policy: a followed apply link is required only by sources whose
    # published terms demand it (currently Web3.Career). See app/services/link_policy.py.
    destination_follow_required = source_requires_followed_destination(
        [s.url for s in opportunity.sources]
    )

    return templates.TemplateResponse(
        "opportunities/detail.html",
        {
            "is_saved": is_saved,
            "request": request,
            "opp": opportunity,
            "status_meta": STATUS_META,
            "approved_reports": approved_reports,
            "discussion_posts": discussion_posts,
            "flag_reasons": FLAG_REASONS,
            "discussion_posts_hidden": discussion_posts_hidden,
            "total_discussions": total_discussions,
            "total_approved": total_approved,
            "report_type_labels": REPORT_TYPE_LABELS,
            "report_type_options": REPORT_TYPE_OPTIONS,
            "sorted_risks": sorted_risks,
            "latest_run": latest_run,
            "analysis_checked_at": analysis_checked_at,
            "official_checked_at": official_checked_at,
            "discovery_candidate": discovery_candidate,
            "destination_follow_required": destination_follow_required,
            "destination_rel": destination_rel(follow_required=destination_follow_required),
            "split_description_facts": split_description_facts,
        },
    )


@router.get("/{slug}/reports", response_class=HTMLResponse)
async def opportunity_reports(
    slug: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
    report_type: str | None = Query(None, alias="type"),
):
    result = await session.execute(
        select(Opportunity)
        .options(selectinload(Opportunity.reports))
        .where(Opportunity.slug == slug)
        .where(public_opportunity_clause(Opportunity.id))
    )
    opportunity = result.scalars().first()

    if not opportunity:
        raise HTTPException(status_code=404, detail="Opportunity not found")

    current_type = normalized_report_type(report_type)
    all_approved_reports = [
        report for report in opportunity.reports
        if report.moderation_state == ReportModeration.APPROVED
    ]
    approved_reports = [
        report for report in all_approved_reports
        if current_type == "all" or report.report_type == ReportType(current_type)
    ]
    approved_reports.sort(
        key=lambda report: (report.created_at, report.id or 0), reverse=True
    )

    return templates.TemplateResponse(
        "opportunities/reports.html",
        {
            "request": request,
            "opp": opportunity,
            "approved_reports": approved_reports,
            "total_approved": len(approved_reports),
            "current_type": current_type,
            "report_type_filters": REPORT_TYPE_FILTERS,
            "report_type_labels": REPORT_TYPE_LABELS,
        },
    )