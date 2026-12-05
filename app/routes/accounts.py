"""Public user account registration, sessions, profiles, and recovery."""

from datetime import timedelta
import re
from sqlalchemy import func
from app.services.discussion_guard import check_body
from app.services.discussion_guard import _EMAIL_RE, _PHONE_RE, _digits

from datetime import timedelta
import re
from sqlalchemy import func
from app.services.discussion_guard import check_body
from app.services.discussion_guard import _EMAIL_RE, _PHONE_RE, _digits

from datetime import timedelta
import re
from sqlalchemy import func
from app.services.discussion_guard import check_body
from app.services.discussion_guard import _EMAIL_RE, _PHONE_RE, _digits

from datetime import timedelta
import re
from sqlalchemy import func
from app.services.discussion_guard import check_body
from app.services.discussion_guard import _EMAIL_RE, _PHONE_RE, _digits

from datetime import timedelta
import re
from sqlalchemy import func
from app.services.discussion_guard import check_body
from app.services.discussion_guard import _EMAIL_RE, _PHONE_RE, _digits

from datetime import timedelta
import re
from sqlalchemy import func
from app.services.discussion_guard import check_body
from app.services.discussion_guard import _EMAIL_RE, _PHONE_RE, _digits

from datetime import timedelta
import re
from sqlalchemy import func
from app.services.discussion_guard import check_body
from app.services.discussion_guard import _EMAIL_RE, _PHONE_RE, _digits

from datetime import timedelta
import re
from sqlalchemy import func
from app.services.discussion_guard import check_body
from app.services.discussion_guard import _EMAIL_RE, _PHONE_RE, _digits

from datetime import timedelta
import re
from sqlalchemy import func
from app.services.discussion_guard import check_body
from app.services.discussion_guard import _EMAIL_RE, _PHONE_RE, _digits

from datetime import timedelta
import re
from sqlalchemy import func
from app.services.discussion_guard import check_body
from app.services.discussion_guard import _EMAIL_RE, _PHONE_RE, _digits
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import asyncio
import secrets
import logging
import time
from urllib.parse import urlencode

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_session
from app.models import User
from app.services.account_email import send_account_email
from app.services.account_dependencies import require_accounts_enabled
from app.services.account_security import (
    account_action_url,
    account_token_is_valid,
    clean_display_name,
    consume_account_token,
    create_account_token,
    invalidate_pending_account_tokens,
    normalize_email,
    validate_password,
)
from app.services.csrf import CSRF_FORM_FIELD, validate_csrf_token
from app.services.reports import client_ip
from app.services.user_auth import (
    USER_COOKIE_NAME,
    USER_SESSION_LIFETIME_SECONDS,
    create_user_session_token,
    get_request_user,
    hash_user_password,
    is_safe_next_path,
    verify_user_password,
)
from app.templates_config import templates

logger = logging.getLogger(__name__)
router = APIRouter(
    prefix="/account",
    tags=["accounts"],
    dependencies=[Depends(require_accounts_enabled)],
)

LOGIN_FAILURE_LIMIT = 5
LOGIN_WINDOW_SECONDS = 15 * 60
SIGNUP_LIMIT = 5
SIGNUP_WINDOW_SECONDS = 60 * 60
RECOVERY_LIMIT = 3
RECOVERY_WINDOW_SECONDS = 15 * 60
RECOVERY_MIN_RESPONSE_SECONDS = 0.25
EMAIL_ACTION_LIMIT = 3
EMAIL_ACTION_WINDOW_SECONDS = 30 * 60
PASSWORD_REAUTH_LIMIT = 5
PASSWORD_REAUTH_WINDOW_SECONDS = 15 * 60
RATE_BUCKET_LIMIT = 10_000
_login_failures: dict[str, list[float]] = defaultdict(list)
_signup_attempts: dict[str, list[float]] = defaultdict(list)
_recovery_attempts: dict[str, list[float]] = defaultdict(list)
_email_action_attempts: dict[str, list[float]] = defaultdict(list)
_password_reauth_failures: dict[str, list[float]] = defaultdict(list)
# Make nonexistent-account logins perform a bcrypt verification too, reducing
# response-time differences that could otherwise reveal registered addresses.
_DUMMY_PASSWORD_HASH = hash_user_password(secrets.token_urlsafe(32))


def _render(request: Request, page: str, *, status_code: int = 200, **context):
    return templates.TemplateResponse(
        f"account/{page}.html",
        {"request": request, **context},
        status_code=status_code,
    )



# The unwrapped renderer, captured before _render is redefined below.
_render_account_page = _render
def _csrf_valid(form, request: Request) -> bool:
    return validate_csrf_token(
        form.get(CSRF_FORM_FIELD), request.state.csrf_nonce
    )


def _safe_destination(raw: str | None, fallback: str = "/account") -> str:
    return raw if is_safe_next_path(raw) else fallback


def _login_redirect(request: Request) -> RedirectResponse:
    path = request.url.path
    if request.url.query:
        path += "?" + request.url.query
    query = urlencode({"next": path})
    return RedirectResponse(f"/account/login?{query}", status_code=303)


