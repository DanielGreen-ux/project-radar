"""
Business logic for tool suggestions: validation, rate limiting, sanitization.
"""
import hashlib
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import ToolSuggestion


VALID_CATEGORIES = {
    "security",
    "conversions",
    "developer",
    "opportunity_research",
    "tracking_time",
    "everyday",
    "other",
}

RATE_LIMIT_WINDOW = timedelta(minutes=10)
RATE_LIMIT_MAX = 3  # 3 suggestions per 10 minutes per IP

SCRIPT_TAG_RE = re.compile(r"<\s*(script|iframe|object|embed|style)\b[^>]*>.*?<\s*/\s*\1\s*>", re.IGNORECASE | re.DOTALL)
ANY_TAG_RE = re.compile(r"<[^>]+>")
CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ValidationError(ValueError):
    """Raised when a suggestion fails validation."""
    pass


class RateLimitError(ValueError):
    """Raised when the submitter has hit the rate limit."""
    pass


def hash_ip(ip: str) -> str:
    salt = settings.secret_key.encode("utf-8")
    return hashlib.sha256(salt + ip.encode("utf-8")).hexdigest()


def sanitize_text(text: str) -> str:
    text = SCRIPT_TAG_RE.sub("", text or "")
    text = ANY_TAG_RE.sub("", text)
    text = CONTROL_CHARS_RE.sub("", text)
    return text.strip()


def validate_email(email: str | None) -> str | None:
    if not email:
        return None
    email = email.strip()
    if not email:
        return None
    if len(email) > 200 or not EMAIL_RE.match(email):
        raise ValidationError("Please provide a valid email address.")
    return email


def validate_url(url: str | None) -> str | None:
    if not url:
        return None
    url = url.strip()
    if not url:
        return None
    if len(url) > 500:
        raise ValidationError("Reference URL is too long.")
    if not url.startswith(("http://", "https://")):
        raise ValidationError("Reference URL must start with http:// or https://.")
    return url


async def check_rate_limit(
    session: AsyncSession, ip_hash: str, user_id: int | None = None
) -> None:
    since = datetime.now(timezone.utc) - RATE_LIMIT_WINDOW
    by_ip = await session.execute(
        select(ToolSuggestion.id)
        .where(ToolSuggestion.ip_hash == ip_hash)
        .where(ToolSuggestion.created_at >= since)
        .limit(RATE_LIMIT_MAX + 1)
    )
    ip_count = len(by_ip.all())
    user_count = 0
    if user_id is not None:
        by_user = await session.execute(
            select(ToolSuggestion.id)
            .where(ToolSuggestion.user_id == user_id)
            .where(ToolSuggestion.created_at >= since)
            .limit(RATE_LIMIT_MAX + 1)
        )
        user_count = len(by_user.all())
    if ip_count >= RATE_LIMIT_MAX or user_count >= RATE_LIMIT_MAX:
        raise RateLimitError("Too many suggestions submitted. Please try again later.")


def validate_payload(data: dict) -> dict:
    """
    Validate and sanitize a suggestion payload. Returns a clean dict.
    Raises ValidationError on any failure.
    """
    tool_name = sanitize_text(data.get("tool_name") or "")[:100] or None
    category = (data.get("category") or "other").strip().lower()
    if category not in VALID_CATEGORIES:
        raise ValidationError("Please choose a valid category.")

    description = sanitize_text(data.get("description") or "")
    if len(description) < 10:
        raise ValidationError("Description must be at least 10 characters.")
    if len(description) > 2000:
        raise ValidationError("Description must be 2000 characters or fewer.")

    reason = sanitize_text(data.get("reason") or "")[:1000] or None

    reference_url = validate_url(data.get("reference_url"))
    email = validate_email(data.get("email"))

    return {
        "tool_name": tool_name,
        "category": category,
        "description": description,
        "reason": reason,
        "reference_url": reference_url,
        "email": email,
    }