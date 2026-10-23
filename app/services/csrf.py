"""
CSRF protection for the admin console.

The console uses plain HTML form POSTs, so every state-changing request needs a
token the attacker's page cannot produce. Tokens are signed with SECRET_KEY via
itsdangerous (already a dependency) rather than stored server-side, which keeps
this stateless and correct across multiple workers.

A signed token - not a session-bound one - because the login form itself needs
a token, and at that point there is no session cookie yet.
"""
import secrets

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.config import settings

CSRF_FORM_FIELD = "csrf_token"
CSRF_MAX_AGE_SECONDS = 12 * 60 * 60

_serializer = URLSafeTimedSerializer(settings.secret_key, salt="radar-csrf-v1")


def generate_csrf_token() -> str:
    """Return a fresh signed token. Safe to call on every render."""
    return _serializer.dumps(secrets.token_urlsafe(16))


def validate_csrf_token(token: str | None) -> bool:
    """True only for a token this app signed, within the max age."""
    if not token:
        return False
    try:
        _serializer.loads(token, max_age=CSRF_MAX_AGE_SECONDS)
    except (SignatureExpired, BadSignature):
        return False
    return True