def _set_user_cookie(response: RedirectResponse, user: User) -> None:
    response.set_cookie(
        key=USER_COOKIE_NAME,
        value=create_user_session_token(user.id, user.session_version),
        max_age=USER_SESSION_LIFETIME_SECONDS,
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
        path="/",
    )


def _clear_user_cookie(response: RedirectResponse) -> None:
    response.delete_cookie(USER_COOKIE_NAME, path="/")


def _rate_key(request: Request, identifier: str = "") -> str:
    return f"{client_ip(request)}|{identifier.strip().lower()}"


def _recent_count(bucket: dict[str, list[float]], key: str, window: int) -> int:
    now = time.monotonic()
    recent = [stamp for stamp in bucket.get(key, []) if now - stamp < window]
    if recent:
        bucket[key] = recent
    else:
        bucket.pop(key, None)
    return len(recent)


def _record(bucket: dict[str, list[float]], key: str) -> None:
    if key not in bucket and len(bucket) >= RATE_BUCKET_LIMIT:
        bucket.pop(next(iter(bucket)))
    bucket.setdefault(key, []).append(time.monotonic())


def _verify_current_password(user: User, supplied: str) -> tuple[bool, str | None, int]:
    key = f"user:{user.id}"
    if _recent_count(
        _password_reauth_failures, key, PASSWORD_REAUTH_WINDOW_SECONDS
    ) >= PASSWORD_REAUTH_LIMIT:
        return False, "Too many current-password attempts. Please try again in 15 minutes.", 429
    if not verify_user_password(supplied, user.password_hash):
        _record(_password_reauth_failures, key)
        return False, "Current password is incorrect.", 400
    _password_reauth_failures.pop(key, None)
    return True, None, 200


async def _deliver_recovery_email(email: str, link: str) -> None:
    try:
        await send_account_email(
            email,
            "Reset your Radar password",
            "A password reset was requested for your Radar account. Open this link within 45 minutes:\n\n"
            + link
            + "\n\nIf you did not request this, you can ignore this message.",
        )
    except Exception:
        logger.exception("Could not send password recovery email")


async def _pad_recovery_response(started_at: float) -> None:
    remaining = RECOVERY_MIN_RESPONSE_SECONDS - (time.monotonic() - started_at)
    if remaining > 0:
        await asyncio.sleep(remaining)


def _send_form_message(request: Request, message: str, *, page: str = "login", status: int = 200, **extra):
    return _render(request, page, status_code=status, message=message, **extra)


@router.get("/register", response_class=HTMLResponse)
async def register_page(request: Request, next: str | None = None):
    user = get_request_user(request)
    if user:
        return RedirectResponse(_safe_destination(next), status_code=303)
    return _render(
        request,
        "register",
        error=None,
        values={},
        next_path=_safe_destination(next, "/"),
    )


@router.post("/register", response_class=HTMLResponse)
async def register_submit(request: Request, session: AsyncSession = Depends(get_session)):
    form = await request.form()
    email_raw = (form.get("email") or "").strip()
    display_raw = (form.get("display_name") or "").strip()
    next_path = _safe_destination(form.get("next"), "/")
    values = {"email": email_raw, "display_name": display_raw}

    def fail(message: str, status: int = 400):
        return _render(
            request, "register", status_code=status, error=message,
            values=values, next_path=next_path,
        )

    if not _csrf_valid(form, request):
        return fail("Your session expired. Reload this page and try again.", 403)
    if (form.get("website") or "").strip():
        return fail("We could not create that account.")

    key = _rate_key(request)
    if _recent_count(_signup_attempts, key, SIGNUP_WINDOW_SECONDS) >= SIGNUP_LIMIT:
        return fail("Too many account attempts from this connection. Please try again later.", 429)
    _record(_signup_attempts, key)

    password = form.get("password") or ""
    password_confirm = form.get("password_confirm") or ""
    try:
        email = normalize_email(email_raw)
        display_name = clean_display_name(display_raw)
    except ValueError as exc:
        return fail(str(exc))
    password_error = validate_password(password)
    if password_error:
        return fail(password_error)
    if password != password_confirm:
        return fail("The passwords do not match.")

    existing = (
        await session.execute(select(User).where(User.email == email))
    ).scalars().first()
    if existing:
        return fail("We could not create that account. If you already registered, sign in.", 409)

    user = User(
        email=email,
        password_hash=hash_user_password(password),
        display_name=display_name,
        is_active=True,
        email_verified_at=None,
    )
    session.add(user)
    try:
        await session.commit()
        await session.refresh(user)
    except IntegrityError:
        await session.rollback()
        return fail("We could not create that account. If you already registered, sign in.", 409)

    response = RedirectResponse(next_path, status_code=303)
    _set_user_cookie(response, user)
    return response


