"""Public contributor profiles.

Read-only, and deliberately narrow: a person, the listings they published, and
the discussion posts they wrote that are already public. No email, no login
activity, no account id in the URL. Everything here is visible to a signed-out
visitor.

There is no index and no search. Profiles are reachable by the author link on a
post and by the publisher line on a listing, which is discovery by reading
rather than by looking someone up.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

from datetime import datetime, timedelta, timezone
import re
from fastapi.responses import RedirectResponse
from app.services.discussion_guard import (
    _EMAIL_RE, _PHONE_RE, _digits, check_body,
)
from app.services.csrf import CSRF_FORM_FIELD, validate_csrf_token
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import settings
from app.services.user_auth import get_request_user
from app.services.opportunity_visibility import public_opportunity_clause
from app.database import get_session
from app.models import Opportunity, User
from app.models.discussion_post import DiscussionPost
from app.models.enums import DiscussionModeration, OpportunityStatus
from app.templates_config import templates

def _public_base_url() -> str:
    """The site's own address, for links that people will share.

    Defined here rather than imported from app.routes.accounts: this module is
    imported by the router registry, and importing another router module is how
    the last circular import started. Same precedence as accounts.py - the
    PUBLIC_BASE_URL setting wins, and an empty string keeps a local run honest
    instead of guessing the domain.
    """
    for attr in ("public_base_url", "site_url", "base_url"):
        value = getattr(settings, attr, None)
        if value:
            return str(value).rstrip("/")
    return ""


router = APIRouter(tags=["people"])

POSTS_SHOWN = 20
LISTINGS_SHOWN = 20


def _split_links(raw: Optional[str]) -> list[str]:
    """Newline-separated, http(s) only, deduped, at most three."""
    if not raw:
        return []
    out: list[str] = []
    for line in raw.splitlines():
        url = line.strip()
        if not url.lower().startswith(("http://", "https://")):
            continue
        if url not in out:
            out.append(url)
        if len(out) == 3:
            break
    return out


@router.get("/people/{handle}", response_class=HTMLResponse)
async def contributor_profile(
    handle: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    found = await session.execute(
        select(User).where(User.handle == handle.strip().lower())
    )
    user = found.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="Profile not found")

    # Option A: a profile only claims listings that are actually live for the
    # public right now - ACTIVE + the same visibility gate the rest of the
    # site uses. Needs-verification, draft, high-risk and other unpublished
    # items do not appear, do not count, and do not earn the Publisher badge.
    listing_rows = await session.execute(
        select(Opportunity)
        .where(Opportunity.created_by_user_id == user.id)
        .where(Opportunity.status == OpportunityStatus.ACTIVE)
        .where(public_opportunity_clause(Opportunity.id))
        .order_by(Opportunity.created_at.desc())
        .limit(LISTINGS_SHOWN)
    )
    listings = listing_rows.scalars().all()

    # Approved posts only. Held, rejected and removed posts must never appear:
    # a profile that reveals them tells readers what is under review.
    post_rows = await session.execute(
        select(DiscussionPost)
        .where(DiscussionPost.user_id == user.id)
        .where(DiscussionPost.moderation_state == DiscussionModeration.APPROVED)
        .options(selectinload(DiscussionPost.opportunity))
        .order_by(DiscussionPost.created_at.desc(), DiscussionPost.id.desc())
        .limit(POSTS_SHOWN)
    )
    posts = post_rows.scalars().all()

    approved_count = await session.execute(
        select(func.count(DiscussionPost.id))
        .where(DiscussionPost.user_id == user.id)
        .where(DiscussionPost.moderation_state == DiscussionModeration.APPROVED)
    )
    total_posts = approved_count.scalar_one()

    approved_listings = await session.execute(
        select(func.count(Opportunity.id))
        .where(Opportunity.created_by_user_id == user.id)
        .where(Opportunity.status == OpportunityStatus.ACTIVE)
        .where(public_opportunity_clause(Opportunity.id))
    )
    total_listings = approved_listings.scalar_one()

    # Who is asking, and do they already get alerts from this publisher.
    # Read here rather than in the template: Jinja cannot query, and a missing
    # name in Jinja is not an error - it is a silent falsy value, which is
    # exactly how the button shipped switched off.
    viewer = get_request_user(request)
    notify_on = False
    notify_count = 0
    try:
        from app.services.notification_alerts import alert_count, is_getting_alerts

        notify_count = await alert_count(session, user.id)
        notify_on = await is_getting_alerts(
            session, getattr(viewer, "id", None), user.id
        )
    except Exception:
        # The table may not exist yet on a deployment that has not migrated. A
        # profile must still render: it shows no count and an inactive button
        # rather than a 500, and the reason is logged.
        logger.exception("Could not read notification alerts for a profile")
        notify_count, notify_on = 0, False

    return templates.TemplateResponse(
        "people/profile.html",
        {
            "request": request,
            "person": user,
            "listings": listings,
            "posts": posts,
            "total_posts": total_posts,
            "total_listings": total_listings,
            "posts_hidden": max(0, total_posts - len(posts)),
            "links": _split_links(user.external_links),
            "role": "Publisher" if total_listings else "Member",
            "is_publisher": bool(total_listings),
            "joined": user.created_at.strftime("%B %Y") if user.created_at else None,
            "base_url": _public_base_url(),
            # The button was in the template and was never given these, so it
            # always rendered "Notify me" and an empty count. A viewer who is
            # not signed in is offered a sign-in link instead of a button that
            # would bounce them somewhere without doing anything.
            "notify_signed_in": viewer is not None,
            "notify_on": notify_on,
            "notify_count": notify_count,
        },
    )


# ---------------------------------------------------------------------------
# Editing your own public profile
# ---------------------------------------------------------------------------

HANDLE_RE = re.compile(r"^[a-z0-9_-]{3,30}$")
HANDLE_RESERVED = {
    "admin",
    "account",
    "accounts",
    "api",
    "people",
    "me",
    "new",
    "edit",
    "login",
    "logout",
    "register",
    "settings",
    "profile",
    "help",
    "about",
    "opportunities",
    "reports",
    "saved",
    "tools",
    "checker",
    "community",
    "legal",
    "privacy",
    "terms",
    "support",
    "radar",
    "null",
    "undefined",
}
HANDLE_CHANGE_COOLDOWN = timedelta(days=30)
MAX_BIO = 500
MAX_LINKS = 3


def _handle_problem(raw: str) -> str | None:
    """Return a message if the handle cannot be used, or None if it can."""
    handle = (raw or "").strip().lower()
    if not handle:
        return "Choose a handle."
    if not HANDLE_RE.match(handle):
        return ("A handle is 3 to 30 characters: lowercase letters, numbers, "
                "underscores and hyphens only.")
    if handle in HANDLE_RESERVED:
        return "That handle is reserved. Choose another."
    return None


def _clean_bio(raw: str) -> str:
    """Trimmed, length-bounded, and refused if it contains a link or contact.

    Same guard as a discussion post. A bio is public text nobody reviews before
    it appears, so it gets the same rule rather than a weaker one.
    """
    bio = (raw or "").strip()
    if len(bio) > MAX_BIO:
        raise ValueError(f"Keep your bio under {MAX_BIO} characters.")
    try:
        check_body(bio)
    except ValueError as exc:
        # check_body speaks about "your post", because it was written for the
        # discussion form. Saying "post" on a profile form is confusing, so the
        # rule is the same but the sentence is re-worded.
        raise ValueError(
            "Your bio cannot contain links, phone numbers or email addresses. "
            "Put web addresses in the links field below."
        ) from exc
    return bio


def _clean_links(raw: str) -> str:
    """Newline-separated http(s) URLs, at most three, no contacts or funnels."""
    urls: list[str] = []
    for line in (raw or "").splitlines():
        url = line.strip()
        if not url:
            continue
        if not url.lower().startswith(("http://", "https://")):
            raise ValueError("Links must start with http:// or https://.")
        # check_body refuses domains, which is what a URL is: this line would
        # reject the very thing we are asking for, so only the contact rules
        # apply here - see _link_problem below.
        urls.append(url)
    if len(urls) > MAX_LINKS:
        raise ValueError(f"At most {MAX_LINKS} links.")
    seen: list[str] = []
    for url in urls:
        if url not in seen:
            seen.append(url)
    return "\n".join(seen)


def _link_problem(url: str) -> str | None:
    """A link may be a web address, but must not carry a phone or email."""
    if _EMAIL_RE.search(url):
        return "That link contains an email address."
    if _PHONE_RE.search(url) and 9 <= _digits(url) <= 15:
        return "That link contains a phone number."
    return None


def _as_utc(value):
    """Treat a naive datetime as UTC.

    Postgres returns timezone-aware datetimes for TIMESTAMPTZ; SQLite returns
    naive ones. Subtracting one from the other raises TypeError, so both sides
    are normalised first rather than assuming the database behaves like
    production does.
    """
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


@router.get("/people/me/edit", response_class=HTMLResponse)
async def edit_profile_page(
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    user = getattr(request.state, "current_user", None)
    if user is None:
        return RedirectResponse("/account/login?next=/people/me/edit", status_code=303)

    # The form now lives on the profile page, the address the account
    # menu already promises. This keeps old bookmarks and any shared
    # link working instead of returning a 404.
    return RedirectResponse("/account/profile", status_code=303)


@router.post("/people/me/edit", response_class=HTMLResponse)
async def edit_profile_submit(
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    user = getattr(request.state, "current_user", None)
    if user is None:
        return RedirectResponse("/account/login?next=/people/me/edit", status_code=303)

    form = await request.form()

    if not validate_csrf_token(form.get(CSRF_FORM_FIELD),
                               getattr(request.state, "csrf_nonce", None)):
        return templates.TemplateResponse(
            "people/edit.html",
            {"request": request, "user": user,
             "links": _split_links(user.external_links),
             "error": "Your session expired. Reload and try again.",
             "message": None, "max_bio": MAX_BIO, "max_links": MAX_LINKS},
            status_code=403,
        )

    def bounce(message: str, code: int = 400):
        return templates.TemplateResponse(
            "people/edit.html",
            {"request": request, "user": user,
             "links": _split_links(form.get("links") or user.external_links),
             "error": message, "message": None,
             "max_bio": MAX_BIO, "max_links": MAX_LINKS},
            status_code=code,
        )

    raw_handle = (form.get("handle") or "").strip().lower()

    problem = _handle_problem(raw_handle)
    if problem:
        return bounce(problem)

    # Same rule as /account/profile, from app/services/handle_rules.py. An empty
    # field leaves the handle alone; it does not delete it. This route used to
    # write user.handle unconditionally, which is how a handle vanished after a
    # save and left its owner staring at a 404.
    from app.services.handle_rules import desired_handle, handle_is_taken

    want_handle = desired_handle(raw_handle, user.handle)
    if want_handle != (user.handle or ""):
        problem = _handle_problem(want_handle)
        if problem:
            return bounce(problem)
        # Uniqueness, case-insensitively. The database index is the real guard;
        # this turns a 500 into a sentence.
        if await handle_is_taken(session, User, want_handle, getattr(user, "id", None)):
            return bounce("That handle is taken. Choose another.")

    try:
        bio = _clean_bio(form.get("bio") or "")
        links = _clean_links(form.get("links") or "")
    except ValueError as exc:
        return bounce(str(exc))

    for url in _split_links(links):
        link_problem = _link_problem(url)
        if link_problem:
            return bounce(link_problem)

    # No stamp, and no write when the field was left empty.
    user.handle = want_handle
    user.bio = bio or None
    user.external_links = links or None
    user.updated_at = datetime.now(timezone.utc)
    session.add(user)
    await session.commit()
    await session.refresh(user)

    return RedirectResponse("/account/profile", status_code=303)


# ---------------------------------------------------------------------------
# Notify me: storage only, no delivery yet
# ---------------------------------------------------------------------------

@router.post("/people/{handle}/notify", response_class=HTMLResponse)
async def toggle_notify(
    handle: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """Subscribe or unsubscribe from a publisher's new listings.

    Signed-in only: an alert has to know who to tell. The button reads Notify me
    before, Alerts on after, and the count on the page is a fact - nothing sorts
    or ranks by it.

    Delivery is not built. This records the intent, so the button is honest
    about what it did rather than promising an email nobody sends yet.
    """
    target = (await session.execute(
        select(User).where(User.handle == handle.strip().lower())
    )).scalars().first()
    if not target:
        raise HTTPException(status_code=404, detail="Profile not found")

    watcher = get_request_user(request)
    if not watcher:
        return RedirectResponse(f"/account/login?next=/people/{target.handle}",
                                status_code=303)

    form = await request.form()
    if not validate_csrf_token(form.get(CSRF_FORM_FIELD),
                              getattr(request.state, "csrf_nonce", None)):
        return RedirectResponse(f"/people/{target.handle}", status_code=303)

    if watcher.id != target.id:
        from app.services.notification_alerts import toggle_alerts

        try:
            await toggle_alerts(session, watcher.id, target.id)
        except Exception:
            # A button must not turn a public profile into a 500. The session is
            # rolled back so the failure leaves nothing half-written, the reason
            # goes to the log, and the visitor lands back on the page with the
            # button in the state the database actually holds.
            await session.rollback()
            logger.exception("Could not toggle notification alerts")

    return RedirectResponse(f"/people/{target.handle}", status_code=303)
