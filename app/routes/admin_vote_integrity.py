"""Admin-only soft suppression of coordinated or abusive vote accounts.

This module is deliberately separate from the moderation queue and does not
change report, opportunity, Checker, or risk states.
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_session
from app.models import (
    AdminUser,
    CommunityReportVote,
    CommunityReportVoteSuppression,
    ModerationAuditEvent,
    ModerationSubjectType,
    User,
)
from app.models.types import utcnow
from app.services.auth import current_admin
from app.services.csrf import CSRF_FORM_FIELD, validate_csrf_token
from app.services.moderation_audit import (
    MAX_MODERATION_REASON_LENGTH,
    append_moderation_audit_event,
)
from app.services.reports import sanitize_body
from app.templates_config import templates


router = APIRouter(prefix=settings.admin_url_prefix, tags=["admin-vote-integrity"])
AUDIT_SUBJECT = ModerationSubjectType.COMMUNITY_REPORT_VOTE_ACCOUNT


def _require_vote_admin_feature() -> None:
    if not settings.community_votes_enabled:
        raise HTTPException(status_code=404, detail="Not found")


def _reason_from_form(form) -> str:
    reason = sanitize_body(str(form.get("reason") or "")).strip()
    if not reason:
        raise HTTPException(status_code=422, detail="A reason is required.")
    if len(reason) > MAX_MODERATION_REASON_LENGTH:
        raise HTTPException(
            status_code=422,
            detail=f"Reason must be {MAX_MODERATION_REASON_LENGTH} characters or fewer.",
        )
    return reason


def _check_csrf(request: Request, form) -> None:
    if not validate_csrf_token(
        form.get(CSRF_FORM_FIELD), request.state.csrf_nonce
    ):
        raise HTTPException(
            status_code=403,
            detail="Your session expired. Reload the page and try again.",
        )


def _integrity_url() -> str:
    return f"{settings.admin_url_prefix}/report-vote-integrity"


@router.get("/report-vote-integrity")
async def report_vote_integrity_page(
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
):
    _require_vote_admin_feature()
    rows = (
        await session.execute(
            select(
                User.id,
                User.email,
                User.display_name,
                func.count(CommunityReportVote.report_id).label("stored_vote_count"),
                CommunityReportVoteSuppression.suppressed_at,
            )
            .join(CommunityReportVote, CommunityReportVote.user_id == User.id)
            .outerjoin(
                CommunityReportVoteSuppression,
                CommunityReportVoteSuppression.user_id == User.id,
            )
            .group_by(
                User.id,
                User.email,
                User.display_name,
                CommunityReportVoteSuppression.suppressed_at,
            )
            .order_by(User.id)
        )
    ).all()
    accounts = [
        {
            "user_id": row[0],
            "email": row[1],
            "display_name": row[2],
            "stored_vote_count": row[3],
            "suppressed_at": row[4],
        }
        for row in rows
    ]
    user_ids = [account["user_id"] for account in accounts]
    events = []
    if user_ids:
        events = (
            await session.execute(
                select(ModerationAuditEvent)
                .where(ModerationAuditEvent.subject_type == AUDIT_SUBJECT.value)
                .where(ModerationAuditEvent.subject_id.in_(user_ids))
                .order_by(ModerationAuditEvent.created_at.desc())
                .limit(200)
            )
        ).scalars().all()

    return templates.TemplateResponse(
        "admin/report_vote_integrity.html",
        {
            "request": request,
            "admin": admin,
            "accounts": accounts,
            "events": events,
        },
    )


@router.post("/report-vote-integrity/users/{user_id}/suppress")
async def suppress_report_vote_account(
    user_id: int,
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
):
    _require_vote_admin_feature()
    form = await request.form()
    _check_csrf(request, form)
    reason = _reason_from_form(form)

    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    has_votes = await session.scalar(
        select(CommunityReportVote.user_id)
        .where(CommunityReportVote.user_id == user_id)
        .limit(1)
    )
    if has_votes is None:
        raise HTTPException(status_code=404, detail="Account has no stored votes.")

    suppression = await session.get(CommunityReportVoteSuppression, user_id)
    if suppression is not None:
        return RedirectResponse(_integrity_url(), status_code=303)

    now = utcnow()
    session.add(
        CommunityReportVoteSuppression(user_id=user_id, suppressed_at=now)
    )
    append_moderation_audit_event(
        session,
        subject_type=AUDIT_SUBJECT,
        subject_id=user_id,
        previous_status=None,
        new_status="suppressed",
        actor=f"admin:{admin.username}",
        reason=reason,
        subject_text_snapshot=f"Community vote suppression for account ID {user_id}",
        require_reason=True,
    )
    await session.commit()
    return RedirectResponse(_integrity_url(), status_code=303)


@router.post("/report-vote-integrity/users/{user_id}/restore")
async def restore_report_vote_account(
    user_id: int,
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
):
    _require_vote_admin_feature()
    form = await request.form()
    _check_csrf(request, form)
    reason = _reason_from_form(form)

    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Account not found.")
    suppression = await session.get(CommunityReportVoteSuppression, user_id)
    if suppression is None:
        return RedirectResponse(_integrity_url(), status_code=303)

    await session.delete(suppression)
    append_moderation_audit_event(
        session,
        subject_type=AUDIT_SUBJECT,
        subject_id=user_id,
        previous_status="suppressed",
        new_status="restored",
        actor=f"admin:{admin.username}",
        reason=reason,
        subject_text_snapshot=f"Community vote suppression for account ID {user_id}",
        require_reason=True,
    )
    await session.commit()
    return RedirectResponse(_integrity_url(), status_code=303)
