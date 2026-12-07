from collections import defaultdict
from datetime import datetime, timezone
import time

from app.services.icons import fetch_favicon
from fastapi import APIRouter, Request, Depends, Form, Query, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select, func, or_, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_session
from app.models import (
    AdminUser,
    User,
    Opportunity,
    Category,
    CommunityReport,
    CommunityReportFlag,
    ReportModeration,
    ReportType,
    ModerationAuditEvent,
    ModerationSubjectType,
    OpportunityStatus,
    VerificationStatus,
    Source,
    SourceType,
    Submission,
    SubmissionKind,
    SubmissionStatus,
    ToolSuggestion,
    SubmissionAttachment,
    AttachmentStatus,
)
from app.models.opportunity_discovery import OpportunityDiscoveryCandidate
from app.models.opportunity_intake_candidate import OpportunityIntakeCandidate
from app.services.csrf import validate_csrf_token, CSRF_FORM_FIELD
from app.services.auth import (
    verify_password,
    create_session_token,
    current_admin,
    COOKIE_NAME,
    SESSION_LIFETIME_SECONDS,
)
from app.services.slugs import slugify
from app.services.notification_inbox import fan_out_publication_alerts, create_community_alert
from app.services.image_store import StorageError, delete_image, get_image
from app.services.discovery.publication import (
    candidate_for_opportunity,
    record_human_publication,
    require_candidate_publication_ready,
)
from app.services.discovery.review import candidate_audit_snapshot
from app.services.moderation_audit import (
    append_moderation_audit_event,
    MAX_MODERATION_REASON_LENGTH,
    PLATFORM_CORRECTION_STATUS_TO_SUBMISSION_STATUS,
    platform_correction_status_for_submission,
    record_community_report_status_change,
    record_platform_correction_request_status_change,
    record_community_report_flag_review,
)
from app.services.report_flags import REPORT_FLAG_REASON_LABELS
from app.services.tool_suggestion_review import (
    MAX_TOOL_SUGGESTION_NOTE_LENGTH,
    TOOL_SUGGESTION_STATUS_LABELS,
)
from app.services.report_types import (
    REPORT_TYPE_FILTERS,
    REPORT_TYPE_LABELS,
    normalized_report_type,
)
from app.services.reports import client_ip
from app.templates_config import templates
from app.models.discussion_post import DiscussionPost
from app.models.discussion_post_flag import DiscussionPostFlag, FLAG_REASONS
from app.models.enums import DiscussionModeration
from app.services.moderation_audit import record_discussion_post_status_change


router = APIRouter(prefix=settings.admin_url_prefix, tags=["admin"])


def _parse_manual_source_fields(
    source_name: str,
    official_url: str,
    source_last_checked_date: str,
) -> tuple[str | None, str | None, datetime | None, str | None]:
    """Validate the optional, human-entered official-source provenance fields.

    A date-only check is stored at noon UTC as a date marker; it is not a
    timestamp of the exact time the source was reviewed.
    """
    clean_name = source_name.strip()
    clean_url = official_url.strip()
    clean_date = source_last_checked_date.strip()
    if not clean_name and not clean_date:
        return None, None, None, None
    if not clean_name or not clean_url or not clean_date:
        return None, None, None, "Provide the official source name, URL, and last-checked date together."
    if len(clean_name) > 200:
        return None, None, None, "Official source name must be 200 characters or fewer."
    try:
        checked_at = datetime.strptime(clean_date, "%Y-%m-%d").replace(
            hour=12, tzinfo=timezone.utc
        )
    except ValueError:
        return None, None, None, "Enter a valid last-checked date."
    if checked_at.date() > datetime.now(timezone.utc).date():
        return None, None, None, "Last-checked date cannot be in the future."
    return clean_name, clean_url, checked_at, None


async def _manual_official_source(session: AsyncSession, opportunity_id: int) -> Source | None:
    result = await session.execute(
        select(Source)
        .where(
            Source.opportunity_id == opportunity_id,
            Source.source_type == SourceType.OFFICIAL,
        )
        .order_by(Source.id.asc())
    )
    return result.scalars().first()


async def _intake_candidate_for_opportunity(
    session: AsyncSession, opportunity_id: int, *, lock: bool = False
) -> OpportunityIntakeCandidate | None:
    query = (
        select(OpportunityIntakeCandidate)
        .where(OpportunityIntakeCandidate.linked_opportunity_id == opportunity_id)
        .order_by(OpportunityIntakeCandidate.id.desc())
        .limit(1)
    )
    if lock:
        query = query.with_for_update()
    return (await session.execute(query)).scalars().first()


# ---------------------------------------------------------------------------
# CSRF
#
# All console state-changing endpoints are plain HTML form POSTs, so a valid
# token is required. Rejecting with 403 rather than silently redirecting makes
# a broken form obvious during development instead of failing quietly.
# ---------------------------------------------------------------------------

async def verify_csrf(request: Request) -> None:
    form = await request.form()
    if not validate_csrf_token(
        form.get(CSRF_FORM_FIELD), request.state.csrf_nonce
    ):
        raise HTTPException(
            status_code=403,
            detail="Your session expired or the form was not submitted from Radar. Reload the page and try again.",
        )


# ---------------------------------------------------------------------------
# Login throttle
#
# Login was previously unlimited, so the console could be brute-forced at
# whatever rate the attacker liked. Counts failures per client IP and per
# attempted username, whichever is hit first.
#
# In-memory and therefore per worker, matching the checker limiter. A shared
# store (Redis) is needed once more than one worker runs.
# ---------------------------------------------------------------------------
LOGIN_MAX_FAILURES = 5
LOGIN_WINDOW_SECONDS = 15 * 60
_login_failures: dict[str, list[float]] = defaultdict(list)


def _login_key(request: Request, username: str) -> str:
    ip = client_ip(request)
    return f"{ip}|{username.strip().lower()}"


def _recent_failures(key: str) -> int:
    now = time.time()
    _login_failures[key] = [t for t in _login_failures[key] if now - t < LOGIN_WINDOW_SECONDS]
    return len(_login_failures[key])


def _record_failure(key: str) -> None:
    _login_failures[key].append(time.time())


def _clear_failures(key: str) -> None:
    _login_failures.pop(key, None)

# ---------- Login / Logout ----------

@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    return templates.TemplateResponse(
        "admin/login.html",
        {"request": request, "error": None},
    )


@router.post("/login", response_class=HTMLResponse)
async def login_submit(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    session: AsyncSession = Depends(get_session),
    _csrf: None = Depends(verify_csrf),
):
    throttle_key = _login_key(request, username)
    if _recent_failures(throttle_key) >= LOGIN_MAX_FAILURES:
        return templates.TemplateResponse(
            "admin/login.html",
            {
                "request": request,
                "error": "Too many failed sign-in attempts. Please try again in 15 minutes.",
            },
            status_code=429,
        )

    result = await session.execute(
        select(AdminUser).where(AdminUser.username == username)
    )
    admin = result.scalars().first()

    if not admin or not verify_password(password, admin.password_hash):
        _record_failure(throttle_key)
        return templates.TemplateResponse(
            "admin/login.html",
            {"request": request, "error": "Invalid credentials."},
            status_code=401,
        )

    _clear_failures(throttle_key)

    if not admin.is_active:
        return templates.TemplateResponse(
            "admin/login.html",
            {"request": request, "error": "Account is disabled."},
            status_code=403,
        )

    # Update last_login_at
    from datetime import datetime, timezone
    admin.last_login_at = datetime.now(timezone.utc)
    session.add(admin)
    await session.commit()

    # Set session cookie
    token = create_session_token(admin.id, admin.username)
    response = RedirectResponse(url=f"{settings.admin_url_prefix}/", status_code=303)
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=SESSION_LIFETIME_SECONDS,
        httponly=True,
        samesite="lax",
        secure=settings.is_production,  # HTTPS-only cookie outside dev
        path="/",
    )
    return response


@router.get("/logout")
async def logout():
    response = RedirectResponse(url=f"{settings.admin_url_prefix}/login", status_code=303)
    response.delete_cookie(COOKIE_NAME, path="/")
    return response


# ---------- Dashboard (stub for now) ----------

