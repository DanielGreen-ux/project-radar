"""Avatar photo: upload, remove, and serve.

Kept out of accounts.py so the account module is not edited for one feature.
Every byte that arrives here goes through app.services.avatars.process_avatar,
which delegates the hostile-input handling to image_pipeline.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.user_auth import get_request_user

from app.database import get_session
from app.models.user import User
from app.services.avatars import avatars_ref, make_avatar_key, process_avatar
from app.services.image_pipeline import ImageRejected
from app.services.image_store import StorageError, delete_image, get_image, put_image
from app.templates_config import templates

router = APIRouter()

UPLOAD_PATH = "/account/profile/avatar"
MAX_FIELD = 400


def _csrf():
    """Resolve the CSRF helpers without hard-coding one name.

    The account routes validate CSRF through app.services.csrf. Looking the
    names up rather than importing them directly means a rename produces one
    clear message instead of an ImportError three frames down.
    """
    from app.services import csrf as module

    field = getattr(module, "CSRF_FORM_FIELD", "csrf_token")
    validate = getattr(module, "validate_csrf_token", None)
    if validate is None:
        raise RuntimeError(
            "app.services.csrf has no validate_csrf_token; check the CSRF helper name."
        )
    return field, validate


def _redirect(request: Request, query: str = "") -> RedirectResponse:
    target = UPLOAD_PATH + query
    return RedirectResponse(target, status_code=303)


@router.get(UPLOAD_PATH, response_class=HTMLResponse)
async def avatar_page(request: Request, session: AsyncSession = Depends(get_session)):
    user = get_request_user(request)
    if user is None:
        return RedirectResponse("/account/login?next=" + UPLOAD_PATH, status_code=303)
    return templates.TemplateResponse(
        "account/avatar_photo.html",
        {
            "request": request,
            "user": user,
            "csrf_field": _csrf()[0],
            "csrf_token": getattr(request.state, "csrf_nonce", ""),
            "saved": request.query_params.get("saved") == "1",
            "error": request.query_params.get("error"),
        },
    )


@router.post(UPLOAD_PATH)
async def avatar_upload(request: Request, session: AsyncSession = Depends(get_session)):
    user = get_request_user(request)
    if user is None:
        return RedirectResponse("/account/login?next=" + UPLOAD_PATH, status_code=303)

    form = await request.form()
    field, validate = _csrf()
    if not validate(form.get(field), getattr(request.state, "csrf_nonce", None)):
        return Response("Invalid CSRF token.", status_code=403)

    upload = form.get("image")
    if upload is None or not getattr(upload, "filename", ""):
        return _redirect(request, "?error=" + _quote("Choose an image first."))

    try:
        raw = await upload.read(4 * 1024 * 1024 + 1)
    except Exception:
        return _redirect(request, "?error=" + _quote("That file could not be read."))

    try:
        processed = process_avatar(raw)
    except ImageRejected as exc:
        return _redirect(request, "?error=" + _quote(str(exc)))

    token = uuid.uuid4().hex
    key = make_avatar_key(token)
    previous = getattr(user, "avatar_image_key", None)

    try:
        await put_image(key, processed.data)
    except StorageError as exc:
        return _redirect(request, "?error=" + _quote(f"Storage is not available: {exc}"))

    if previous and previous != key:
        try:
            await delete_image(previous)
        except StorageError:
            # The new image is already stored. A stale object is untidy, not
            # broken, and failing the request here would cost the user a photo
            # they successfully uploaded.
            pass

    row = await session.get(User, user.id)
    if row is not None:
        row.avatar_image_key = key
        session.add(row)
        await session.commit()

    return _redirect(request, "?saved=1")


@router.post(UPLOAD_PATH + "/remove")
async def avatar_remove(request: Request, session: AsyncSession = Depends(get_session)):
    user = get_request_user(request)
    if user is None:
        return RedirectResponse("/account/login?next=" + UPLOAD_PATH, status_code=303)

    form = await request.form()
    field, validate = _csrf()
    if not validate(form.get(field), getattr(request.state, "csrf_nonce", None)):
        return Response("Invalid CSRF token.", status_code=403)

    previous = getattr(user, "avatar_image_key", None)

    row = await session.get(User, user.id)
    if row is not None:
        row.avatar_image_key = None
        session.add(row)
        await session.commit()

    if previous:
        try:
            await delete_image(previous)
        except StorageError:
            pass

    return _redirect(request, "?saved=1")


@router.get("/avatar-image/{token}")
async def avatar_image(token: str):
    """Serve a stored avatar.

    The URL carries the random token, so it changes whenever the picture does
    and can be cached hard. Nothing is looked up in the database: an invalid or
    absent token is a 404, which also means this route cannot be used to probe
    for accounts.
    """
    from app.services.avatars import make_avatar_key as _key

    try:
        key = _key(token)
    except ValueError:
        return Response(status_code=404)

    try:
        data = await get_image(key)
    except StorageError:
        return Response(status_code=502)
    if not data:
        return Response(status_code=404)
    return Response(
        content=data,
        media_type="image/webp",
        headers={
            "Cache-Control": "public, max-age=31536000, immutable",
            "ETag": f'"{token}"',
        },
    )


def _quote(text: str) -> str:
    from urllib.parse import quote

    return quote(text[:MAX_FIELD], safe="")
