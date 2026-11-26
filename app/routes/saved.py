"""Saved opportunities: keep a listing for later.

Two routes and no forms of their own. The saved page is server-rendered; the
toggle is a small POST that redirects back to wherever it was tapped.

The visibility rule matters more than the feature: the saved list is joined
through public_opportunity_clause(), so a listing that Radar has since
unpublished, marked high risk, or withdrawn from intake review stops appearing
here too. Saving something must never become a way to keep seeing a page that
is no longer public.
"""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import delete, select
from sqlalchemy.orm import selectinload

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_session
from app.models import Opportunity, SavedOpportunity
from app.services.account_dependencies import ACCOUNTS_DISABLED_DETAIL
from app.services.csrf import CSRF_FORM_FIELD, validate_csrf_token
from app.services.opportunity_visibility import public_opportunity_clause
from app.services.user_auth import get_request_user
from app.templates_config import templates

router = APIRouter(tags=["saved"])


def _require_accounts() -> None:
    if not settings.accounts_enabled:
        raise HTTPException(status_code=503, detail=ACCOUNTS_DISABLED_DETAIL)


def _safe_next(raw: str | None, fallback: str) -> str:
    """Only ever redirect to a path on this site.

    A form field that decides where to send the browser is an open redirect
    unless it is checked: "//example.com" is a valid URL and a valid path
    prefix, which is exactly how these get abused.
    """
    value = (raw or "").strip()
    if not value.startswith("/") or value.startswith("//"):
        return fallback
    return value


@router.get("/saved", response_class=HTMLResponse)
async def saved_page(
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    _require_accounts()
    user = get_request_user(request)
    if user is None:
        return RedirectResponse(
            f"/account/login?next={quote(request.url.path)}", status_code=303
        )

    result = await session.execute(
        select(Opportunity, SavedOpportunity.created_at)
        .join(SavedOpportunity, SavedOpportunity.opportunity_id == Opportunity.id)
        .options(selectinload(Opportunity.category))
        .where(
            SavedOpportunity.user_id == user.id,
            public_opportunity_clause(Opportunity.id),
        )
        .order_by(SavedOpportunity.created_at.desc())
    )
    rows = result.all()

    return templates.TemplateResponse(
        "saved.html",
        {
            "request": request,
            "user": user,
            "rows": rows,
            "count": len(rows),
        },
    )


@router.post("/saved/{opportunity_id}")
async def toggle_saved(
    opportunity_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    _require_accounts()
    user = get_request_user(request)
    if user is None:
        return RedirectResponse(
            f"/account/login?next={quote(request.url.path)}", status_code=303
        )

    form = await request.form()
    token = form.get(CSRF_FORM_FIELD) or ""
    if not validate_csrf_token(token, request.state.csrf_nonce):
        raise HTTPException(status_code=403, detail="Your session expired. Please try again.")

    back = _safe_next(form.get("next"), "/saved")

    # Only save what the public can currently see. Otherwise a crafted id saves
    # a listing that is hidden, and the saved page would then show nothing with
    # no explanation.
    visible = await session.execute(
        select(Opportunity.id).where(
            Opportunity.id == opportunity_id,
            public_opportunity_clause(Opportunity.id),
        )
    )
    if visible.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Not found")

    existing = await session.execute(
        select(SavedOpportunity).where(
            SavedOpportunity.user_id == user.id,
            SavedOpportunity.opportunity_id == opportunity_id,
        )
    )
    row = existing.scalars().first()

    if row is None:
        session.add(
            SavedOpportunity(user_id=user.id, opportunity_id=opportunity_id)
        )
    else:
        await session.execute(
            delete(SavedOpportunity).where(SavedOpportunity.id == row.id)
        )
    await session.commit()

    return RedirectResponse(back, status_code=303)