@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, next: str | None = None, message: str | None = None):
    user = get_request_user(request)
    if user:
        return RedirectResponse(_safe_destination(next), status_code=303)
    return _render(
        request,
        "login",
        error=None,
        message=message,
        email="",
        next_path=_safe_destination(next, "/"),
    )


@router.post("/login", response_class=HTMLResponse)
async def login_submit(request: Request, session: AsyncSession = Depends(get_session)):
    form = await request.form()
    email_raw = (form.get("email") or "").strip()
    next_path = _safe_destination(form.get("next"), "/")

    def fail(message: str, status: int = 401):
        return _render(
            request, "login", status_code=status, error=message,
            message=None, email=email_raw, next_path=next_path,
        )

    if not _csrf_valid(form, request):
        return fail("Your session expired. Reload this page and try again.", 403)
    try:
        email = normalize_email(email_raw)
    except ValueError:
        email = email_raw.lower()[:254]

    key = _rate_key(request, email)
    if _recent_count(_login_failures, key, LOGIN_WINDOW_SECONDS) >= LOGIN_FAILURE_LIMIT:
        return fail("Too many failed sign-in attempts. Please try again in 15 minutes.", 429)

    user = (
        await session.execute(select(User).where(User.email == email))
    ).scalars().first()
    password = form.get("password") or ""
    password_too_long = len(password.encode("utf-8")) > 72
    password_to_check = "x" * 72 if password_too_long else password
    password_hash = user.password_hash if user else _DUMMY_PASSWORD_HASH
    password_valid = verify_user_password(password_to_check, password_hash)
    if not user or not user.is_active or password_too_long or not password_valid:
        _record(_login_failures, key)
        return fail("Invalid email or password.")

    _login_failures.pop(key, None)
    user.last_login_at = datetime.now(timezone.utc)
    user.updated_at = user.last_login_at
    session.add(user)
    await session.commit()
    await session.refresh(user)

    response = RedirectResponse(next_path, status_code=303)
    _set_user_cookie(response, user)
    return response


@router.post("/logout")
async def logout(request: Request):
    form = await request.form()
    if not _csrf_valid(form, request):
        return _send_form_message(
            request, "Your session expired. Reload and try again.",
            page="login", status=403, error="Your session expired. Reload and try again.",
            email="", next_path="/",
        )
    response = RedirectResponse("/", status_code=303)
    _clear_user_cookie(response)
    return response


@router.get("", response_class=HTMLResponse)
async def account_page(request: Request, message: str | None = None):
    user = get_request_user(request)
    if not user:
        return _login_redirect(request)
    messages = {
        "email-verified": "Email address confirmed.",
    }
    # One page became two; the old URL keeps working.
    location = "/account/profile"
    if message:
        location = location + "?" + urlencode({"message": message})
    return RedirectResponse(location, status_code=303)


@router.post("/profile/display-name", response_class=HTMLResponse)
async def update_display_name(request: Request, session: AsyncSession = Depends(get_session)):
    user = get_request_user(request)
    if not user:
        return _login_redirect(request)
    form = await request.form()
    if not _csrf_valid(form, request):
        return _render(request, "profile_page", status_code=403, user=user,
                       error="Your session expired. Reload and try again.", message=None, **_page_context(user, request))
    try:
        user.display_name = clean_display_name(form.get("display_name"))
    except ValueError as exc:
        return _render(request, "profile_page", status_code=400, user=user, error=str(exc), message=None, **_page_context(user, request))
    user.updated_at = datetime.now(timezone.utc)
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return _render(request, "profile_page", user=user, error=None, message="Profile updated.", **_page_context(user, request))


@router.post("/profile/change-password", response_class=HTMLResponse)
async def change_password(request: Request, session: AsyncSession = Depends(get_session)):
    user = get_request_user(request)
    if not user:
        return _login_redirect(request)
    form = await request.form()
    if not _csrf_valid(form, request):
        return _render(request, "settings_page", status_code=403, user=user,
                       error="Your session expired. Reload and try again.", message=None)
    current_password = form.get("current_password") or ""
    new_password = form.get("new_password") or ""
    confirm = form.get("new_password_confirm") or ""
    current_password_valid, reauth_error, reauth_status = _verify_current_password(
        user, current_password
    )
    if not current_password_valid:
        return _render(request, "settings_page", status_code=reauth_status, user=user,
                       error=reauth_error, message=None)
    password_error = validate_password(new_password)
    if password_error:
        return _render(request, "settings_page", status_code=400, user=user,
                       error=password_error, message=None)
    if new_password != confirm:
        return _render(request, "settings_page", status_code=400, user=user,
                       error="The new passwords do not match.", message=None)

    user.password_hash = hash_user_password(new_password)
    user.session_version += 1
    user.updated_at = datetime.now(timezone.utc)
    await invalidate_pending_account_tokens(session, user.id)
    session.add(user)
    await session.commit()
    await session.refresh(user)
    response = RedirectResponse("/account/settings", status_code=303)
    _set_user_cookie(response, user)
    return response


