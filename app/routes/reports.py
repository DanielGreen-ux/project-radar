from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Request, Depends, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.models import (
    Opportunity,
    CommunityReport,
    CommunityReportFlag,
    ReportType,
    ReportModeration,
    User,
)
from app.services.account_dependencies import require_api_csrf, require_user
from app.services.csrf import validate_csrf_token, CSRF_FORM_FIELD
from app.services.reports import (
    hash_ip,
    sanitize_body,
    check_rate_limit,
    check_duplicate,
    client_ip,
)
from app.services.moderation_audit import (
    record_initial_community_report_submission,
    record_initial_community_report_flag,
)
from app.services.report_flags import (
    REPORT_FLAG_REASON_LABELS,
    REPORT_FLAG_MAX_DETAILS_LENGTH,
    REPORT_FLAG_WINDOW_SECONDS,
    REPORT_FLAG_MAX_PER_ACCOUNT_PER_WINDOW,
    REPORT_FLAG_MAX_PER_IP_PER_WINDOW,
)
from app.templates_config import templates


router = APIRouter(prefix="/api/reports", tags=["reports"])


class ReportRequest(BaseModel):
    opportunity_id: int
    report_type: str = Field(..., max_length=40)
    body: str = Field(..., min_length=10, max_length=2000)
    # The public name comes from the account profile, never from the request body.
    # Honeypot: bots fill this; humans never see it. Must be empty.
    website: str | None = Field(None, max_length=100)


@router.post("")
async def submit_report(
    payload: ReportRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_user),
    _csrf: None = Depends(require_api_csrf),
):
    # --- 1. Honeypot check ---
    if payload.website:
        # Silently accept but discard — don't tell the bot it failed
        return {"status": "ok", "moderation_state": "pending"}

    # --- 2. Validate report_type ---
    try:
        report_type = ReportType(payload.report_type)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid report type")

    # --- 3. Validate opportunity exists ---
    opp_result = await session.execute(
        select(Opportunity).where(Opportunity.id == payload.opportunity_id)
    )
    opportunity = opp_result.scalars().first()
    if not opportunity:
        raise HTTPException(status_code=404, detail="Opportunity not found")

    # --- 4. Sanitize body ---
    clean_body = sanitize_body(payload.body)
    if len(clean_body) < 10:
        raise HTTPException(
            status_code=400,
            detail="Report body must be at least 10 characters after sanitization.",
        )

    # --- 5. Rate limit ---
    ip_hash = hash_ip(client_ip(request))
    allowed, reason = await check_rate_limit(session, ip_hash, user.id)
    if not allowed:
        raise HTTPException(status_code=429, detail=reason)

    # --- 6. Duplicate check ---
    if await check_duplicate(session, ip_hash, clean_body):
        raise HTTPException(
            status_code=409,
            detail="You've already submitted this exact report recently.",
        )

    # --- 7. Store ---
    report = CommunityReport(
        opportunity_id=opportunity.id,
        user_id=user.id,
        report_type=report_type,
        body=clean_body,
        display_name=user.display_name,
        moderation_state=ReportModeration.PENDING,
        ip_hash=ip_hash,
        user_agent=request.headers.get("user-agent", "")[:500],
    )
    session.add(report)
    await session.flush()
    record_initial_community_report_submission(
        session,
        report,
        actor=f"user:{user.id}",
    )
    await session.commit()
    await session.refresh(report)

    return {
        "status": "ok",
        "report_id": report.id,
        "moderation_state": report.moderation_state.value,
        "message": "Thanks. Your report will appear once reviewed.",
    }


