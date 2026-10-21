from fastapi import APIRouter, Request, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.database import get_session
from app.models import (
    Opportunity,
    CommunityReport,
    ReportType,
    ReportModeration,
)
from app.services.reports import (
    hash_ip,
    sanitize_body,
    check_rate_limit,
    check_duplicate,
    client_ip,
)


router = APIRouter(prefix="/api/reports", tags=["reports"])


class ReportRequest(BaseModel):
    opportunity_id: int
    report_type: str = Field(..., max_length=40)
    body: str = Field(..., min_length=10, max_length=2000)
    display_name: str | None = Field(None, max_length=40)
    # Honeypot: bots fill this; humans never see it. Must be empty.
    website: str | None = Field(None, max_length=100)


@router.post("")
async def submit_report(
    payload: ReportRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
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
    allowed, reason = await check_rate_limit(session, ip_hash)
    if not allowed:
        raise HTTPException(status_code=429, detail=reason)

    # --- 6. Duplicate check ---
    if await check_duplicate(session, ip_hash, clean_body):
        raise HTTPException(
            status_code=409,
            detail="You've already submitted this exact report recently.",
        )

    # --- 7. Store ---
    clean_name = None
    if payload.display_name:
        clean_name = sanitize_body(payload.display_name)[:40] or None

    report = CommunityReport(
        opportunity_id=opportunity.id,
        report_type=report_type,
        body=clean_body,
        display_name=clean_name,
        moderation_state=ReportModeration.PENDING,
        ip_hash=ip_hash,
        user_agent=request.headers.get("user-agent", "")[:500],
    )
    session.add(report)
    await session.commit()
    await session.refresh(report)

    return {
        "status": "ok",
        "report_id": report.id,
        "moderation_state": report.moderation_state.value,
        "message": "Thanks. Your report will appear once reviewed.",
    }