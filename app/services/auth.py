from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import Request, HTTPException, Depends
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from passlib.context import CryptContext
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.config import settings
from app.database import get_session
from app.models import AdminUser, Submission, SubmissionStatus, ToolSuggestion


pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

_serializer = URLSafeTimedSerializer(
    secret_key=settings.secret_key,
    salt="radar-console-session-v1",
)

COOKIE_NAME = "radar_console_session"
SESSION_LIFETIME_SECONDS = settings.session_lifetime_hours * 3600


# ---------- Password hashing ----------

def hash_password(plain: str) -> str:
    return pwd_context.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return pwd_context.verify(plain, hashed)
    except Exception:
        return False


# ---------- Session tokens ----------

def create_session_token(admin_id: int, username: str) -> str:
    payload = {
        "aid": admin_id,
        "u": username,
        "iat": int(datetime.now(timezone.utc).timestamp()),
    }
    return _serializer.dumps(payload)


def read_session_token(token: str) -> Optional[dict]:
    try:
        return _serializer.loads(token, max_age=SESSION_LIFETIME_SECONDS)
    except SignatureExpired:
        return None
    except BadSignature:
        return None


# ---------- FastAPI dependencies ----------

async def current_admin(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> AdminUser:
    """
    Returns the logged-in admin, or raises a 303 redirect to the login page.
    Use as a dependency in admin route handlers.
    """
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=303, headers={"Location": f"{settings.admin_url_prefix}/login"})

    payload = read_session_token(token)
    if not payload:
        raise HTTPException(status_code=303, headers={"Location": f"{settings.admin_url_prefix}/login"})

    result = await session.execute(
        select(AdminUser).where(AdminUser.id == payload["aid"])
    )
    admin = result.scalars().first()

    if not admin or not admin.is_active:
        raise HTTPException(status_code=303, headers={"Location": f"{settings.admin_url_prefix}/login"})

    # Reuse the authenticated admin request to populate the global inbox badge.
    # The indexed status column keeps this count cheap for the small manual queue.
    unread = await session.execute(
        select(func.count(Submission.id)).where(Submission.status == SubmissionStatus.NEW)
    )
    request.state.new_submissions_count = unread.scalar_one()
    pending_tool_suggestions = await session.execute(
        select(func.count(ToolSuggestion.id)).where(ToolSuggestion.status == "pending")
    )
    request.state.pending_tool_suggestions_count = pending_tool_suggestions.scalar_one()
    return admin
