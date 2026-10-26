"""Privacy-conscious rules and display queries for community report votes.

Vote rows contain no IP address, user-agent, direction/downvote, or voter profile
fields. Rate-limit keys live only in this worker's memory; a shared counter store
is required before operating multiple workers or instances.
"""
from collections import deque
from datetime import datetime, timedelta, timezone
from threading import Lock
import time
from typing import Iterable

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import (
    CommunityReport,
    CommunityReportVote,
    CommunityReportVoteSuppression,
    ReportModeration,
    User,
)
from app.models.types import utcnow


REPORT_VOTE_WINDOW_SECONDS = 60 * 60
REPORT_VOTE_MAX_PER_ACCOUNT_PER_HOUR = 30
REPORT_VOTE_MAX_PER_IP_PER_HOUR = 60
REPORT_VOTE_MIN_ACCOUNT_AGE = timedelta(hours=24)
PUBLIC_VOTE_COUNT_THRESHOLD = 3
RATE_BUCKET_LIMIT = 50_000

_vote_account_attempts: dict[int, deque[float]] = {}
_vote_ip_attempts: dict[str, deque[float]] = {}
_vote_rate_lock = Lock()


def user_can_vote(user: User, *, now: datetime | None = None) -> bool:
    """Whether the account currently meets the verification/age requirement."""
    if not user or not user.is_active or user.email_verified_at is None:
        return False
    now = now or utcnow()
    created_at = user.created_at
    verified_at = user.email_verified_at
    if created_at is None:
        return False
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    if verified_at.tzinfo is None:
        verified_at = verified_at.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    cutoff = now - REPORT_VOTE_MIN_ACCOUNT_AGE
    return created_at <= cutoff and verified_at <= now


def _recent(bucket: dict, key, now: float) -> deque[float]:
    stamps = bucket.get(key)
    if stamps is None:
        return deque()
    cutoff = now - REPORT_VOTE_WINDOW_SECONDS
    while stamps and stamps[0] <= cutoff:
        stamps.popleft()
    if not stamps:
        bucket.pop(key, None)
        return deque()
    return stamps


def allow_and_record_vote_add(user_id: int, ip_key: str) -> bool:
    """Atomically enforce per-account and per-IP in-process add limits.

    `ip_key` must be a salted hash. This helper never receives or persists the
    raw address. Removes and idempotent duplicate adds do not consume capacity.
    """
    now = time.monotonic()
    with _vote_rate_lock:
        account_stamps = _recent(_vote_account_attempts, user_id, now)
        ip_stamps = _recent(_vote_ip_attempts, ip_key, now)
        if (
            len(account_stamps) >= REPORT_VOTE_MAX_PER_ACCOUNT_PER_HOUR
            or len(ip_stamps) >= REPORT_VOTE_MAX_PER_IP_PER_HOUR
        ):
            return False

        if (
            user_id not in _vote_account_attempts
            and len(_vote_account_attempts) >= RATE_BUCKET_LIMIT
        ):
            _vote_account_attempts.pop(next(iter(_vote_account_attempts)))
        if (
            ip_key not in _vote_ip_attempts
            and len(_vote_ip_attempts) >= RATE_BUCKET_LIMIT
        ):
            _vote_ip_attempts.pop(next(iter(_vote_ip_attempts)))

        account_stamps.append(now)
        ip_stamps.append(now)
        _vote_account_attempts[user_id] = account_stamps
        _vote_ip_attempts[ip_key] = ip_stamps
        return True


async def public_vote_context(
    session: AsyncSession,
    report_ids: Iterable[int],
    voter_user_id: int | None,
) -> tuple[dict[int, int], set[int]]:
    """Return thresholded counts and only the requesting user's vote state.

    Call only for report-card listings, never for Pulse, risk, moderation, or
    opportunity-rating calculations. Counts omit suppressed or presently
    ineligible accounts and omit every public value below the privacy threshold.
    """
    if not settings.community_votes_enabled or not settings.accounts_enabled:
        return {}, set()
    ids = {int(report_id) for report_id in report_ids if report_id is not None}
    if not ids:
        return {}, set()

    now = utcnow()
    eligible_before = now - REPORT_VOTE_MIN_ACCOUNT_AGE
    counts_result = await session.execute(
        select(
            CommunityReportVote.report_id,
            func.count(func.distinct(CommunityReportVote.user_id)),
        )
        .join(User, User.id == CommunityReportVote.user_id)
        .join(CommunityReport, CommunityReport.id == CommunityReportVote.report_id)
        .outerjoin(
            CommunityReportVoteSuppression,
            CommunityReportVoteSuppression.user_id == CommunityReportVote.user_id,
        )
        .where(CommunityReportVote.report_id.in_(ids))
        .where(CommunityReport.moderation_state == ReportModeration.APPROVED)
        .where(User.is_active.is_(True))
        .where(User.email_verified_at.is_not(None))
        .where(User.email_verified_at <= now)
        .where(User.created_at <= eligible_before)
        .where(CommunityReportVoteSuppression.user_id.is_(None))
        .group_by(CommunityReportVote.report_id)
    )
    counts = {
        int(report_id): int(count)
        for report_id, count in counts_result.all()
        if int(count) >= PUBLIC_VOTE_COUNT_THRESHOLD
    }

    own_votes: set[int] = set()
    if voter_user_id is not None:
        own_result = await session.execute(
            select(CommunityReportVote.report_id)
            .join(CommunityReport, CommunityReport.id == CommunityReportVote.report_id)
            .where(CommunityReportVote.user_id == voter_user_id)
            .where(CommunityReportVote.report_id.in_(ids))
            .where(CommunityReport.moderation_state == ReportModeration.APPROVED)
        )
        own_votes = {int(report_id) for report_id in own_result.scalars().all()}
    return counts, own_votes