@router.post("/profile/change-email", response_class=HTMLResponse)
async def request_email_change(request: Request, session: AsyncSession = Depends(get_session)):
    user = get_request_user(request)
    if not user:
        return _login_redirect(request)
    form = await request.form()
    if not _csrf_valid(form, request):
        return _render(request, "settings_page", status_code=403, user=user,
                       error="Your session expired. Reload and try again.", message=None)
    current_password_valid, reauth_error, reauth_status = _verify_current_password(
        user, form.get("current_password") or ""
    )
    if not current_password_valid:
        return _render(request, "settings_page", status_code=reauth_status, user=user,
                       error=reauth_error, message=None)
    try:
        new_email = normalize_email(form.get("new_email") or "")
    except ValueError as exc:
        return _render(request, "settings_page", status_code=400, user=user, error=str(exc), message=None)
    if new_email == user.email:
        return _render(request, "settings_page", user=user, error=None,
                       message="That is already the email on this account.")
    exists = (
        await session.execute(select(User).where(User.email == new_email, User.id != user.id))
    ).scalars().first()
    if exists:
        return _render(request, "settings_page", status_code=409, user=user,
                       error="That email address cannot be used.", message=None)
    action_key = f"email-change:{user.id}"
    if _recent_count(_email_action_attempts, action_key, EMAIL_ACTION_WINDOW_SECONDS) >= EMAIL_ACTION_LIMIT:
        return _render(request, "settings_page", status_code=429, user=user,
                       error="Too many email-change requests. Please try again later.", message=None)
    _record(_email_action_attempts, action_key)

    raw_token = await create_account_token(
        session, user, "email_change", pending_email=new_email
    )
    link = account_action_url(
        request, "/account/email-action?" + urlencode({"token": raw_token, "purpose": "email_change"})
    )
    try:
        await send_account_email(
            new_email,
            "Confirm your Radar email change",
            "To confirm this email address for your Radar account, open this link within 45 minutes:\n\n"
            + link
            + "\n\nIf you did not request this change, you can ignore this message.",
        )
        await session.commit()
    except Exception:
        await session.rollback()
        logger.exception("Could not send account email-change message")
        return _render(request, "settings_page", status_code=503, user=user,
                       error="We could not send the confirmation email right now. Please try again later.",
                       message=None)
    if settings.smtp_host:
        message = "Check the new address for a confirmation link. Your account email has not changed yet."
    else:
        message = (
            "No email was sent in this development run. The confirmation link is in the "
            "app server console. Your account email has not changed yet."
        )
    return _render(request, "settings_page", user=user, error=None, message=message)


@router.post("/profile/send-verification", response_class=HTMLResponse)
async def send_verification(request: Request, session: AsyncSession = Depends(get_session)):
    user = get_request_user(request)
    if not user:
        return _login_redirect(request)
    form = await request.form()
    if not _csrf_valid(form, request):
        return _render(request, "settings_page", status_code=403, user=user,
                       error="Your session expired. Reload and try again.", message=None)
    if user.email_verified_at:
        return _render(request, "settings_page", user=user, error=None, message="Your email is already verified.")
    action_key = f"verify-email:{user.id}"
    if _recent_count(_email_action_attempts, action_key, EMAIL_ACTION_WINDOW_SECONDS) >= EMAIL_ACTION_LIMIT:
        return _render(request, "settings_page", status_code=429, user=user,
                       error="Too many verification requests. Please try again later.", message=None)
    _record(_email_action_attempts, action_key)
    raw_token = await create_account_token(session, user, "verify_email")
    link = account_action_url(
        request, "/account/email-action?" + urlencode({"token": raw_token, "purpose": "verify_email"})
    )
    try:
        await send_account_email(
            user.email,
            "Verify your Radar email address",
            "To verify the email address on your Radar account, open this link within 45 minutes:\n\n"
            + link
            + "\n\nIf you did not request this, you can ignore this message.",
        )
        await session.commit()
    except Exception:
        await session.rollback()
        logger.exception("Could not send account verification message")
        return _render(request, "settings_page", status_code=503, user=user,
                       error="We could not send the verification email right now. Please try again later.",
                       message=None)
    if settings.smtp_host:
        message = "Check your inbox for a verification link. You can still contribute while unverified."
    else:
        message = (
            "No email was sent in this development run. The verification link is in the "
            "app server console. You can still contribute while unverified."
        )
    return _render(request, "settings_page", user=user, error=None, message=message)


@router.get("/email-action", response_class=HTMLResponse)
async def email_action_page(
    request: Request,
    token: str = "",
    purpose: str = "",
    session: AsyncSession = Depends(get_session),
):
    valid = purpose in {"verify_email", "email_change"} and await account_token_is_valid(
        session, token, purpose
    )
    if not valid:
        return _render(request, "email_action", token="", purpose="",
                       error="This link is invalid, has already been used, or has expired.")
    return _render(request, "email_action", token=token, purpose=purpose, error=None)


