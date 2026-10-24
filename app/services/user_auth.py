"""Authentication primitives for ordinary users.

User accounts deliberately use a different cookie and signing salt from the
admin console. A signed token never grants access to admin routes.
"""
from datetime import datetime, timezone
from typing import Optional

from fastapi import Request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from passlib.context import CryptContext

from app.config import settings

USER_COOKIE_NAME = "radar_user_session"
USER_SESSION_LIFETIME_SECONDS = settings.user_session_lifetime_hours * 60 * 60

_user_serializer = URLSafeTimedSerializer(
    secret_key=settings.secret_key,
    salt="radar-user-session-v1",
)
_user_pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_user_password(password: str) -> str:
    """Hash a password using bcrypt; the caller enforces bcrypt's byte limit."""
    return _user_pwd_context.hash(password)


def verify_user_password(password: str, password_hash: str) -> bool:
    try:
        return _user_pwd_context.verify(password, password_hash)
    except Exception:
        return False


def create_user_session_token(user_id: int, session_version: int) -> str:
    return _user_serializer.dumps({
        "uid": user_id,
        "sv": session_version,
        "iat": int(datetime.now(timezone.utc).timestamp()),
    })


def read_user_session_token(token: str | None) -> Optional[dict]:
    if not token:
        return None
    try:
        payload = _user_serializer.loads(
            token, max_age=USER_SESSION_LIFETIME_SECONDS
        )
    except (SignatureExpired, BadSignature):
        return None
    if not isinstance(payload, dict):
        return None
    if not isinstance(payload.get("uid"), int) or not isinstance(payload.get("sv"), int):
        return None
    return payload


def get_request_user(request: Request):
    """Return the account attached by the public-user middleware, if any."""
    return getattr(request.state, "current_user", None)


def is_safe_next_path(path: str | None) -> bool:
    """Allow only local absolute paths; block scheme-relative and backslash tricks."""
    if not path or not path.startswith("/") or path.startswith("//"):
        return False
    if "\\" in path or "\r" in path or "\n" in path:
        return False
    return True
