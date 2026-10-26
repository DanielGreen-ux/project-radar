"""Request dependencies for ordinary user accounts and API form protection."""
from fastapi import HTTPException, Request

from app.config import settings
from app.models import User
from app.services.csrf import validate_csrf_token
from app.services.user_auth import get_request_user


ACCOUNTS_DISABLED_DETAIL = (
    "User accounts and account-required contributions are temporarily unavailable."
)


def require_accounts_enabled() -> None:
    """Fail closed when public-only mode is explicitly enabled."""
    if not settings.accounts_enabled:
        raise HTTPException(status_code=503, detail=ACCOUNTS_DISABLED_DETAIL)


def require_community_votes_enabled() -> None:
    """Keep votes independently disabled unless both explicit gates are open."""
    if not settings.community_votes_enabled:
        raise HTTPException(
            status_code=503,
            detail="Community helpful votes are not enabled.",
        )
    require_accounts_enabled()


async def require_user(request: Request) -> User:
    require_accounts_enabled()
    user = get_request_user(request)
    if not user or not user.is_active:
        raise HTTPException(
            status_code=401,
            detail="An account is required to contribute. Sign in or create an account, then try again.",
        )
    return user


async def require_api_csrf(request: Request) -> None:
    if not validate_csrf_token(
        request.headers.get("x-csrf-token"), request.state.csrf_nonce
    ):
        raise HTTPException(
            status_code=403,
            detail="Your session expired. Reload the page and try again.",
        )