@router.post("/email-action", response_class=HTMLResponse)
async def email_action_submit(request: Request, session: AsyncSession = Depends(get_session)):
    form = await request.form()
    token_value = (form.get("token") or "").strip()
    purpose = (form.get("purpose") or "").strip()
    if not _csrf_valid(form, request):
        return _render(request, "email_action", status_code=403, token=token_value,
                       purpose=purpose, error="Your session expired. Reload this page and try again.")
    if purpose not in {"verify_email", "email_change"}:
        return _render(request, "email_action", token="", purpose="",
                       error="This link is invalid or has expired.")

    action = await consume_account_token(session, token_value, purpose)
    if not action:
        await session.rollback()
        return _render(request, "email_action", token="", purpose="",
                       error="This link is invalid, has already been used, or has expired.")
    user = await session.get(User, action.user_id)
    if not user or not user.is_active:
        await session.rollback()
        return _render(request, "email_action", token="", purpose="",
                       error="This link is invalid or has expired.")

    now = datetime.now(timezone.utc)
    if purpose == "email_change":
        if not action.pending_email:
            await session.rollback()
            return _render(request, "email_action", token="", purpose="",
                           error="This link is invalid or has expired.")
        duplicate = (
            await session.execute(select(User).where(
                User.email == action.pending_email, User.id != user.id
            ))
        ).scalars().first()
        if duplicate:
            await session.rollback()
            return _render(request, "email_action", token="", purpose="",
                           error="That email address can no longer be used.")
        user.email = action.pending_email
        user.session_version += 1
        await invalidate_pending_account_tokens(session, user.id)
    user.email_verified_at = now
    user.updated_at = now
    session.add(user)
    await session.commit()
    await session.refresh(user)

    response = RedirectResponse("/account?message=email-verified", status_code=303)
    if get_request_user(request) and get_request_user(request).id == user.id:
        _set_user_cookie(response, user)
    return response


@router.get("/forgot-password", response_class=HTMLResponse)
async def forgot_password_page(request: Request, message: str | None = None):
    if get_request_user(request):
        return RedirectResponse("/account", status_code=303)
    return _render(request, "forgot_password", email="", error=None, message=message)


@router.post("/forgot-password", response_class=HTMLResponse)
async def forgot_password_submit(
    request: Request,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
):
    started_at = time.monotonic()
    form = await request.form()
    email_raw = (form.get("email") or "").strip()
    if not _csrf_valid(form, request):
        return _render(request, "forgot_password", status_code=403, email=email_raw,
                       error="Your session expired. Reload and try again.", message=None)
    key = _rate_key(request)
    if _recent_count(_recovery_attempts, key, RECOVERY_WINDOW_SECONDS) >= RECOVERY_LIMIT:
        return _render(request, "forgot_password", status_code=429, email=email_raw,
                       error="Too many recovery requests. Please try again later.", message=None)
    _record(_recovery_attempts, key)

    # Always return the same confirmation so an address cannot be probed for account existence.
    generic = "If an active account uses that address, a recovery link will be sent shortly."
    if not settings.smtp_host and not settings.is_production:
        generic += " In development without SMTP, any generated link is printed in the app server console."
    try:
        email = normalize_email(email_raw)
    except ValueError:
        await _pad_recovery_response(started_at)
        return _render(request, "forgot_password", email="", error=None, message=generic)

    user = (
        await session.execute(select(User).where(User.email == email, User.is_active.is_(True)))
    ).scalars().first()
    if user:
        try:
            raw_token = await create_account_token(session, user, "password_reset")
            link = account_action_url(
                request, "/account/reset-password?" + urlencode({"token": raw_token})
            )
            await session.commit()
            # Do not wait for SMTP: response timing must not reveal whether an
            # account exists. A small floor also smooths the database lookup.
            background_tasks.add_task(_deliver_recovery_email, user.email, link)
        except Exception:
            await session.rollback()
            logger.exception("Could not create password recovery request")

    await _pad_recovery_response(started_at)
    return _render(request, "forgot_password", email="", error=None, message=generic)


@router.get("/reset-password", response_class=HTMLResponse)
async def reset_password_page(
    request: Request,
    token: str = "",
    session: AsyncSession = Depends(get_session),
):
    if not await account_token_is_valid(session, token, "password_reset"):
        return _render(request, "reset_password", token="",
                       error="This recovery link is invalid, has already been used, or has expired.")
    return _render(request, "reset_password", token=token, error=None)