@router.get("/", response_class=HTMLResponse)
async def dashboard(
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
):
    from app.models import AnalysisRun

    # Counts
    async def count(model, *where):
        q = select(model)
        for clause in where:
            q = q.where(clause)
        result = await session.execute(q)
        return len(result.scalars().all())

    total_opportunities = await count(Opportunity)
    active_opportunities = await count(Opportunity, Opportunity.status == OpportunityStatus.ACTIVE)
    under_review = await count(Opportunity, Opportunity.status == OpportunityStatus.NEEDS_VERIFICATION)
    pending_reports = await count(CommunityReport, CommunityReport.moderation_state == ReportModeration.PENDING)
    pending_tool_suggestions_result = await session.execute(
        select(func.count(ToolSuggestion.id)).where(ToolSuggestion.status == "pending")
    )
    pending_tool_suggestions = pending_tool_suggestions_result.scalar_one()
    total_reports = await count(CommunityReport)
    total_analyses = await count(AnalysisRun)

    # Recent opportunities
    recent_opps_result = await session.execute(
        select(Opportunity).order_by(Opportunity.created_at.desc()).limit(5)
    )
    recent_opps = recent_opps_result.scalars().all()

    # Recent pending reports + their opportunities
    recent_reports_result = await session.execute(
        select(CommunityReport)
        .where(CommunityReport.moderation_state == ReportModeration.PENDING)
        .order_by(CommunityReport.created_at.desc())
        .limit(5)
    )
    recent_reports = recent_reports_result.scalars().all()

    # Look up opportunity names for the recent reports
    opp_ids = {r.opportunity_id for r in recent_reports}
    opp_map = {}
    if opp_ids:
        opp_result = await session.execute(
            select(Opportunity).where(Opportunity.id.in_(opp_ids))
        )
        for opp in opp_result.scalars().all():
            opp_map[opp.id] = opp

    return templates.TemplateResponse(
        "admin/dashboard.html",
        {
            "request": request,
            "admin": admin,
            "stats": {
                "total_opportunities": total_opportunities,
                "active_opportunities": active_opportunities,
                "under_review": under_review,
                "pending_reports": pending_reports,
                "pending_tool_suggestions": pending_tool_suggestions,
                "total_reports": total_reports,
                "total_analyses": total_analyses,
            },
            "recent_opps": recent_opps,
            "recent_reports": recent_reports,
            "opp_map": opp_map,
        },
    )

# ---------- Moderation Queue ----------

@router.get("/reports", response_class=HTMLResponse)
async def reports_list(
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    status: str = "pending",
    report_type: str | None = Query(None, alias="type"),
):
    valid_statuses = {
        "pending": ReportModeration.PENDING,
        "approved": ReportModeration.APPROVED,
        "rejected": ReportModeration.REJECTED,
        "flagged": ReportModeration.FLAGGED,
        "removed": ReportModeration.REMOVED,
    }
    current_filter = status if status in valid_statuses else "pending"
    current_type = normalized_report_type(report_type)
    selected_report_type = ReportType(current_type) if current_type != "all" else None

    query = select(CommunityReport).order_by(CommunityReport.created_at.desc()).limit(200)
    if selected_report_type is not None:
        query = query.where(CommunityReport.report_type == selected_report_type)
    if current_filter == "flagged":
        open_flag_report_ids = (
            select(CommunityReportFlag.report_id)
            .where(CommunityReportFlag.reviewed_at.is_(None))
            .distinct()
        )
        # New flags are a review queue, not a moderation state: they leave the
        # report approved and public. Include the legacy FLAGGED state for any
        # older records that predate the separate flag workflow.
        query = query.where(
            or_(
                CommunityReport.moderation_state == ReportModeration.FLAGGED,
                CommunityReport.id.in_(open_flag_report_ids),
            )
        )
    else:
        query = query.where(
            CommunityReport.moderation_state == valid_statuses[current_filter]
        )

    reports = (await session.execute(query)).scalars().all()

    # Fetch related opportunity names.
    opp_ids = {report.opportunity_id for report in reports}
    opportunities_map = {}
    if opp_ids:
        opp_result = await session.execute(
            select(Opportunity).where(Opportunity.id.in_(opp_ids))
        )
        for opportunity in opp_result.scalars().all():
            opportunities_map[opportunity.id] = opportunity

    report_ids = [report.id for report in reports if report.id is not None]
    audit_history: dict[int, list[ModerationAuditEvent]] = defaultdict(list)
    flags_by_report: dict[int, list[CommunityReportFlag]] = defaultdict(list)
    open_flag_counts: dict[int, int] = defaultdict(int)
    flag_audit_history: dict[int, list[ModerationAuditEvent]] = defaultdict(list)
    if report_ids:
        history_result = await session.execute(
            select(ModerationAuditEvent)
            .where(
                ModerationAuditEvent.subject_type == ModerationSubjectType.COMMUNITY_REPORT.value,
                ModerationAuditEvent.subject_id.in_(report_ids),
            )
            .order_by(ModerationAuditEvent.created_at.asc(), ModerationAuditEvent.id.asc())
        )
        for event in history_result.scalars().all():
            audit_history[event.subject_id].append(event)

        flag_result = await session.execute(
            select(CommunityReportFlag)
            .where(CommunityReportFlag.report_id.in_(report_ids))
            .order_by(CommunityReportFlag.created_at.asc(), CommunityReportFlag.id.asc())
        )
        flags = flag_result.scalars().all()
        flag_ids = [flag.id for flag in flags if flag.id is not None]
        for flag in flags:
            flags_by_report[flag.report_id].append(flag)
            if flag.reviewed_at is None:
                open_flag_counts[flag.report_id] += 1

        if flag_ids:
            flag_events = await session.execute(
                select(ModerationAuditEvent)
                .where(
                    ModerationAuditEvent.subject_type
                    == ModerationSubjectType.COMMUNITY_REPORT_FLAG.value,
                    ModerationAuditEvent.subject_id.in_(flag_ids),
                )
                .order_by(ModerationAuditEvent.created_at.asc(), ModerationAuditEvent.id.asc())
            )
            for event in flag_events.scalars().all():
                flag_audit_history[event.subject_id].append(event)

    # Counts per tab. The flag count is distinct reports awaiting human review;
    # a report with several account flags appears once in the queue.
    counts = {}
    for state in ["pending", "approved", "rejected", "flagged", "removed"]:
        if state == "flagged":
            count_query = (
                select(func.count(func.distinct(CommunityReport.id)))
                .select_from(CommunityReport)
                .outerjoin(
                    CommunityReportFlag,
                    and_(
                        CommunityReportFlag.report_id == CommunityReport.id,
                        CommunityReportFlag.reviewed_at.is_(None),
                    ),
                )
                .where(
                    or_(
                        CommunityReport.moderation_state == ReportModeration.FLAGGED,
                        CommunityReportFlag.id.is_not(None),
                    )
                )
            )
        else:
            count_query = select(func.count(CommunityReport.id)).where(
                CommunityReport.moderation_state == valid_statuses[state]
            )
        if selected_report_type is not None:
            count_query = count_query.where(
                CommunityReport.report_type == selected_report_type
            )
        count_result = await session.execute(count_query)
        counts[state] = count_result.scalar_one()

    return templates.TemplateResponse(
        "admin/reports.html",
        {
            "request": request,
            "admin": admin,
            "reports": reports,
            "opportunities_map": opportunities_map,
            "audit_history": audit_history,
            "flags_by_report": flags_by_report,
            "open_flag_counts": open_flag_counts,
            "flag_audit_history": flag_audit_history,
            "flag_reason_labels": REPORT_FLAG_REASON_LABELS,
            "current_filter": current_filter,
            "current_type": current_type,
            "report_type_filters": REPORT_TYPE_FILTERS,
            "report_type_labels": REPORT_TYPE_LABELS,
            "counts": counts,
        },
    )


async def _record_admin_report_transition(
    session: AsyncSession,
    report: CommunityReport,
    new_status: ReportModeration,
    admin: AdminUser,
    reason: str,
) -> None:
    try:
        record_community_report_status_change(
            session,
            report,
            new_status,
            actor=f"admin:{admin.username}",
            reason=reason,
        )
        try:
            await create_community_alert(session, reporter_id=report.user_id, report_id=report.id)
        except Exception:
            import logging as _logging
            _logging.getLogger(__name__).exception("Could not create the community notification")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/reports/{report_id}/approve")
async def approve_report(
    report_id: int,
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    reason: str = Form(""),
    _csrf: None = Depends(verify_csrf),
):
    result = await session.execute(
        select(CommunityReport).where(CommunityReport.id == report_id).with_for_update()
    )
    report = result.scalars().first()
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    if report.moderation_state not in {ReportModeration.PENDING, ReportModeration.FLAGGED}:
        raise HTTPException(status_code=409, detail="Only pending or flagged reports can be approved.")

    await _record_admin_report_transition(
        session, report, ReportModeration.APPROVED, admin, reason
    )
    await session.commit()

    return RedirectResponse(
url=f"{settings.admin_url_prefix}/reports?status=approved",
        status_code=303,
    )


