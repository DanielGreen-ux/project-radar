"""Validation and one-time token helpers for ordinary user accounts."""
import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.config import settings
from app.models import AccountToken, User

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
TOKEN_LIFETIME = timedelta(minutes=45)


def normalize_email(raw: str) -> str:
    email = (raw or "").strip().lower()
    if len(email) > 254 or not EMAIL_RE.fullmatch(email):
        raise ValueError("Enter a valid email address.")
    return email


def validate_password(password: str) -> str | None:
    if len(password) < 12:
        return "Use at least 12 characters for your password."
    if "\x00" in password:
        return "That password contains a character that cannot be used."
    # bcrypt has a 72-byte input limit; reject rather than silently truncate.
    if len(password.encode("utf-8")) > 72:
        return "Use a password of at most 72 UTF-8 bytes."
    return None


def clean_display_name(raw: str | None) -> str | None:
    value = " ".join((raw or "").split()).strip()
    if not value:
        return None
    if len(value) > 40:
        raise ValueError("Display names must be 40 characters or fewer.")
    if any(ord(ch) < 32 for ch in value):
        raise ValueError("That display name is not valid.")
    return value


def _token_digest(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


async def create_account_token(
    session: AsyncSession,
    user: User,
    purpose: str,
    *,
    pending_email: str | None = None,
) -> str:
    """Create a fresh bearer token; only its SHA-256 digest is persisted."""
    now = datetime.now(timezone.utc)
    active = (
        await session.execute(
            select(AccountToken).where(
                AccountToken.user_id == user.id,
                AccountToken.purpose == purpose,
                AccountToken.consumed_at.is_(None),
            )
        )
    ).scalars().all()
    for previous in active:
        previous.consumed_at = now

    raw_token = secrets.token_urlsafe(32)
    session.add(AccountToken(
        user_id=user.id,
        purpose=purpose,
        token_hash=_token_digest(raw_token),
        pending_email=pending_email,
        created_at=now,
        expires_at=now + TOKEN_LIFETIME,
    ))
    await session.flush()
    return raw_token


async def invalidate_pending_account_tokens(
    session: AsyncSession, user_id: int
) -> None:
    """Make any outstanding recovery/change links for the account unusable."""
    now = datetime.now(timezone.utc)
    await session.execute(
        update(AccountToken)
        .where(
            AccountToken.user_id == user_id,
            AccountToken.consumed_at.is_(None),
        )
        .values(consumed_at=now)
        .execution_options(synchronize_session=False)
    )
    await session.flush()


async def account_token_is_valid(
    session: AsyncSession, raw_token: str, purpose: str
) -> bool:
    if not raw_token or len(raw_token) > 128:
        return False
    now = datetime.now(timezone.utc)
    result = await session.execute(
        select(AccountToken.id).where(
            AccountToken.token_hash == _token_digest(raw_token),
            AccountToken.purpose == purpose,
            AccountToken.consumed_at.is_(None),
            AccountToken.expires_at > now,
        ).limit(1)
    )
    return result.first() is not None


async def consume_account_token(
    session: AsyncSession,
    raw_token: str,
    purpose: str,
) -> AccountToken | None:
    """Atomically consume one unexpired token of the expected purpose."""
    if not raw_token or len(raw_token) > 128:
        return None
    digest = _token_digest(raw_token)
    now = datetime.now(timezone.utc)
    token = (
        await session.execute(
            select(AccountToken).where(
                AccountToken.token_hash == digest,
                AccountToken.purpose == purpose,
                AccountToken.consumed_at.is_(None),
                AccountToken.expires_at > now,
            )
        )
    ).scalars().first()
    if not token:
        return None

    result = await session.execute(
        update(AccountToken)
        .where(
            AccountToken.id == token.id,
            AccountToken.consumed_at.is_(None),
            AccountToken.expires_at > now,
        )
        .values(consumed_at=now)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        return None
    token.consumed_at = now
    await session.flush()
    return token


def account_action_url(request, path: str) -> str:
    """Construct links from configured public origin, never an untrusted Host in prod."""
    base = settings.public_base_url.strip().rstrip("/")
    if not base:
        base = str(request.base_url).rstrip("/")
    return base + path