@router.post("/reset-password", response_class=HTMLResponse)
async def reset_password_submit(request: Request, session: AsyncSession = Depends(get_session)):
    form = await request.form()
    raw_token = (form.get("token") or "").strip()
    if not _csrf_valid(form, request):
        return _render(request, "reset_password", status_code=403, token=raw_token,
                       error="Your session expired. Reload and try again.")
    password = form.get("password") or ""
    confirm = form.get("password_confirm") or ""
    password_error = validate_password(password)
    if password_error:
        return _render(request, "reset_password", status_code=400, token=raw_token, error=password_error)
    if password != confirm:
        return _render(request, "reset_password", status_code=400, token=raw_token,
                       error="The passwords do not match.")

    action = await consume_account_token(session, raw_token, "password_reset")
    if not action:
        await session.rollback()
        return _render(request, "reset_password", status_code=400, token="",
                       error="This recovery link is invalid, has already been used, or has expired.")
    user = await session.get(User, action.user_id)
    if not user or not user.is_active:
        await session.rollback()
        return _render(request, "reset_password", status_code=400, token="",
                       error="This recovery link is invalid or has expired.")

    now = datetime.now(timezone.utc)
    user.password_hash = hash_user_password(password)
    # Completing the email-link recovery proves control of the account address.
    user.email_verified_at = now
    user.session_version += 1
    user.updated_at = now
    await invalidate_pending_account_tokens(session, user.id)
    session.add(user)
    await session.commit()
    return RedirectResponse(
        "/account/login?" + urlencode({"message": "Password reset. Sign in with your new password."}),
        status_code=303,
    )


# --- Profile and Settings ---------------------------------------------------
#
# One page became two. The POST handlers below still live at their existing
# URLs, so nothing that already links to them breaks; only what they render on
# success or error changes, and change_password's final redirect moves to the
# page that owns the password form.


def _profile_context(user, message=None, error=None):
    return {"user": user, "message": message, "error": error}


@router.get("/profile", response_class=HTMLResponse)
async def profile_page(request: Request, message: str | None = None):
    user = get_request_user(request)
    if not user:
        return _login_redirect(request)
    # /account forwards its ?message= here, so verification confirmations still
    # land on a page that shows them.
    messages = {
        "email-verified": "Email address confirmed.",
        "saved": "Picture updated.",
        "removed": "Picture removed. Your initials are shown again.",
    }
    if request.query_params.get("saved") == "1":
        message = "saved"
    elif request.query_params.get("removed") == "1":
        message = "removed"
    # Errors come back from the upload route as a query string. Jinja escapes
    # them, so a crafted ?error= is inert text rather than markup.
    error = request.query_params.get("error")
    return templates.TemplateResponse(
        "account/profile_page.html",
        {"request": request, **_profile_context(user, error=error, message=messages.get(message))},
    )


@router.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request):
    user = get_request_user(request)
    if not user:
        return _login_redirect(request)
    return templates.TemplateResponse(
        "account/settings_page.html",
        {"request": request, **_profile_context(user, error=None, message=None)},
    )


# ---------------------------------------------------------------------------
# Public details on the profile page: about, links, handle
# ---------------------------------------------------------------------------

PROFILE_HANDLE_RE = re.compile(r"^[a-z0-9_-]{3,30}$")
PROFILE_HANDLE_RESERVED = {
    "admin",
    "account",
    "accounts",
    "api",
    "people",
    "me",
    "new",
    "edit",
    "login",
    "logout",
    "register",
    "settings",
    "profile",
    "help",
    "about",
    "opportunities",
    "reports",
    "saved",
    "tools",
    "checker",
    "community",
    "legal",
    "privacy",
    "terms",
    "support",
    "radar",
    "null",
    "undefined",
}
PROFILE_HANDLE_COOLDOWN = timedelta(days=30)
PROFILE_MAX_BIO = 500
PROFILE_MAX_LINKS = 3
PROFILE_SAVE_PATH = "/account/profile/public-details"


def _profile_handle_problem(raw: str) -> str | None:
    """Return a message if the handle cannot be used, or None if it can."""
    handle = (raw or "").strip().lower()
    if not handle:
        return "Choose a handle."
    if not PROFILE_HANDLE_RE.match(handle):
        return ("A handle is 3 to 30 characters: lowercase letters, numbers, "
                "underscores and hyphens only.")
    if handle in PROFILE_HANDLE_RESERVED:
        return "That handle is reserved. Choose another."
    return None


def _profile_clean_bio(raw: str) -> str:
    """Trimmed, length-bounded, and refused if it contains a link or contact.

    The same guard a discussion post gets. A profile is public text nobody
    reviews before it appears, so it gets the same rule rather than a weaker one.
    """
    bio = (raw or "").strip()
    if len(bio) > PROFILE_MAX_BIO:
        raise ValueError(f"Keep your about text under {PROFILE_MAX_BIO} characters.")
    try:
        check_body(bio)
    except ValueError as exc:
        # check_body was written for the discussion form and speaks about "your
        # post". Same rule, sentence re-worded for this page.
        raise ValueError(
            "Your about text cannot contain links, phone numbers or email "
            "addresses. Put web addresses in the links field."
        ) from exc
    return bio


def _split_profile_links(raw) -> list[str]:
    """Newline-separated, http(s) only, deduped, at most three.

    Defined here rather than imported from app.routes.people: a router module
    importing another router module is how this file would acquire a circular
    import the moment people.py needs anything from accounts.py.
    """
    if not raw:
        return []
    out: list[str] = []
    for line in str(raw).splitlines():
        url = line.strip()
        if not url.lower().startswith(("http://", "https://")):
            continue
        if url not in out:
            out.append(url)
        if len(out) == PROFILE_MAX_LINKS:
            break
    return out


