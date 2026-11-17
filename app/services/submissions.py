"""Submission handling: validation, anti-spam, and the duplicate check.

The public form is the one place anyone can write into the database, so the
rules live here rather than in the route: one definition of what a valid
submission looks like, one place to change the limits.
"""

import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Opportunity, Submission, SubmissionKind
from app.services.opportunity_visibility import public_opportunity_clause

MIN_BODY = 10
MAX_BODY = 2000
RATE_LIMIT_WINDOW = timedelta(minutes=10)
# A real person may send feedback and then a correction; a flood is still a flood.
MAX_SUBMISSIONS_PER_WINDOW = 3
DUPLICATE_WINDOW = timedelta(hours=24)

CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class SubmissionError(Exception):
    """A problem the person can fix. The message is shown to them as-is."""


def clean_text(raw: str, limit: int = MAX_BODY) -> str:
    text = CONTROL_CHARS_RE.sub("", raw or "")
    text = text.replace("\r\n", "\n").strip()
    return text[:limit]


def clean_url(raw: str) -> str:
    """A normalised http(s) URL, or SubmissionError. Never trusts the scheme."""
    candidate = (raw or "").strip()
    if not candidate:
        return ""
    if not re.match(r"^https?://", candidate, re.IGNORECASE):
        candidate = "https://" + candidate
    try:
        parsed = urlparse(candidate)
    except ValueError:
        raise SubmissionError("That link does not look like a web address.")
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise SubmissionError("That link does not look like a web address.")
    if "." not in parsed.hostname:
        raise SubmissionError("That link is missing a domain name.")
    return candidate[:500]


def validate_email(raw: str) -> str:
    candidate = (raw or "").strip()
    if not candidate:
        return ""
    if not EMAIL_RE.match(candidate) or len(candidate) > 200:
        raise SubmissionError("That email address does not look right.")
    return candidate


async def check_rate_limit(
    session: AsyncSession, ip_hash: str, user_id: int | None = None
) -> None:
    since = datetime.now(timezone.utc) - RATE_LIMIT_WINDOW
    by_ip = (
        await session.execute(
            select(Submission.id)
            .where(Submission.ip_hash == ip_hash)
            .where(Submission.created_at >= since)
            .limit(MAX_SUBMISSIONS_PER_WINDOW + 1)
        )
    ).all()
    by_user = []
    if user_id is not None:
        by_user = (
            await session.execute(
                select(Submission.id)
                .where(Submission.user_id == user_id)
                .where(Submission.created_at >= since)
                .limit(MAX_SUBMISSIONS_PER_WINDOW + 1)
            )
        ).all()
    if len(by_ip) >= MAX_SUBMISSIONS_PER_WINDOW or len(by_user) >= MAX_SUBMISSIONS_PER_WINDOW:
        raise SubmissionError(
            "You have sent several messages in the last ten minutes. "
            "Please wait a little before sending another."
        )


async def check_duplicate(session: AsyncSession, ip_hash: str, body: str) -> None:
    since = datetime.now(timezone.utc) - DUPLICATE_WINDOW
    existing = (
        await session.execute(
            select(Submission)
            .where(Submission.ip_hash == ip_hash)
            .where(Submission.body == body)
            .where(Submission.created_at >= since)
            .limit(1)
        )
    ).scalars().first()
    if existing:
        raise SubmissionError("You have already sent this message. It is waiting for review.")


async def find_listing_by_url(session: AsyncSession, url: str) -> Opportunity | None:
    """If the submitted link matches a listing we already have, say so.

    Stops the most common wasted submission - someone suggesting an opportunity
    that is already published - without accusing them of anything.
    """
    if not url:
        return None
    host = urlparse(url).hostname or ""
    host = host.lower().removeprefix("www.")
    if not host:
        return None

    opportunities = (
        await session.execute(
            select(Opportunity)
            .where(Opportunity.official_url.is_not(None))
            .where(public_opportunity_clause(Opportunity.id))
        )
    ).scalars().all()
    for opportunity in opportunities:
        official = urlparse(opportunity.official_url or "").hostname or ""
        if official.lower().removeprefix("www.") == host:
            return opportunity
    return None


def describe_kind(kind: SubmissionKind) -> str:
    return {
        SubmissionKind.FEEDBACK: "Feedback",
        SubmissionKind.DISPUTE: "Correction or dispute",
        SubmissionKind.OPPORTUNITY: "Opportunity suggestion",
    }.get(kind, "Message")