@router.post("/{report_id}/flag", response_class=HTMLResponse)
async def submit_report_flag(
    report_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_user),
):
    """Send an approved community report to human review without hiding it."""
    form = await request.form()
    if not validate_csrf_token(
        form.get(CSRF_FORM_FIELD), request.state.csrf_nonce
    ):
        raise HTTPException(
            status_code=403,
            detail="Your session expired. Reload the page and try again.",
        )

    # Match the existing report form's honeypot behavior: silently discard bot
    # submissions without recording a review request.
    if form.get("website"):
        return templates.TemplateResponse(
            "report_flag_result.html",
            {"request": request, "outcome": "received", "report": None, "opportunity": None},
        )

    report = await session.get(CommunityReport, report_id)
    if not report or report.moderation_state != ReportModeration.APPROVED:
        raise HTTPException(status_code=404, detail="Report not found")
    opportunity = await session.get(Opportunity, report.opportunity_id)

    reason = str(form.get("reason") or "").strip()
    if reason not in REPORT_FLAG_REASON_LABELS:
        return templates.TemplateResponse(
            "report_flag_result.html",
            {
                "request": request,
                "outcome": "invalid",
                "report": report,
                "opportunity": opportunity,
            },
            status_code=400,
        )

    details = sanitize_body(str(form.get("details") or ""))
    if len(details) > REPORT_FLAG_MAX_DETAILS_LENGTH:
        return templates.TemplateResponse(
            "report_flag_result.html",
            {
                "request": request,
                "outcome": "too_long",
                "report": report,
                "opportunity": opportunity,
            },
            status_code=400,
        )
    details = details or None

    duplicate = await session.execute(
        select(CommunityReportFlag.id)
        .where(CommunityReportFlag.report_id == report.id)
        .where(CommunityReportFlag.user_id == user.id)
        .limit(1)
    )
    if duplicate.first():
        return templates.TemplateResponse(
            "report_flag_result.html",
            {
                "request": request,
                "outcome": "duplicate",
                "report": report,
                "opportunity": opportunity,
            },
        )

    ip_hash = hash_ip(client_ip(request))
    since = datetime.now(timezone.utc) - timedelta(seconds=REPORT_FLAG_WINDOW_SECONDS)
    account_count = (
        await session.execute(
            select(func.count(CommunityReportFlag.id))
            .where(CommunityReportFlag.user_id == user.id)
            .where(CommunityReportFlag.created_at >= since)
        )
    ).scalar_one()
    ip_count = (
        await session.execute(
            select(func.count(CommunityReportFlag.id))
            .where(CommunityReportFlag.ip_hash == ip_hash)
            .where(CommunityReportFlag.created_at >= since)
        )
    ).scalar_one()
    if (
        account_count >= REPORT_FLAG_MAX_PER_ACCOUNT_PER_WINDOW
        or ip_count >= REPORT_FLAG_MAX_PER_IP_PER_WINDOW
    ):
        return templates.TemplateResponse(
            "report_flag_result.html",
            {
                "request": request,
                "outcome": "rate_limited",
                "report": report,
                "opportunity": opportunity,
            },
            status_code=429,
        )

    flag = CommunityReportFlag(
        report_id=report.id,
        user_id=user.id,
        reason=reason,
        details=details,
        ip_hash=ip_hash,
        user_agent=request.headers.get("user-agent", "")[:500],
    )
    session.add(flag)
    try:
        await session.flush()
        record_initial_community_report_flag(
            session,
            flag,
            actor=f"user:{user.id}",
        )
        await session.commit()
    except IntegrityError:
        await session.rollback()
        duplicate = await session.execute(
            select(CommunityReportFlag.id)
            .where(CommunityReportFlag.report_id == report_id)
            .where(CommunityReportFlag.user_id == user.id)
            .limit(1)
        )
        if not duplicate.first():
            raise
        report = await session.get(CommunityReport, report_id)
        opportunity = await session.get(Opportunity, report.opportunity_id) if report else None
        return templates.TemplateResponse(
            "report_flag_result.html",
            {
                "request": request,
                "outcome": "duplicate",
                "report": report,
                "opportunity": opportunity,
            },
        )

    return templates.TemplateResponse(
        "report_flag_result.html",
        {
            "request": request,
            "outcome": "received",
            "report": report,
            "opportunity": opportunity,
        },
    )