def _profile_clean_links(raw: str) -> str:
    """Newline-separated http(s) URLs, at most three, no contacts inside."""
    urls: list[str] = []
    for line in (raw or "").splitlines():
        url = line.strip()
        if not url:
            continue
        if not url.lower().startswith(("http://", "https://")):
            raise ValueError("Links must start with http:// or https://.")
        urls.append(url)
    if len(urls) > PROFILE_MAX_LINKS:
        raise ValueError(f"At most {PROFILE_MAX_LINKS} links.")
    seen: list[str] = []
    for url in urls:
        if url not in seen:
            seen.append(url)
    return "\n".join(seen)


def _profile_link_problem(url: str) -> str | None:
    """A link may be a web address, but must not carry a phone or email."""
    if _EMAIL_RE.search(url):
        return "That link contains an email address."
    if _PHONE_RE.search(url) and 9 <= _digits(url) <= 15:
        return "That link contains a phone number."
    return None


def _profile_as_utc(value):
    """Treat a naive datetime as UTC.

    Postgres returns aware datetimes for TIMESTAMPTZ, SQLite returns naive ones.
    Subtracting one from the other raises TypeError, so both sides are
    normalised rather than assuming the database behaves like production.
    """
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def format_day(value) -> str:
    """A date without a leading zero, on every platform.

    %-d is a GNU extension: it raises "Invalid format string" on Windows, which
    is the machine this ships to. %d then int() strips the zero portably.
    """
    return f"{int(value.strftime('%d'))} {value.strftime('%B %Y')}"


def _profile_handle_locked_until(user):
    """When the handle may next change, or None if it may change now."""
    changed = _profile_as_utc(getattr(user, "handle_set_at", None))
    if not changed:
        return None
    unlock = changed + PROFILE_HANDLE_COOLDOWN
    if _profile_as_utc(datetime.now(timezone.utc)) >= unlock:
        return None
    return unlock


def _page_context(user, request=None) -> dict:
    """Extra values the profile page needs, for a call site to merge in.

    NOT a wrapper around _render. An earlier version replaced _render with a
    function of the same name and stored the "original" afterwards - by which
    time the name already held the wrapper. Every account page then called
    itself until the stack died: RecursionError saving the display name, and a
    500 saving the profile. A call site that wants these values writes
    **_page_context(user, request); no global name is redefined, so nothing can recurse.
    """
    if user is None:
        return {}
    return _profile_public_context(user, request)


def _public_base_url() -> str:
    """The site's own address, for links that people will share.

    PUBLIC_BASE_URL wins when set. Otherwise the app's conventional setting is
    tried. Falling back to a relative path keeps the page working in a local
    run without pretending to know the domain.
    """
    for attr in ("public_base_url", "site_url", "base_url"):
        value = getattr(settings, attr, None)
        if value:
            return str(value).rstrip("/")
    return ""


def _public_origin(request=None) -> str:
    """The address this site is reached at, as a visitor would type it.

    Three sources, in order, and the order matters:

      1  PUBLIC_BASE_URL. The canonical domain, set deliberately. Wins always,
         so a deployment that sets it is unaffected by anything below.
      2  The forwarded headers. Railway ends TLS at its edge and proxies to the
         app over plain http, so inside the process the request looks like
         http://<internal host>. X-Forwarded-Proto and X-Forwarded-Host carry
         what the visitor actually typed.
      3  request.base_url. Correct in a local run, and the honest last resort.

    An empty string means the request told us nothing at all, and the one caller
    treats that as "cannot build an address" rather than pretending a path is
    one. Only the host is ever read; no header is trusted for anything else.
    """
    base = _public_base_url()
    if base:
        return base

    if request is None:
        return ""

    try:
        proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip()
        host = (request.headers.get("x-forwarded-host") or "").split(",")[0].strip()
        if not host:
            host = (request.headers.get("host") or "").split(",")[0].strip()
        if not proto:
            proto = getattr(request.url, "scheme", "") or "https"
        if host:
            return f"{proto}://{host}".rstrip("/")
    except Exception:                                          # noqa: BLE001
        pass

    try:
        return str(request.base_url).rstrip("/")
    except Exception:                                          # noqa: BLE001
        return ""


def _handle_share_link(user, request=None) -> dict:
    """The public address for this account, built once.

    Two keys used to describe one link - public_handle and profile_url - and the
    template tested one while printing the other. When they disagreed the row
    rendered the string "None", because Jinja prints a None value rather than
    treating it as missing. One helper, one answer:

        share_url     the absolute address, or None when there is no handle
        share_handle  the handle that address was built from, or None

    share_url is only ever a value a browser can hand to a visitor: never an
    empty string, never a relative path, so the copy button has nothing to copy
    that would fail on somebody else's phone.

    The base is PUBLIC_BASE_URL when the deployment sets it - that is the
    canonical domain, and a request behind a proxy reports the wrong host, which
    is how a share link once came out as http://...up.railway.app. When the
    setting is empty the base is taken from this request, which keeps a local
    run honest and the address still absolute.
    """
    handle = (getattr(user, "handle", None) or "").strip()
    if not handle:
        return {"share_handle": None, "share_url": None}

    base = _public_origin(request)
    if not base:
        return {"share_handle": None, "share_url": None}

    return {
        "share_handle": handle,
        "share_url": f"{base}/people/{handle}",
    }


