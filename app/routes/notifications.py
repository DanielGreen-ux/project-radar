"""In-app notifications: the slide-in panel's data and the fallback page.

GET  /account/notifications          full page (progressive enhancement free)
GET  /account/notifications/fragment compact HTML + unread count (panel fetch)
POST /account/notifications/{id}/read    mark one read (JSON or 303 redirect)
POST /account/notifications/{id}/unread  mark one unread
POST /account/notifications/read-all     mark everything read
POST /account/notifications/{id}/dismiss hide one (soft dismiss; undo restores)
POST /account/notifications/{id}/undismiss restore one

All POSTs are CSRF-protected. Nothing here names a listing that is not
public: the inbox query applies the same visibility clause as the rest of
the site, so withheld items simply never render.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Request, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.models import Opportunity, User
from app.services.csrf import CSRF_FORM_FIELD, validate_csrf_token
from app.services.notification_inbox import (
    list_notifications,
    mark_read,
    mark_unread,
    mark_all_read,
    dismiss,
    undismiss,
    unread_count,
)
from app.templates_config import templates

router = APIRouter(prefix="/account/notifications", tags=["account"])


def _wants_json(request: Request) -> bool:
    return request.headers.get("x-requested-with") == "fetch"


def _current_user(request: Request):
    # Attached by the attach_current_user middleware; None for anonymous visitors.
    return getattr(request.state, "current_user", None)


async def _items_with_joins(session: AsyncSession, rows):
    """Attach the (public) opportunity and publisher display data."""
    opp_ids = [r.opportunity_id for r in rows if r.opportunity_id is not None]
    actor_ids = [r.actor_id for r in rows if r.actor_id is not None]

    opps = {}
    if opp_ids:
        result = await session.execute(select(Opportunity).where(Opportunity.id.in_(opp_ids)))
        opps = {o.id: o for o in result.scalars().all()}

    actors = {}
    if actor_ids:
        result = await session.execute(select(User).where(User.id.in_(actor_ids)))
        actors = {u.id: u for u in result.scalars().all()}

    items = []
    for r in rows:
        opp = opps.get(r.opportunity_id) if r.opportunity_id else None
        actor = actors.get(r.actor_id) if r.actor_id else None
        actor_name = None
        if actor is not None:
            actor_name = (actor.display_name or actor.handle or "A publisher")
        items.append({
            "id": r.id,
            "unread": r.read_at is None,
            "kind": r.kind,
            # Opportunity-linked rows only reach here while the listing is
            # public (enforced in the query); belt and braces on the render.
            "opp_name": (opp.name if opp else None),
            "opp_url": (f"/opportunities/{opp.slug}" if opp else None),
            "actor_name": actor_name,
            "created_at": r.created_at,
        })
    return items


@router.get("", response_class=HTMLResponse)
async def notifications_page(
    request: Request,
    session: AsyncSession = Depends(get_session),
    category: str = "all",
):
    user = _current_user(request)
    if not user:
        return RedirectResponse("/account/login?next=/account/notifications", status_code=303)
    if category not in ("all", "yours", "publisher", "community"):
        category = "all"
    rows = await list_notifications(session, user.id, category=category)
    items = await _items_with_joins(session, rows)
    unread = await unread_count(session, user.id)
    return templates.TemplateResponse(
        "account/notifications.html",
        {"request": request, "items": items, "unread": unread, "category": category},
    )


@router.get("/fragment", response_class=JSONResponse)
async def notifications_fragment(
    request: Request,
    session: AsyncSession = Depends(get_session),
    filter: str = "all",
    category: str = "all",
):
    user = _current_user(request)
    if not user:
        return JSONResponse({"detail": "Sign in required."}, status_code=401)
    rows = await list_notifications(
        session,
        user.id,
        unread_only=(filter == "unread"),
        category=category if category in ("all", "yours", "publisher", "community") else "all",
    )
    items = await _items_with_joins(session, rows)
    unread = await unread_count(session, user.id)
    html = templates.env.get_template("_notif_items.html").render(
        {"request": request, "items": items}
    )
    return JSONResponse({"html": html, "unread": unread})


async def _action(
    request: Request,
    session: AsyncSession,
    csrf_token: str,
    do,
    notification_id: int | None = None,
):
    user = _current_user(request)
    if not _wants_json(request) and not user:
        return RedirectResponse("/account/login?next=/account/notifications", status_code=303)
    if not validate_csrf_token(csrf_token, getattr(request.state, "csrf_nonce", None)):
        if _wants_json(request):
            return JSONResponse({"ok": False, "error": "bad_csrf"}, status_code=403)
        raise HTTPException(status_code=403, detail="Your session expired. Reload and try again.")
    if not user:
        return JSONResponse({"ok": False, "error": "auth"}, status_code=401)
    if notification_id is None:
        await do(session, user.id)
    else:
        await do(session, user.id, notification_id)
    unread = await unread_count(session, user.id)
    if _wants_json(request):
        return JSONResponse({"ok": True, "unread": unread})
    return RedirectResponse("/account/notifications", status_code=303)


@router.post("/read-all")
async def notifications_read_all(
    request: Request,
    session: AsyncSession = Depends(get_session),
    csrf_token: str = Form("", alias=CSRF_FORM_FIELD),
):
    return await _action(request, session, csrf_token, mark_all_read)


@router.post("/{notification_id}/read")
async def notifications_read(
    notification_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
    csrf_token: str = Form("", alias=CSRF_FORM_FIELD),
):
    return await _action(request, session, csrf_token, mark_read, notification_id)


@router.post("/{notification_id}/unread")
async def notifications_unread(
    notification_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
    csrf_token: str = Form("", alias=CSRF_FORM_FIELD),
):
    return await _action(request, session, csrf_token, mark_unread, notification_id)


@router.post("/{notification_id}/dismiss")
async def notifications_dismiss(
    notification_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
    csrf_token: str = Form("", alias=CSRF_FORM_FIELD),
):
    return await _action(request, session, csrf_token, dismiss, notification_id)


@router.post("/{notification_id}/undismiss")
async def notifications_undismiss(
    notification_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
    csrf_token: str = Form("", alias=CSRF_FORM_FIELD),
):
    return await _action(request, session, csrf_token, undismiss, notification_id)
