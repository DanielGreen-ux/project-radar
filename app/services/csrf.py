"""Session-bound CSRF protection for admin and ordinary-user forms.

A signed nonce cookie is set independently of authentication so login and
registration forms are protected too. Form/header tokens include that nonce;
a token copied from another browser session will not validate.
"""
import hmac
import secrets

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.config import settings

CSRF_FORM_FIELD = "csrf_token"
CSRF_COOKIE_NAME = "radar_csrf_session"
CSRF_MAX_AGE_SECONDS = 12 * 60 * 60

_nonce_serializer = URLSafeTimedSerializer(
    settings.secret_key, salt="radar-csrf-nonce-v1"
)
_token_serializer = URLSafeTimedSerializer(
    settings.secret_key, salt="radar-csrf-token-v1"
)


def create_csrf_nonce() -> str:
    """Create a signed, browser-specific nonce for the HttpOnly CSRF cookie."""
    return _nonce_serializer.dumps(secrets.token_urlsafe(32))


def csrf_nonce_is_valid(nonce: str | None) -> bool:
    if not nonce:
        return False
    try:
        _nonce_serializer.loads(nonce, max_age=CSRF_MAX_AGE_SECONDS)
    except (SignatureExpired, BadSignature):
        return False
    return True


def generate_csrf_token(nonce: str) -> str:
    """Return a short-lived token bound to the signed nonce cookie."""
    return _token_serializer.dumps({
        "nonce": nonce,
        "random": secrets.token_urlsafe(16),
    })


def validate_csrf_token(token: str | None, nonce: str | None) -> bool:
    """Validate the token signature, age, and browser-specific nonce binding."""
    if not token or not nonce or not csrf_nonce_is_valid(nonce):
        return False
    try:
        payload = _token_serializer.loads(token, max_age=CSRF_MAX_AGE_SECONDS)
    except (SignatureExpired, BadSignature):
        return False
    if not isinstance(payload, dict) or not isinstance(payload.get("nonce"), str):
        return False
    return hmac.compare_digest(payload["nonce"], nonce)