def _profile_public_context(user, request=None) -> dict:
    """What the page needs to render the public-details sections."""
    links = _split_profile_links(getattr(user, "external_links", None))
    locked_until = _profile_handle_locked_until(user)
    handle = getattr(user, "handle", None)
    return {
        "public_links": links,
        "public_handle": handle,
        **_handle_share_link(user, request),
        "handle_locked": locked_until is not None,
        "handle_unlock_date": (format_day(locked_until) if locked_until else None),
        "handle_changed_date": (format_day(_profile_as_utc(user.handle_set_at))
                                if getattr(user, "handle_set_at", None) else None),
        # The same origin the share link uses, so anything else on the page
        # that needs an absolute address agrees with it.
        "base_url": _public_origin(request),
        "max_bio": PROFILE_MAX_BIO,
        "max_links": PROFILE_MAX_LINKS,
    }


@router.post("/profile/public-details", response_class=HTMLResponse)
async def update_public_details(request: Request,
                                session: AsyncSession = Depends(get_session)):
    """One save for about, links and handle.

    They live in the same row, so splitting them across three buttons would ask
    someone to press Save three times for one change, and would let the page
    show a half-applied profile after a failure on the third.
    """
    user = get_request_user(request)
    if not user:
        return _login_redirect(request)

    form = await request.form()
    if not _csrf_valid(form, request):
        return _render(request, "profile_page", status_code=403, user=user,
                       error="Your session expired. Reload and try again.",
                       message=None, **_profile_public_context(user, request))

    # Re-load inside this session: get_request_user builds the object for the
    # request, and writing to an instance the session does not hold silently
    # saves nothing.
    found = await session.execute(select(User).where(User.id == user.id))
    user = found.scalars().first()
    if not user:
        return _login_redirect(request)

    def bounce(message: str, code: int = 400):
        return _render(
            request, "profile_page", status_code=code, user=user,
            error=message, message=None,
            # Echo back what was submitted, so a rejected save does not throw
            # away the text someone just wrote. Merged explicitly rather than
            # passed alongside **_page_context(user, request): both supply these two
            # keys, and a duplicated keyword argument is a TypeError, not a
            # merge. The AST step skips this call because it already has a **.
            **{
                **_page_context(user, request),
                "public_links": [u.strip() for u in
                                 (form.get("links") or "").splitlines() if u.strip()],
                "public_handle": (form.get("handle") or "").strip().lower(),
            },
        )

    raw_handle = (form.get("handle") or "").strip().lower()
    current_handle = (user.handle or "")

    # A handle is optional: an empty field means "no link yet", not an error.
    if raw_handle:
        problem = _profile_handle_problem(raw_handle)
        if problem:
            return bounce(problem)

    if raw_handle != current_handle:
        if raw_handle and _profile_handle_locked_until(user):
            return bounce(
                "Your handle was changed recently. It can change again 30 days "
                "after the last change, because other people may have shared it."
            )
        if raw_handle:
            taken = await session.execute(
                select(User.id).where(func.lower(User.handle) == raw_handle)
            )
            if taken.scalars().first():
                return bounce("That handle is taken. Choose another.")

    try:
        bio = _profile_clean_bio(form.get("bio") or "")
        links = _profile_clean_links(form.get("links") or "")
    except ValueError as exc:
        return bounce(str(exc))

    for url in _split_profile_links(links):
        link_problem = _profile_link_problem(url)
        if link_problem:
            return bounce(link_problem)

    # A handle that already exists is never cleared by an empty field. Leaving
    # the box blank used to write NULL over it, and because the page re-rendered
    # afterwards the loss looked like the page forgetting rather than a save
    # doing damage. Two separate intents - keep it, or replace it - and there is
    # no third one that quietly deletes.
    submitted_handle = (raw_handle or "").strip().lower()
    if submitted_handle:
        if submitted_handle != current_handle:
            # The cooldown exists to stop churn on a handle people may already
            # have shared. It starts when an EXISTING handle is replaced, never
            # when a new account chooses its first one.
            if current_handle:
                user.handle_set_at = datetime.now(timezone.utc)
            user.handle = submitted_handle
    # No else: an empty field leaves the current handle alone.

    user.bio = bio or None
    user.external_links = links or None
    user.updated_at = datetime.now(timezone.utc)
    session.add(user)
    await session.commit()
    await session.refresh(user)

    return _render(request, "profile_page", user=user, error=None,
                   message="Profile updated.",
                   **_profile_public_context(user, request))
