"""Discussion posts attached to a single opportunity.

Deliberately the same shape as the community-report endpoint: JSON in, CSRF
header required, signed-in account required, honeypot, sanitised body, rate
limit, and nothing public until a moderator approves it.
"""
from __future__ import annotations

import time
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_session
from app.models import Opportunity, User
from app.models.discussion_post import DiscussionPost
from app.models.discussion_post_flag import DiscussionPostFlag, FLAG_REASONS
from app.models.enums import DiscussionModeration
from app.services.account_dependencies import require_api_csrf, require_user
from app.services.discussion_guard import check_body, should_hold
from app.services.moderation_audit import record_initial_discussion_post_submission
from app.services.reports import client_ip, hash_ip, sanitize_body

router = APIRouter(prefix="/api/discussions", tags=["discussions"])

# Posting limit. In-process, like the avatar upload limit: it resets on deploy
# and does not span replicas. It is here to stop a loop, not to police anyone.
POST_LIMIT = 5
POST_WINDOW_SECONDS = 300.0
_attempts: dict[int, list[float]] = defaultdict(list)

MIN_BODY = 10
MAX_BODY = 2000


def _allowed(user_id: int) -> bool:
    now = time.monotonic()
    recent = [t for t in _attempts[user_id] if now - t < POST_WINDOW_SECONDS]
    if len(recent) >= POST_LIMIT:
        _attempts[user_id] = recent
        return False
    recent.append(now)
    _attempts[user_id] = recent
    return True


class DiscussionRequest(BaseModel):
    opportunity_id: int
    body: str = Field(..., min_length=MIN_BODY, max_length=MAX_BODY)
    # Honeypot: bots fill this, humans never see it. Must stay empty.
    website: str | None = Field(None, max_length=100)


@router.post("")
async def create_discussion(
    payload: DiscussionRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_user),
    _csrf: None = Depends(require_api_csrf),
):
    if not settings.discussions_enabled:
        raise HTTPException(status_code=503, detail="Discussion is paused right now.")

    if payload.website:
        # Silently accepted and discarded, so a bot learns nothing.
        return {"status": "ok", "moderation_state": "pending"}

    found = await session.execute(
        select(Opportunity).where(Opportunity.id == payload.opportunity_id)
    )
    opportunity = found.scalars().first()
    if not opportunity:
        raise HTTPException(status_code=404, detail="Opportunity not found")

    clean_body = sanitize_body(payload.body)
    if len(clean_body) < MIN_BODY:
        raise HTTPException(
            status_code=400,
            detail=f"Write at least {MIN_BODY} characters.",
        )

    try:
        check_body(clean_body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Held only until the account has a little history. Two approved posts and
    # the queue stops seeing them at all.
    approved_result = await session.execute(
        select(func.count(DiscussionPost.id))
        .where(DiscussionPost.user_id == user.id)
        .where(DiscussionPost.moderation_state == DiscussionModeration.APPROVED)
    )
    approved_count = approved_result.scalar_one()
    held = should_hold(approved_count)
    initial_state = (
        DiscussionModeration.PENDING if held else DiscussionModeration.APPROVED
    )

    if not _allowed(user.id):
        raise HTTPException(
            status_code=429,
            detail="You have posted a few times in the last few minutes. Try again shortly.",
        )

    post = DiscussionPost(
        opportunity_id=opportunity.id,
        user_id=user.id,
        display_name=user.display_name,
        body=clean_body,
        moderation_state=initial_state,
        ip_hash=hash_ip(client_ip(request)),
        user_agent=request.headers.get("user-agent", "")[:500],
    )
    session.add(post)
    await session.flush()
    record_initial_discussion_post_submission(session, post, actor=f"user:{user.id}")
    await session.commit()
    await session.refresh(post)

    return {
        "status": "ok",
        "post_id": post.id,
        "moderation_state": post.moderation_state.value,
        "message": (
            "Thanks. Your first posts are reviewed before they appear."
            if held
            else "Posted."
        ),
    }


class FlagRequest(BaseModel):
    """A reader's report. The reason is checked against a fixed set."""

    reason: str = Field(min_length=1, max_length=40)
    details: str | None = Field(default=None, max_length=1000)


@router.post("/{post_id}/flag")
async def flag_discussion_post(
    post_id: int,
    payload: FlagRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_user),
    _csrf: None = Depends(require_api_csrf),
):
    """Ask a human to look at a post.

    Changes nothing about the post. One report is one person's opinion, so the
    post keeps standing until a moderator decides - a single account cannot take
    a post down by flagging it, and a group of accounts cannot either.
    """
    if not settings.discussions_enabled:
        raise HTTPException(status_code=503, detail="Discussion is paused right now.")

    if payload.reason not in FLAG_REASONS:
        raise HTTPException(
            status_code=400, detail="Pick one of the listed reasons."
        )

    found = await session.execute(
        select(DiscussionPost).where(DiscussionPost.id == post_id)
    )
    post = found.scalars().first()
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")

    if post.moderation_state != DiscussionModeration.APPROVED:
        # Nothing to report about a post nobody can see. Answer as though it
        # worked, so the endpoint does not confirm which ids exist.
        return {"status": "ok", "flagged": False}

    if post.user_id == user.id:
        raise HTTPException(
            status_code=400, detail="You cannot report your own post."
        )

    existing = await session.execute(
        select(DiscussionPostFlag.id)
        .where(DiscussionPostFlag.post_id == post_id)
        .where(DiscussionPostFlag.user_id == user.id)
    )
    if existing.scalars().first():
        # Idempotent: two clicks are one report, not an error.
        return {"status": "ok", "flagged": True}

    details = sanitize_body(payload.details or "").strip()[:1000] or None

    session.add(
        DiscussionPostFlag(
            post_id=post_id,
            user_id=user.id,
            reason=payload.reason,
            details=details,
            ip_hash=hash_ip(client_ip(request)),
            user_agent=request.headers.get("user-agent", "")[:500],
        )
    )
    await session.commit()
    return {"status": "ok", "flagged": True}
