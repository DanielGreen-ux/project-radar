"""Request dependencies for ordinary user accounts and API form protection."""
from fastapi import HTTPException, Request

from app.models import User
from app.services.csrf import validate_csrf_token
from app.services.user_auth import get_request_user


async def require_user(request: Request) -> User:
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
