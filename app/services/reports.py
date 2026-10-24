import hashlib
import re
from datetime import datetime, timedelta, timezone
from ipaddress import ip_address

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import CommunityReport, ReportModeration


RATE_LIMIT_WINDOW = timedelta(minutes=5)
DUPLICATE_WINDOW = timedelta(hours=24)

SCRIPT_TAG_RE = re.compile(r"<\s*(script|iframe|object|embed|style)\b[^>]*>.*?<\s*/\s*\1\s*>", re.IGNORECASE | re.DOTALL)
ANY_TAG_RE = re.compile(r"<[^>]+>")
CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def hash_ip(ip: str) -> str:
    """Salted SHA-256 of an IP. Never store raw IPs."""
    salt = settings.secret_key.encode("utf-8")
    return hashlib.sha256(salt + ip.encode("utf-8")).hexdigest()


def sanitize_body(text: str) -> str:
    """Remove script tags, other tags, and control characters."""
    text = SCRIPT_TAG_RE.sub("", text)
    text = ANY_TAG_RE.sub("", text)
    text = CONTROL_CHARS_RE.sub("", text)
    return text.strip()


async def check_rate_limit(
    session: AsyncSession, ip_hash: str, user_id: int | None = None
) -> tuple[bool, str | None]:
    """Returns (allowed, reason_if_denied), enforcing both IP and account limits."""
    since = datetime.now(timezone.utc) - RATE_LIMIT_WINDOW
    by_ip = await session.execute(
        select(CommunityReport.id)
        .where(CommunityReport.ip_hash == ip_hash)
        .where(CommunityReport.created_at >= since)
        .limit(1)
    )
    if by_ip.first():
        return False, "Please wait a few minutes before submitting another report."
    if user_id is not None:
        by_user = await session.execute(
            select(CommunityReport.id)
            .where(CommunityReport.user_id == user_id)
            .where(CommunityReport.created_at >= since)
            .limit(1)
        )
        if by_user.first():
            return False, "Please wait a few minutes before submitting another report."
    return True, None


async def check_duplicate(session: AsyncSession, ip_hash: str, body: str) -> bool:
    """True if the same body was submitted by the same IP within DUPLICATE_WINDOW."""
    since = datetime.now(timezone.utc) - DUPLICATE_WINDOW
    result = await session.execute(
        select(CommunityReport)
        .where(CommunityReport.ip_hash == ip_hash)
        .where(CommunityReport.body == body)
        .where(CommunityReport.created_at >= since)
        .limit(1)
    )
    return result.scalars().first() is not None


def client_ip(request) -> str:
    """Extract a client IP without trusting arbitrary production X-Forwarded-For.

    Railway's edge supplies X-Real-IP with the remote client address. In
    production use that provider-set header; if it is absent or invalid, fall
    back to the transport peer rather than accepting a user-controlled XFF.
    In development, XFF remains useful for local proxy/tunnel testing.
    """
    if settings.is_production:
        real_ip = request.headers.get("x-real-ip")
        if real_ip:
            try:
                return str(ip_address(real_ip.strip()))
            except ValueError:
                pass
        return request.client.host if request.client else "unknown"

    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        candidate = forwarded.split(",", 1)[0].strip()
        try:
            return str(ip_address(candidate))
        except ValueError:
            pass
    return request.client.host if request.client else "unknown"