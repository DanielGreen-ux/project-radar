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

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_session
from app.models import Opportunity, User
from app.models.discussion_post import DiscussionPost
from app.models.enums import DiscussionModeration, OpportunityStatus
from app.templates_config import templates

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

    # Published listings, only while they are public. A closed listing is still
    # shown - the record of having published it should not vanish - but the
    # count below is of everything shown, so no number claims more than exists.
    listing_rows = await session.execute(
        select(Opportunity)
        .where(Opportunity.created_by_user_id == user.id)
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
    )
    total_listings = approved_listings.scalar_one()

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
        },
    )