@router.post("/reports/{report_id}/reject")
async def reject_report(
    report_id: int,
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    reason: str = Form(""),
    _csrf: None = Depends(verify_csrf),
):
    result = await session.execute(
        select(CommunityReport).where(CommunityReport.id == report_id).with_for_update()
    )
    report = result.scalars().first()
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    if report.moderation_state not in {ReportModeration.PENDING, ReportModeration.FLAGGED}:
        raise HTTPException(status_code=409, detail="Only pending or flagged reports can be rejected.")

    await _record_admin_report_transition(
        session, report, ReportModeration.REJECTED, admin, reason
    )
    await session.commit()

    return RedirectResponse(
url=f"{settings.admin_url_prefix}/reports?status=rejected",
        status_code=303,
    )


@router.post("/reports/{report_id}/flags/review")
async def review_report_flags(
    report_id: int,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    reason: str = Form(""),
    _csrf: None = Depends(verify_csrf),
):
    report = await session.get(CommunityReport, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")

    review_reason = (reason or "").strip()
    if not review_reason:
        raise HTTPException(status_code=422, detail="A reason is required to close report flags.")
    if len(review_reason) > MAX_MODERATION_REASON_LENGTH:
        raise HTTPException(status_code=422, detail="The review reason is too long.")

    pending_flags = (
        await session.execute(
            select(CommunityReportFlag)
            .where(CommunityReportFlag.report_id == report_id)
            .where(CommunityReportFlag.reviewed_at.is_(None))
            .order_by(CommunityReportFlag.created_at.asc(), CommunityReportFlag.id.asc())
            .with_for_update()
        )
    ).scalars().all()
    if not pending_flags:
        raise HTTPException(status_code=409, detail="There are no open flags for this report.")

    for flag in pending_flags:
        try:
            record_community_report_flag_review(
                session,
                flag,
                actor=f"admin:{admin.username}",
                reason=review_reason,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    await session.commit()
    return RedirectResponse(
        url=f"{settings.admin_url_prefix}/reports?status=flagged&reviewed=1",
        status_code=303,
    )


@router.post("/reports/{report_id}/remove")
async def remove_report(
    report_id: int,
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    reason: str = Form(""),
    _csrf: None = Depends(verify_csrf),
):
    result = await session.execute(
        select(CommunityReport).where(CommunityReport.id == report_id).with_for_update()
    )
    report = result.scalars().first()
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    if report.moderation_state != ReportModeration.APPROVED:
        raise HTTPException(status_code=409, detail="Only a published report can be removed.")

    await _record_admin_report_transition(
        session, report, ReportModeration.REMOVED, admin, reason
    )
    # Removing a published report is a human decision. Close any outstanding
    # flags with that same reason; flag submission itself never hides content.
    removal_reason = (reason or "").strip()
    pending_flags = (
        await session.execute(
            select(CommunityReportFlag)
            .where(CommunityReportFlag.report_id == report_id)
            .where(CommunityReportFlag.reviewed_at.is_(None))
            .order_by(CommunityReportFlag.created_at.asc(), CommunityReportFlag.id.asc())
            .with_for_update()
        )
    ).scalars().all()
    for flag in pending_flags:
        record_community_report_flag_review(
            session, flag, actor=f"admin:{admin.username}", reason=removal_reason
        )
    await session.commit()

    return RedirectResponse(
        url=f"{settings.admin_url_prefix}/reports?status=removed",
        status_code=303,
    )

# ---------- Opportunity CRUD ----------

@router.get("/opportunities", response_class=HTMLResponse)
async def opportunities_list(
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    status: str = "all",
    q: str = "",
):
    query = (
        select(Opportunity)
        .order_by(Opportunity.created_at.desc())
        .limit(200)
    )

    if status != "all":
        try:
            status_enum = OpportunityStatus(status)
            query = query.where(Opportunity.status == status_enum)
        except ValueError:
            pass

    if q.strip():
        term = f"%{q.strip().lower()}%"
        query = query.where(
            or_(
                func.lower(Opportunity.name).like(term),
                func.lower(Opportunity.slug).like(term),
            )
        )

    result = await session.execute(query)
    opportunities = result.scalars().all()

    # Counts for tabs
    counts = {"all": 0}
    for state in OpportunityStatus:
        c = await session.execute(
            select(Opportunity).where(Opportunity.status == state)
        )
        counts[state.value] = len(c.scalars().all())
    counts["all"] = sum(counts.values())

    return templates.TemplateResponse(
        "admin/opportunities_list.html",
        {
            "request": request,
            "admin": admin,
            "opportunities": opportunities,
            "counts": counts,
            "current_filter": status,
            "search_query": q,
        },
    )


@router.get("/opportunities/new", response_class=HTMLResponse)
async def opportunity_new_page(
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
):
    cats = await session.execute(select(Category).order_by(Category.name))
    categories = cats.scalars().all()

    # Look up the queue item by ID rather than trusting editable name/URL query
    # parameters. Once created, the draft is linked back to this submission.
    source_submission = None
    source_submission_id = request.query_params.get("submission")
    form_data = {}
    if source_submission_id:
        try:
            source_id = int(source_submission_id)
        except ValueError:
            raise HTTPException(status_code=404, detail="Suggestion not found")
        source_submission = (
            await session.execute(
                select(Submission).where(Submission.id == source_id)
            )
        ).scalars().first()
        if (
            not source_submission
            or source_submission.kind != SubmissionKind.OPPORTUNITY
            or source_submission.status == SubmissionStatus.REJECTED
        ):
            raise HTTPException(status_code=404, detail="Suggestion not found")
        if source_submission.related_opportunity_id:
            return RedirectResponse(
                url=f"{settings.admin_url_prefix}/opportunities/{source_submission.related_opportunity_id}/edit",
                status_code=303,
            )
        form_data = {
            "name": source_submission.proposed_name or "",
            "official_url": source_submission.proposed_url or "",
            "status": OpportunityStatus.NEEDS_VERIFICATION.value,
            "verification_status": VerificationStatus.UNVERIFIED.value,
        }

    return templates.TemplateResponse(
        "admin/opportunity_form.html",
        {
            "request": request,
            "admin": admin,
            "categories": categories,
            "opportunity": None,
            "statuses": list(OpportunityStatus),
            "verifications": list(VerificationStatus),
            "error": None,
            "form_data": form_data,
            "manual_source": None,
            "source_submission": source_submission,
            "source_submission_id": source_submission.id if source_submission else None,
        },
    )


@router.post("/opportunities/new", response_class=HTMLResponse)
async def opportunity_new_submit(
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    name: str = Form(...),
    description: str = Form(...),
    official_url: str = Form(""),
    source_name: str = Form(""),
    source_last_checked_date: str = Form(""),
    fetch_favicon_on_save: str = Form(""),
    how_it_works: str = Form(""),
    requirements: str = Form(""),
    reward_info: str = Form(""),
    category_id: str = Form(""),
    status: str = Form("needs_verification"),
    verification_status: str = Form("unverified"),
    risk_score: str = Form(""),
    is_free: str = Form(""),
    requires_deposit: str = Form(""),
    icon_url: str = Form(""),
    requires_kyc: str = Form(""),
    source_submission_id: int | None = Form(None),
    _csrf: None = Depends(verify_csrf),
):
    errors = []
    source_submission = None
    if source_submission_id is not None:
        source_submission = (
            await session.execute(
                select(Submission).where(Submission.id == source_submission_id)
            )
        ).scalars().first()
        if (
            not source_submission
            or source_submission.kind != SubmissionKind.OPPORTUNITY
            or source_submission.status == SubmissionStatus.REJECTED
        ):
            errors.append("The source opportunity suggestion could not be found or was rejected.")
            source_submission = None
            source_submission_id = None
        elif source_submission.related_opportunity_id:
            raise HTTPException(status_code=409, detail="A draft already exists for this suggestion.")

    source_name_clean, source_url_clean, source_checked_at, source_error = _parse_manual_source_fields(
        source_name, official_url, source_last_checked_date
    )
    if source_error:
        errors.append(source_error)

    if not name.strip():
        errors.append("Name is required.")
    if not description.strip():
        errors.append("Description is required.")

    cat_id_int = None
    if category_id.strip():
        try:
            cat_id_int = int(category_id)
        except ValueError:
            errors.append("Invalid category.")

    try:
        status_enum = OpportunityStatus(status)
    except ValueError:
        errors.append("Invalid status.")
        status_enum = OpportunityStatus.NEEDS_VERIFICATION

    try:
        verification_enum = VerificationStatus(verification_status)
    except ValueError:
        verification_enum = VerificationStatus.UNVERIFIED

    # A suggestion import is always a draft at this step. Publishing or
    # verifying it requires a separate, deliberate edit after review.
    if source_submission:
        status_enum = OpportunityStatus.NEEDS_VERIFICATION
        verification_enum = VerificationStatus.UNVERIFIED

    risk_score_int = None
    if risk_score.strip():
        try:
            risk_score_int = int(risk_score)
            if risk_score_int < 0 or risk_score_int > 10:
                errors.append("Risk score must be between 0 and 10.")
        except ValueError:
            errors.append("Risk score must be a number.")

    base_slug = slugify(name)
    slug = base_slug
    n = 2
    while True:
        existing = await session.execute(
            select(Opportunity).where(Opportunity.slug == slug)
        )
        if not existing.scalars().first():
            break
        slug = f"{base_slug}-{n}"
        n += 1

    if errors:
        cats = await session.execute(select(Category).order_by(Category.name))
        categories = cats.scalars().all()
        return templates.TemplateResponse(
            "admin/opportunity_form.html",
            {
                "request": request,
                "admin": admin,
                "categories": categories,
                "opportunity": None,
                "statuses": list(OpportunityStatus),
                "verifications": list(VerificationStatus),
                "error": " ".join(errors),
                "manual_source": None,
                "form_data": {
                    "name": name,
                    "description": description,
                    "official_url": official_url,
                    "source_name": source_name,
                    "source_last_checked_date": source_last_checked_date,
                    "fetch_favicon_on_save": fetch_favicon_on_save == "1",
                    "how_it_works": how_it_works,
                    "requirements": requirements,
                    "reward_info": reward_info,
                    "category_id": cat_id_int,
                    "status": status_enum.value,
                    "verification_status": verification_enum.value,
                    "risk_score": risk_score,
                    "is_free": bool(is_free),
                    "requires_deposit": bool(requires_deposit),
                    "requires_kyc": bool(requires_kyc),
                },
                "source_submission": source_submission,
                "source_submission_id": source_submission.id if source_submission else None,
            },
            status_code=400,
        )

    icon_url_value = None
    clean_official = official_url.strip()
    if clean_official and fetch_favicon_on_save == "1" and not icon_url.strip():
        try:
            icon_url_value = await fetch_favicon(clean_official)
        except Exception:
            icon_url_value = None
    opp = Opportunity(
        name=name.strip(),
        slug=slug,
        description=description.strip(),
        official_url=official_url.strip() or None,
        how_it_works=how_it_works.strip() or None,
        requirements=requirements.strip() or None,
        reward_info=reward_info.strip() or None,
        category_id=cat_id_int,
        status=status_enum,
        verification_status=verification_enum,
        risk_score=risk_score_int,
        is_free=bool(is_free),
        requires_deposit=bool(requires_deposit),
        icon_url=(icon_url.strip() or icon_url_value),
        requires_kyc=bool(requires_kyc) if requires_kyc else None,
        verified_at=(
            datetime.now(timezone.utc)
            if verification_enum
            in (VerificationStatus.VERIFIED, VerificationStatus.PARTIALLY_VERIFIED)
            else None
        ),
        # Who published this. Carried across from the submission that produced
        # it, so the contributor can be shown next to their listing and the
        # Publisher role means something. Null for admin-created and discovered
        # listings, which have no person behind them - showing a name there
        # would be a false claim about who stands behind it.
        created_by_user_id=(
            source_submission.user_id if source_submission else None
        ),
    )
    session.add(opp)
    await session.flush()

    if source_name_clean and source_url_clean and source_checked_at:
        session.add(
            Source(
                opportunity_id=opp.id,
                source_type=SourceType.OFFICIAL,
                url=source_url_clean,
                title=source_name_clean,
                notes=None,
                is_verified=True,
                last_checked_at=source_checked_at,
                created_at=datetime.now(timezone.utc),
            )
        )

    if source_submission:
        source_submission.related_opportunity_id = opp.id
        source_submission.status = SubmissionStatus.ACTIONED
        source_submission.handled_by = admin.username
        source_submission.updated_at = datetime.now(timezone.utc)
        note = f"Draft created: {opp.slug} (needs verification)."
        source_submission.admin_note = "\n".join(
            part for part in [source_submission.admin_note, note] if part
        )[-1000:]
        session.add(source_submission)

    await session.commit()
    await session.refresh(opp)

    return RedirectResponse(
        url=f"{settings.admin_url_prefix}/opportunities/{opp.id}/edit?created=1",
        status_code=303,
    )


@router.get("/opportunities/{opp_id}/edit", response_class=HTMLResponse)
async def opportunity_edit_page(
    opp_id: int,
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    created: str = "",
):
    result = await session.execute(
        select(Opportunity).where(Opportunity.id == opp_id)
    )
    opp = result.scalars().first()
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    manual_source = await _manual_official_source(session, opp.id)

    cats = await session.execute(select(Category).order_by(Category.name))
    categories = cats.scalars().all()
    discovery_candidate = await candidate_for_opportunity(session, opp.id)
    intake_candidate = await _intake_candidate_for_opportunity(session, opp.id)

    return templates.TemplateResponse(
        "admin/opportunity_form.html",
        {
            "request": request,
            "admin": admin,
            "categories": categories,
            "opportunity": opp,
            "manual_source": manual_source,
            "form_data": {},
            "statuses": list(OpportunityStatus),
            "verifications": list(VerificationStatus),
            "error": None,
            "created": created == "1",
            "discovery_candidate": discovery_candidate,
            "intake_candidate": intake_candidate,
        },
    )


@router.post("/opportunities/{opp_id}/edit", response_class=HTMLResponse)
async def opportunity_edit_submit(
    opp_id: int,
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    name: str = Form(...),
    slug: str = Form(...),
    description: str = Form(...),
    official_url: str = Form(""),
    source_name: str = Form(""),
    source_last_checked_date: str = Form(""),
    fetch_favicon_on_save: str = Form(""),
    how_it_works: str = Form(""),
    requirements: str = Form(""),
    reward_info: str = Form(""),
    category_id: str = Form(""),
    status: str = Form("needs_verification"),
    verification_status: str = Form("unverified"),
    risk_score: str = Form(""),
    is_free: str = Form(""),
    requires_deposit: str = Form(""),
    icon_url: str = Form(""),
    requires_kyc: str = Form(""),
    _csrf: None = Depends(verify_csrf),
):
    result = await session.execute(
        select(Opportunity).where(Opportunity.id == opp_id)
    )
    opp = result.scalars().first()
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    previous_opportunity_status = opp.status
    manual_source = await _manual_official_source(session, opp.id)
    discovery_candidate = await candidate_for_opportunity(session, opp.id)
    intake_candidate = await _intake_candidate_for_opportunity(session, opp.id, lock=True)

    # Slug must be non-empty; auto-generate if blank
    clean_slug = slugify(slug) if slug.strip() else slugify(name)

    # Slug uniqueness check (excluding current)
    dupe = await session.execute(
        select(Opportunity)
        .where(Opportunity.slug == clean_slug)
        .where(Opportunity.id != opp_id)
    )
    if dupe.scalars().first():
        cats = await session.execute(select(Category).order_by(Category.name))
        return templates.TemplateResponse(
            "admin/opportunity_form.html",
            {
                "request": request,
                "admin": admin,
                "categories": cats.scalars().all(),
                "opportunity": opp,
                "manual_source": manual_source,
                "form_data": {
                    "name": name,
                    "slug": slug,
                    "description": description,
                    "official_url": official_url,
                    "source_name": source_name,
                    "source_last_checked_date": source_last_checked_date,
                    "fetch_favicon_on_save": fetch_favicon_on_save == "1",
                    "how_it_works": how_it_works,
                    "requirements": requirements,
                    "reward_info": reward_info,
                    "category_id": category_id,
                    "status": status,
                    "verification_status": verification_status,
                    "risk_score": risk_score,
                    "is_free": bool(is_free),
                    "requires_deposit": bool(requires_deposit),
                    "requires_kyc": bool(requires_kyc),
                    "icon_url": icon_url,
                },
                "discovery_candidate": discovery_candidate,
                "intake_candidate": intake_candidate,
                "created": False,
                "statuses": list(OpportunityStatus),
                "verifications": list(VerificationStatus),
                "error": f"Slug '{clean_slug}' is already used.",
            },
            status_code=400,
        )

    try:
        status_enum = OpportunityStatus(status)
    except ValueError:
        status_enum = OpportunityStatus.NEEDS_VERIFICATION

    try:
        verification_enum = VerificationStatus(verification_status)
    except ValueError:
        verification_enum = VerificationStatus.UNVERIFIED

    risk_score_int = None
    if risk_score.strip():
        try:
            risk_score_int = int(risk_score)
            risk_score_int = max(0, min(10, risk_score_int))
        except ValueError:
            risk_score_int = None

    cat_id_int = None
    if category_id.strip():
        try:
            cat_id_int = int(category_id)
        except ValueError:
            cat_id_int = None

    source_name_clean, source_url_clean, source_checked_at, source_error = _parse_manual_source_fields(
        source_name, official_url, source_last_checked_date
    )
    if source_error:
        cats = await session.execute(select(Category).order_by(Category.name))
        return templates.TemplateResponse(
            "admin/opportunity_form.html",
            {
                "request": request,
                "admin": admin,
                "categories": cats.scalars().all(),
                "opportunity": opp,
                "manual_source": manual_source,
                "form_data": {
                    "name": name,
                    "slug": slug,
                    "description": description,
                    "official_url": official_url,
                    "source_name": source_name,
                    "source_last_checked_date": source_last_checked_date,
                    "fetch_favicon_on_save": fetch_favicon_on_save == "1",
                    "how_it_works": how_it_works,
                    "requirements": requirements,
                    "reward_info": reward_info,
                    "category_id": category_id,
                    "status": status,
                    "verification_status": verification_status,
                    "risk_score": risk_score,
                    "is_free": bool(is_free),
                    "requires_deposit": bool(requires_deposit),
                    "requires_kyc": bool(requires_kyc),
                    "icon_url": icon_url,
                },
                "statuses": list(OpportunityStatus),
                "verifications": list(VerificationStatus),
                "error": source_error,
                "created": False,
                "discovery_candidate": discovery_candidate,
                "intake_candidate": intake_candidate,
            },
            status_code=400,
        )

    # A favicon request occurs only after explicit opt-in, and a manually
    # supplied icon URL takes precedence without any fetch.
    clean_official = official_url.strip()
    if intake_candidate:
        allowed_destinations = {intake_candidate.destination_url}
        if intake_candidate.approved_destination_url:
            allowed_destinations.add(intake_candidate.approved_destination_url)
        if clean_official not in allowed_destinations:
            raise HTTPException(
                status_code=409,
                detail="A generic intake draft must use either its current candidate destination or its previously approved destination.",
            )
        if source_name_clean and (
            source_name_clean != intake_candidate.source_name
            or source_url_clean != intake_candidate.source_url
        ):
            raise HTTPException(
                status_code=409,
                detail="A generic intake draft must retain its staged official-source attribution.",
            )
        if status_enum == OpportunityStatus.ACTIVE and opp.status != OpportunityStatus.ACTIVE:
            raise HTTPException(
                status_code=409,
                detail="Use the explicit generic intake review approval action before making this draft Active.",
            )
    if (
        fetch_favicon_on_save == "1"
        and clean_official
        and not icon_url.strip()
        and not discovery_candidate
        and not intake_candidate
    ):
        try:
            fetched = await fetch_favicon(clean_official)
            if fetched:
                opp.icon_url = fetched
        except Exception:
            pass  # keep the existing icon_url on failure

    if icon_url.strip():
        opp.icon_url = icon_url.strip()
    opp.name = name.strip()
    opp.slug = clean_slug
    opp.description = description.strip()
    opp.official_url = official_url.strip() or None
    opp.how_it_works = how_it_works.strip() or None
    opp.requirements = requirements.strip() or None
    opp.reward_info = reward_info.strip() or None
    opp.category_id = cat_id_int
    opp.status = status_enum
    if verification_enum != opp.verification_status:
        # Stamp only when the verification verdict actually changes, so an
        # unrelated description edit does not look like a re-verification.
        opp.verified_at = (
            datetime.now(timezone.utc)
            if verification_enum
            in (VerificationStatus.VERIFIED, VerificationStatus.PARTIALLY_VERIFIED)
            else None
        )
    opp.verification_status = verification_enum
    opp.risk_score = risk_score_int
    opp.is_free = bool(is_free)
    opp.requires_deposit = bool(requires_deposit)
    opp.requires_kyc = bool(requires_kyc) if requires_kyc else None
    opp.updated_at = datetime.now(timezone.utc)

    if source_name_clean and source_url_clean and source_checked_at:
        if manual_source:
            manual_source.title = source_name_clean
            manual_source.url = source_url_clean
            manual_source.last_checked_at = source_checked_at
            manual_source.is_verified = True
            session.add(manual_source)
        else:
            session.add(
                Source(
                    opportunity_id=opp.id,
                    source_type=SourceType.OFFICIAL,
                    url=source_url_clean,
                    title=source_name_clean,
                    notes=None,
                    is_verified=True,
                    last_checked_at=source_checked_at,
                    created_at=datetime.now(timezone.utc),
                )
            )

    if (
        intake_candidate
        and intake_candidate.public_approved_at is not None
        and previous_opportunity_status == OpportunityStatus.ACTIVE
        and status_enum != OpportunityStatus.ACTIVE
        and intake_candidate.status == "listed"
    ):
        previous_candidate_status = intake_candidate.status
        intake_candidate.status = "needs_re_review"
        intake_candidate.reviewed_by = admin.username
        intake_candidate.reviewed_at = datetime.now(timezone.utc)
        intake_candidate.review_reason_code = "admin_status_change_requires_reapproval"
        intake_candidate.review_reason = f"Opportunity status changed to {status_enum.value}; recheck before reactivation."
        intake_candidate.updated_at = datetime.now(timezone.utc)
        session.add(intake_candidate)
        append_moderation_audit_event(
            session,
            subject_type=ModerationSubjectType.OPPORTUNITY_INTAKE_CANDIDATE,
            subject_id=intake_candidate.id,
            previous_status=previous_candidate_status,
            new_status="needs_re_review",
            actor=f"admin:{admin.username}",
            reason="admin_status_change_requires_current_source_review",
            subject_text_snapshot=(
                f"Candidate ID: {intake_candidate.id}\n"
                f"Source: {intake_candidate.source_name} ({intake_candidate.source_key})\n"
                f"Fingerprint: {intake_candidate.fingerprint}\n"
                f"Content hash: {intake_candidate.content_hash}\n"
                f"Linked Opportunity ID: {opp.id}"
            ),
            require_reason=False,
        )

    if discovery_candidate:
        current_candidate_status = discovery_candidate.status
        if clean_official != discovery_candidate.source_url:
            if status_enum == OpportunityStatus.ACTIVE:
                raise HTTPException(
                    status_code=409,
                    detail="A Grants.gov pilot listing must keep its official Grants.gov source URL. Review the candidate before activating it.",
                )
            target_candidate_status = (
                "draft_needs_review"
                if current_candidate_status in {"draft_created", "draft_needs_review"}
                else "needs_re_review"
            )
            if current_candidate_status != target_candidate_status:
                discovery_candidate.status = target_candidate_status
                session.add(discovery_candidate)
                append_moderation_audit_event(
                    session,
                    subject_type=ModerationSubjectType.OPPORTUNITY_DISCOVERY_CANDIDATE,
                    subject_id=discovery_candidate.id,
                    previous_status=current_candidate_status,
                    new_status=target_candidate_status,
                    actor=f"admin:{admin.username}",
                    reason="admin_destination_changed",
                    subject_text_snapshot=candidate_audit_snapshot(discovery_candidate),
                    require_reason=False,
                )
        if status_enum == OpportunityStatus.ACTIVE:
            try:
                require_candidate_publication_ready(opp, discovery_candidate)
            except ValueError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            record_human_publication(session, opp, discovery_candidate, admin)

    if status_enum == OpportunityStatus.ACTIVE and previous_opportunity_status != OpportunityStatus.ACTIVE:
        # The listing just became (or stayed) public through an explicit human action.
        # Fan out in the same transaction as the status flip.
        await fan_out_publication_alerts(session, opp)

    session.add(opp)
    await session.commit()

    return RedirectResponse(
        url=f"{settings.admin_url_prefix}/opportunities/{opp.id}/edit?saved=1",
        status_code=303,
    )


@router.post("/opportunities/{opp_id}/status")
async def opportunity_status_change(
    opp_id: int,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    new_status: str = Form(...),
    _csrf: None = Depends(verify_csrf),
):
    result = await session.execute(
        select(Opportunity).where(Opportunity.id == opp_id)
    )
    opp = result.scalars().first()
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")

    try:
        next_status = OpportunityStatus(new_status)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid status")

    intake_candidate = await _intake_candidate_for_opportunity(session, opp.id, lock=True)
    if intake_candidate and next_status == OpportunityStatus.ACTIVE and opp.status != OpportunityStatus.ACTIVE:
        raise HTTPException(
            status_code=409,
            detail="Use the explicit generic intake review approval action before making this draft Active.",
        )

    discovery_candidate = await candidate_for_opportunity(session, opp.id)
    if discovery_candidate and next_status == OpportunityStatus.ACTIVE:
        try:
            require_candidate_publication_ready(opp, discovery_candidate)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        record_human_publication(session, opp, discovery_candidate, admin)
    if (
        intake_candidate
        and intake_candidate.public_approved_at is not None
        and opp.status == OpportunityStatus.ACTIVE
        and next_status != OpportunityStatus.ACTIVE
        and intake_candidate.status == "listed"
    ):
        previous_candidate_status = intake_candidate.status
        intake_candidate.status = "needs_re_review"
        intake_candidate.reviewed_by = admin.username
        intake_candidate.reviewed_at = datetime.now(timezone.utc)
        intake_candidate.review_reason_code = "admin_status_change_requires_reapproval"
        intake_candidate.review_reason = f"Opportunity status changed to {next_status.value}; recheck before reactivation."
        intake_candidate.updated_at = datetime.now(timezone.utc)
        session.add(intake_candidate)
        append_moderation_audit_event(
            session,
            subject_type=ModerationSubjectType.OPPORTUNITY_INTAKE_CANDIDATE,
            subject_id=intake_candidate.id,
            previous_status=previous_candidate_status,
            new_status="needs_re_review",
            actor=f"admin:{admin.username}",
            reason="admin_status_change_requires_current_source_review",
            subject_text_snapshot=(
                f"Candidate ID: {intake_candidate.id}\n"
                f"Source: {intake_candidate.source_name} ({intake_candidate.source_key})\n"
                f"Fingerprint: {intake_candidate.fingerprint}\n"
                f"Content hash: {intake_candidate.content_hash}\n"
                f"Linked Opportunity ID: {opp.id}"
            ),
            require_reason=False,
        )

    _previous_status_for_alerts = opp.status
    opp.status = next_status
    if next_status == OpportunityStatus.ACTIVE and _previous_status_for_alerts != OpportunityStatus.ACTIVE:
        await fan_out_publication_alerts(session, opp)
    opp.updated_at = datetime.now(timezone.utc)
    session.add(opp)
    await session.commit()

    return RedirectResponse(
        url=f"{settings.admin_url_prefix}/opportunities",
        status_code=303,
    )


@router.post("/opportunities/{opp_id}/delete")
async def opportunity_delete(
    opp_id: int,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    _csrf: None = Depends(verify_csrf),
):
    result = await session.execute(
        select(Opportunity).where(Opportunity.id == opp_id)
    )
    opp = result.scalars().first()
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")

    # A public submission may link to this listing (for example, a suggestion
    # that became a draft). Preserve the inbox record and its note, but clear the
    # FK before deleting the listing so PostgreSQL does not reject the delete.
    linked_submissions = (
        await session.execute(
            select(Submission).where(Submission.related_opportunity_id == opp.id)
        )
    ).scalars().all()
    for item in linked_submissions:
        item.related_opportunity_id = None
        item.updated_at = datetime.now(timezone.utc)
        note = f"Linked listing '{opp.name}' was deleted by {admin.username}."
        item.admin_note = "\n".join(
            part for part in [item.admin_note, note] if part
        )[-1000:]
        item.handled_by = admin.username
        session.add(item)

    discovery_candidate = await candidate_for_opportunity(session, opp.id)
    if discovery_candidate:
        previous_status = discovery_candidate.status
        discovery_candidate.linked_opportunity_id = None
        discovery_candidate.status = "archived"
        session.add(discovery_candidate)
        append_moderation_audit_event(
            session,
            subject_type=ModerationSubjectType.OPPORTUNITY_DISCOVERY_CANDIDATE,
            subject_id=discovery_candidate.id,
            previous_status=previous_status,
            new_status="archived",
            actor=f"admin:{admin.username}",
            reason="linked_listing_deleted",
            subject_text_snapshot=candidate_audit_snapshot(discovery_candidate),
            require_reason=False,
        )

    intake_candidate = await _intake_candidate_for_opportunity(session, opp.id, lock=True)
    if intake_candidate:
        previous_status = intake_candidate.status
        intake_candidate.linked_opportunity_id = None
        intake_candidate.status = "rejected"
        intake_candidate.reviewed_by = admin.username
        intake_candidate.reviewed_at = datetime.now(timezone.utc)
        intake_candidate.review_reason_code = "admin_deleted_linked_opportunity"
        intake_candidate.review_reason = "Linked Opportunity deleted by administrator."
        intake_candidate.updated_at = datetime.now(timezone.utc)
        session.add(intake_candidate)
        append_moderation_audit_event(
            session,
            subject_type=ModerationSubjectType.OPPORTUNITY_INTAKE_CANDIDATE,
            subject_id=intake_candidate.id,
            previous_status=previous_status,
            new_status="rejected",
            actor=f"admin:{admin.username}",
            reason="linked_opportunity_deleted_by_admin",
            subject_text_snapshot=(
                f"Candidate ID: {intake_candidate.id}\n"
                f"Source: {intake_candidate.source_name} ({intake_candidate.source_key})\n"
                f"Fingerprint: {intake_candidate.fingerprint}\n"
                f"Content hash: {intake_candidate.content_hash}\n"
                f"Linked Opportunity ID before delete: {opp.id}"
            ),
            require_reason=True,
        )

    await session.delete(opp)
    await session.commit()

    return RedirectResponse(
        url=f"{settings.admin_url_prefix}/opportunities",
        status_code=303,
    )


# ---------------------------------------------------------------------------
# Submissions inbox
#
# Everything the public sends lands here: feedback, corrections and disputes,
# and opportunity suggestions. The note field is deliberate — six months later
# the reason for a decision is worth more than the decision.
# ---------------------------------------------------------------------------
@router.get("/submissions", response_class=HTMLResponse)
async def submissions_list(
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    kind: str = "all",
    status: str = "all",
    error: str = "",
    submission_id: int | None = None,
):
    valid_kinds = {k.value for k in SubmissionKind} | {"all"}
    current_kind = kind if kind in valid_kinds else "all"
    valid_status = {s.value for s in SubmissionStatus} | {"all"}
    current_status = status if status in valid_status else "all"
    valid_errors = {"reason_required", "reason_too_long", "status_unchanged"}
    form_error = error if error in valid_errors else ""

    query = select(Submission).order_by(Submission.created_at.desc()).limit(200)
    if current_kind != "all":
        query = query.where(Submission.kind == SubmissionKind(current_kind))
    if current_status != "all":
        query = query.where(Submission.status == SubmissionStatus(current_status))

    submissions = (await session.execute(query)).scalars().all()
    linked_user_ids = {row.user_id for row in submissions if row.user_id is not None}
    linked_users = {}
    if linked_user_ids:
        linked_users = {
            user.id: user
            for user in (await session.execute(select(User).where(User.id.in_(linked_user_ids)))).scalars().all()
        }

    linked_opportunity_ids = {
        row.related_opportunity_id for row in submissions if row.related_opportunity_id is not None
    }
    linked_opportunities = {}
    if linked_opportunity_ids:
        linked_opportunities = {
            opportunity.id: opportunity
            for opportunity in (
                await session.execute(
                    select(Opportunity).where(Opportunity.id.in_(linked_opportunity_ids))
                )
            ).scalars().all()
        }

    correction_request_ids = {
        row.id for row in submissions if row.kind == SubmissionKind.DISPUTE and row.id is not None
    }
    correction_audit_events = {}
    if correction_request_ids:
        events = (
            await session.execute(
                select(ModerationAuditEvent)
                .where(
                    ModerationAuditEvent.subject_type
                    == ModerationSubjectType.PLATFORM_CORRECTION_REQUEST.value
                )
                .where(ModerationAuditEvent.subject_id.in_(correction_request_ids))
                .order_by(ModerationAuditEvent.created_at.asc(), ModerationAuditEvent.id.asc())
            )
        ).scalars().all()
        for event in events:
            correction_audit_events.setdefault(event.subject_id, []).append(event)

    counts = {"total": 0, "unread": 0}
    for k in SubmissionKind:
        counts[k.value] = 0
    for row in (await session.execute(select(Submission))).scalars().all():
        counts["total"] += 1
        counts[row.kind.value] = counts.get(row.kind.value, 0) + 1
        if row.status == SubmissionStatus.NEW:
            counts["unread"] += 1

    submission_ids = [row.id for row in submissions if row.id is not None]
    attachments_by_submission: dict[int, list[SubmissionAttachment]] = {}
    if submission_ids:
        attachment_rows = (
            await session.execute(
                select(SubmissionAttachment)
                .where(SubmissionAttachment.submission_id.in_(submission_ids))
                .order_by(SubmissionAttachment.id.asc())
            )
        ).scalars().all()
        for attachment in attachment_rows:
            attachments_by_submission.setdefault(attachment.submission_id, []).append(attachment)
    return templates.TemplateResponse(
        "admin/submissions.html",
        {
            "request": request,
            "admin": admin,
            "submissions": submissions,
            "attachments_by_submission": attachments_by_submission,
            "linked_users": linked_users,
            "linked_opportunities": linked_opportunities,
            "correction_audit_events": correction_audit_events,
            "current_kind": current_kind,
            "current_status": current_status,
            "counts": counts,
            "form_error": form_error,
            "submission_id": submission_id,
        },
    )


@router.post("/submissions/{submission_id}/update")
async def submission_update(
    submission_id: int,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    status: str = Form("read"),
    admin_note: str = Form(""),
    _csrf: None = Depends(verify_csrf),
):
    submission = (
        await session.execute(select(Submission).where(Submission.id == submission_id))
    ).scalars().first()
    if not submission:
        raise HTTPException(status_code=404, detail="Submission not found")

    if submission.kind == SubmissionKind.DISPUTE:
        if status not in PLATFORM_CORRECTION_STATUS_TO_SUBMISSION_STATUS:
            raise HTTPException(status_code=400, detail="Invalid correction request status")
        try:
            previous_status = platform_correction_status_for_submission(submission.status)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid stored correction request status") from exc
        if status == previous_status:
            return RedirectResponse(
                url=(
                    f"{settings.admin_url_prefix}/submissions?kind=dispute"
                    f"&submission_id={submission_id}&error=status_unchanged"
                ),
                status_code=303,
            )

        reason = (admin_note or "").strip()
        if not reason:
            return RedirectResponse(
                url=(
                    f"{settings.admin_url_prefix}/submissions?kind=dispute"
                    f"&submission_id={submission_id}&error=reason_required"
                ),
                status_code=303,
            )
        if len(reason) > MAX_MODERATION_REASON_LENGTH:
            return RedirectResponse(
                url=(
                    f"{settings.admin_url_prefix}/submissions?kind=dispute"
                    f"&submission_id={submission_id}&error=reason_too_long"
                ),
                status_code=303,
            )

        try:
            record_platform_correction_request_status_change(
                session,
                submission,
                new_status=status,
                actor=f"admin:{admin.username}",
                reason=reason,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    else:
        try:
            submission.status = SubmissionStatus(status)
        except ValueError:
            submission.status = SubmissionStatus.READ
        submission.admin_note = (admin_note or "").strip()[:1000] or None
        submission.updated_at = datetime.now(timezone.utc)

    submission.handled_by = admin.username
    session.add(submission)
    await session.commit()

    return RedirectResponse(
        url=f"{settings.admin_url_prefix}/submissions?updated=1", status_code=303
    )


# ---------------------------------------------------------------------------
# Toolbox suggestions review
# ---------------------------------------------------------------------------

@router.get("/tool-suggestions", response_class=HTMLResponse)
async def tool_suggestions_list(
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    status: str = Query("pending"),
    error: str = "",
    updated_id: int | None = None,
    suggestion_id: int | None = None,
):
    valid_filters = {"all", *TOOL_SUGGESTION_STATUS_LABELS.keys()}
    current_status = status if status in valid_filters else "pending"
    form_error = error if error == "note_too_long" else ""

    query = select(ToolSuggestion).order_by(
        ToolSuggestion.created_at.desc(), ToolSuggestion.id.desc()
    ).limit(200)
    if current_status != "all":
        query = query.where(ToolSuggestion.status == current_status)
    suggestions = (await session.execute(query)).scalars().all()

    counts = {
        "all": (await session.execute(
            select(func.count(ToolSuggestion.id))
        )).scalar_one()
    }
    for value in TOOL_SUGGESTION_STATUS_LABELS:
        counts[value] = (await session.execute(
            select(func.count(ToolSuggestion.id)).where(ToolSuggestion.status == value)
        )).scalar_one()

    return templates.TemplateResponse(
        "admin/tool_suggestions.html",
        {
            "request": request,
            "admin": admin,
            "suggestions": suggestions,
            "counts": counts,
            "current_status": current_status,
            "status_labels": TOOL_SUGGESTION_STATUS_LABELS,
            "form_error": form_error,
            "suggestion_id": suggestion_id,
            "updated_id": updated_id,
        },
    )


@router.post("/tool-suggestions/{suggestion_id}/update")
async def tool_suggestion_update(
    suggestion_id: int,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    status: str = Form(...),
    admin_note: str = Form(""),
    return_status: str = Form("pending"),
    _csrf: None = Depends(verify_csrf),
):
    suggestion = await session.get(ToolSuggestion, suggestion_id)
    if not suggestion:
        raise HTTPException(status_code=404, detail="Tool suggestion not found")
    if status not in TOOL_SUGGESTION_STATUS_LABELS:
        raise HTTPException(status_code=400, detail="Invalid tool suggestion status")

    note = (admin_note or "").strip()
    safe_return_status = (
        return_status if return_status in {"all", *TOOL_SUGGESTION_STATUS_LABELS.keys()}
        else "all"
    )
    if len(note) > MAX_TOOL_SUGGESTION_NOTE_LENGTH:
        return RedirectResponse(
            url=(
                f"{settings.admin_url_prefix}/tool-suggestions?status={safe_return_status}"
                f"&suggestion_id={suggestion_id}&error=note_too_long"
            ),
            status_code=303,
        )

    suggestion.status = status
    suggestion.admin_note = note or None
    suggestion.handled_by = admin.username
    suggestion.updated_at = datetime.now(timezone.utc)
    session.add(suggestion)
    await session.commit()

    if safe_return_status != "all" and safe_return_status != status:
        safe_return_status = "all"
    return RedirectResponse(
        url=(
            f"{settings.admin_url_prefix}/tool-suggestions?status={safe_return_status}"
            f"&updated_id={suggestion_id}"
        ),
        status_code=303,
    )




# ---------------------------------------------------------------------------
# Submission images. Pending images are never reachable from the public route,
# so the review queue needs its own admin-only delivery path.
# ---------------------------------------------------------------------------
@router.get("/submissions/attachments/{attachment_id}/preview")
async def submission_attachment_preview(
    attachment_id: int,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
) -> Response:
    attachment = await session.get(SubmissionAttachment, attachment_id)
    if attachment is None:
        raise HTTPException(status_code=404, detail="Attachment not found")

    try:
        data = await get_image(attachment.object_key)
    except StorageError:
        raise HTTPException(status_code=503, detail="Image storage is unavailable") from None
    if data is None:
        raise HTTPException(status_code=404, detail="Stored image is missing")

    return Response(
        content=data,
        media_type=attachment.mime,
        headers={
            # Never cache a pending image anywhere shared.
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/submissions/attachments/{attachment_id}/review")
async def submission_attachment_review(
    attachment_id: int,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    decision: str = Form(""),
    review_note: str = Form(""),
    _csrf: None = Depends(verify_csrf),
):
    attachment = await session.get(SubmissionAttachment, attachment_id)
    if attachment is None:
        raise HTTPException(status_code=404, detail="Attachment not found")

    decision = (decision or "").strip().lower()
    if decision not in {"approve", "reject"}:
        raise HTTPException(status_code=400, detail="Decision must be approve or reject")

    submission_id = attachment.submission_id

    if decision == "approve":
        attachment.status = AttachmentStatus.APPROVED
    else:
        # Rejected images are removed from storage: there is no reason to keep
        # paying to store something we have decided never to show.
        previous_key = attachment.object_key
        attachment.status = AttachmentStatus.REJECTED
        try:
            await delete_image(previous_key)
        except StorageError:
            # The row still records the decision; a failed delete is logged by
            # the storage layer rather than blocking the review.
            pass

    attachment.review_note = (review_note or "").strip()[:500] or None
    attachment.reviewed_by = admin.username
    attachment.reviewed_at = datetime.now(timezone.utc)
    session.add(attachment)
    await session.commit()

    return RedirectResponse(
        url=(
            f"{settings.admin_url_prefix}/submissions?kind=opportunity"
            f"&submission_id={submission_id}&attachment={decision}d"
        ),
        status_code=303,
    )
# Ordinary-user management. Admin credentials and sessions remain separate.
# ---------------------------------------------------------------------------
@router.get("/users", response_class=HTMLResponse)
async def users_list(
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    q: str = "",
):
    search = (q or "").strip()[:100]
    query = select(User).order_by(User.created_at.desc()).limit(200)
    if search:
        pattern = f"%{search}%"
        query = query.where(or_(User.email.ilike(pattern), User.display_name.ilike(pattern)))
    users = (await session.execute(query)).scalars().all()
    total = (await session.execute(select(func.count(User.id)))).scalar_one()
    return templates.TemplateResponse(
        "admin/users.html",
        {"request": request, "admin": admin, "users": users, "query": search, "total": total},
    )


@router.post("/users/{user_id}/toggle")
async def user_toggle(
    user_id: int,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    _csrf: None = Depends(verify_csrf),
):
    user = await session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    user.is_active = not user.is_active
    user.session_version += 1  # invalidate all current sessions on either state change
    user.updated_at = datetime.now(timezone.utc)
    session.add(user)
    await session.commit()
    return RedirectResponse(
        url=f"{settings.admin_url_prefix}/users?updated=1", status_code=303
    )


# ---------- Discussion moderation queue ----------
#
# Same shape as the community-report queue above: one row locked for update,
# a 409 rather than a silent no-op when the transition is not allowed, and the
# status change recorded in the same transaction as its audit event.

DISCUSSION_STATUSES = {
    "pending": DiscussionModeration.PENDING,
    "approved": DiscussionModeration.APPROVED,
    "rejected": DiscussionModeration.REJECTED,
    "removed": DiscussionModeration.REMOVED,
}


@router.get("/discussions", response_class=HTMLResponse)
async def discussions_list(
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    status: str = "pending",
):
    current_filter = (
        status if status in DISCUSSION_STATUSES or status == "flagged" else "pending"
    )

    if current_filter == "flagged":
        # Posts readers have asked about, oldest report first: the one nobody
        # has looked at for longest is the one to open.
        #
        # Ordered by a subquery rather than DISTINCT: Postgres rejects
        # SELECT DISTINCT ordered by a column that is not in the select list,
        # and the flag's created_at is not a discussion_posts column. The
        # subquery also stops a post appearing once per reporting account.
        oldest_flag = (
            select(func.min(DiscussionPostFlag.created_at))
            .where(DiscussionPostFlag.post_id == DiscussionPost.id)
            .where(DiscussionPostFlag.reviewed_at.is_(None))
            .scalar_subquery()
        )
        rows = await session.execute(
            select(DiscussionPost)
            .where(
                select(DiscussionPostFlag.id)
                .where(DiscussionPostFlag.post_id == DiscussionPost.id)
                .where(DiscussionPostFlag.reviewed_at.is_(None))
                .exists()
            )
            .order_by(oldest_flag.asc())
            .limit(200)
        )
    else:
        rows = await session.execute(
            select(DiscussionPost)
            .where(DiscussionPost.moderation_state == DISCUSSION_STATUSES[current_filter])
            .order_by(DiscussionPost.created_at.desc())
            .limit(200)
        )
    posts = rows.scalars().all()

    counts = {}
    for name, state in DISCUSSION_STATUSES.items():
        result = await session.execute(
            select(func.count(DiscussionPost.id))
            .where(DiscussionPost.moderation_state == state)
        )
        counts[name] = result.scalar_one()

    # Unreviewed flags, for the banner count and the per-row note.
    open_flags = await session.execute(
        select(func.count(DiscussionPostFlag.id))
        .where(DiscussionPostFlag.reviewed_at.is_(None))
    )
    counts["flagged"] = open_flags.scalar_one()

    flags_by_post: dict[int, list[DiscussionPostFlag]] = defaultdict(list)
    if posts:
        flag_rows = await session.execute(
            select(DiscussionPostFlag)
            .where(DiscussionPostFlag.post_id.in_([post.id for post in posts]))
            .order_by(DiscussionPostFlag.created_at.asc())
        )
        for flag in flag_rows.scalars().all():
            flags_by_post[flag.post_id].append(flag)

    # Opportunity names for the queue rows, in one query rather than per row.
    opp_ids = {post.opportunity_id for post in posts}
    opportunities_map = {}
    if opp_ids:
        opp_rows = await session.execute(
            select(Opportunity.id, Opportunity.name, Opportunity.slug)
            .where(Opportunity.id.in_(opp_ids))
        )
        opportunities_map = {row[0]: (row[1], row[2]) for row in opp_rows.all()}

    # Audit history for the visible posts.
    audit_history = {}
    if posts:
        events = await session.execute(
            select(ModerationAuditEvent)
            .where(ModerationAuditEvent.subject_type == ModerationSubjectType.DISCUSSION_POST.value)
            .where(ModerationAuditEvent.subject_id.in_([post.id for post in posts]))
            .order_by(ModerationAuditEvent.created_at.asc(), ModerationAuditEvent.id.asc())
        )
        for event in events.scalars().all():
            audit_history.setdefault(event.subject_id, []).append(event)

    return templates.TemplateResponse(
        "admin/discussions.html",
        {
            "request": request,
            "admin": admin,
            "posts": posts,
            "counts": counts,
            "current_filter": current_filter,
            "opportunities_map": opportunities_map,
            "audit_history": audit_history,
            "flags_by_post": flags_by_post,
            "flag_reasons": FLAG_REASONS,
        },
    )


def _record_discussion_transition(
    session: AsyncSession,
    post: DiscussionPost,
    new_status: DiscussionModeration,
    admin: AdminUser,
    reason: str,
) -> None:
    try:
        record_discussion_post_status_change(
            session,
            post,
            new_status,
            actor=f"admin:{admin.username}",
            reason=reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


async def _locked_discussion_post(session: AsyncSession, post_id: int) -> DiscussionPost:
    result = await session.execute(
        select(DiscussionPost).where(DiscussionPost.id == post_id).with_for_update()
    )
    post = result.scalars().first()
    if not post:
        raise HTTPException(status_code=404, detail="Discussion post not found")
    return post


@router.post("/discussions/{post_id}/approve")
async def approve_discussion_post(
    post_id: int,
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    reason: str = Form(""),
    _csrf: None = Depends(verify_csrf),
):
    post = await _locked_discussion_post(session, post_id)
    if post.moderation_state != DiscussionModeration.PENDING:
        raise HTTPException(
            status_code=409, detail="Only pending discussion posts can be approved."
        )
    _record_discussion_transition(
        session, post, DiscussionModeration.APPROVED, admin, reason
    )
    await session.commit()
    return RedirectResponse(
        url=f"{settings.admin_url_prefix}/discussions?status=approved", status_code=303
    )


@router.post("/discussions/{post_id}/reject")
async def reject_discussion_post(
    post_id: int,
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    reason: str = Form(""),
    _csrf: None = Depends(verify_csrf),
):
    post = await _locked_discussion_post(session, post_id)
    if post.moderation_state != DiscussionModeration.PENDING:
        raise HTTPException(
            status_code=409, detail="Only pending discussion posts can be rejected."
        )
    _record_discussion_transition(
        session, post, DiscussionModeration.REJECTED, admin, reason
    )
    await session.commit()
    return RedirectResponse(
        url=f"{settings.admin_url_prefix}/discussions?status=rejected", status_code=303
    )


@router.post("/discussions/{post_id}/remove")
async def remove_discussion_post(
    post_id: int,
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    reason: str = Form(""),
    _csrf: None = Depends(verify_csrf),
):
    """Take an approved post down. Removal keeps the row, so the thread survives."""
    post = await _locked_discussion_post(session, post_id)
    if post.moderation_state != DiscussionModeration.APPROVED:
        raise HTTPException(
            status_code=409, detail="Only approved discussion posts can be removed."
        )
    _record_discussion_transition(
        session, post, DiscussionModeration.REMOVED, admin, reason
    )
    await session.commit()
    return RedirectResponse(
        url=f"{settings.admin_url_prefix}/discussions?status=removed", status_code=303
    )
