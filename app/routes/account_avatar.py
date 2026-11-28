"""Avatar picker.

Its own module rather than an addition to accounts.py: the only thing it shares
is the URL prefix, and a separate file means no editing of a route module that
has changed several times this week.
"""
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.models import User
from app.models.types import utcnow
from app.routes.accounts import _login_redirect
from app.services import avatars
from app.services.csrf import CSRF_FORM_FIELD, validate_csrf_token
from app.services.user_auth import get_request_user
from app.templates_config import templates

router = APIRouter(prefix="/account", tags=["account-avatar"])


def _render(request, user, *, error=None, message=None, status_code=200):
    return templates.TemplateResponse(
        "account/avatar.html",
        {
            "request": request,
            "user": user,
            "marks": avatars.MARKS,
            "colours": avatars.COLOURS,
            "error": error,
            "message": message,
        },
        status_code=status_code,
    )


@router.get("/profile/avatar", response_class=HTMLResponse)
async def avatar_page(request: Request, saved: str | None = None):
    user = get_request_user(request)
    if user is None:
        return _login_redirect(request, next_path="/account/profile/avatar")
    return _render(request, user, message="Avatar saved." if saved == "1" else None)


@router.post("/profile/avatar")
async def save_avatar(
    request: Request,
    session: AsyncSession = Depends(get_session),
    mark: str = Form(""),
    colour: str = Form(""),
    clear: str = Form(""),
):
    user = get_request_user(request)
    if user is None:
        return _login_redirect(request, next_path="/account/profile/avatar")

    form = await request.form()
    if not validate_csrf_token(form.get(CSRF_FORM_FIELD), request.state.csrf_nonce):
        return _render(
            request,
            user,
            error="Your session expired or the form was not submitted from Radar. Reload and try again.",
            status_code=403,
        )

    db_user = await session.get(User, user.id)
    if db_user is None:
        return _login_redirect(request, next_path="/account/profile/avatar")

    if clear.strip():
        db_user.avatar_mark = None
        db_user.avatar_colour = None
    else:
        try:
            chosen_mark = int(mark)
            chosen_colour = int(colour)
        except (TypeError, ValueError):
            return _render(request, user, error="Choose a mark and a colour.", status_code=422)
        if not (0 <= chosen_mark < avatars.MARK_COUNT and 0 <= chosen_colour < avatars.COLOUR_COUNT):
            return _render(request, user, error="That is not a mark Radar offers.", status_code=422)
        db_user.avatar_mark = chosen_mark
        db_user.avatar_colour = chosen_colour

    db_user.updated_at = utcnow()
    await session.commit()
    return RedirectResponse(url="/account/profile/avatar?saved=1", status_code=303)
