from datetime import datetime, timezone
from collections import defaultdict
import time

from fastapi import APIRouter, Request, HTTPException, Query, Depends
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.models import ToolSuggestion, User
from app.services.account_dependencies import require_api_csrf, require_user
from app.services.suggestions import (
    validate_payload,
    check_rate_limit,
    hash_ip,
    ValidationError,
    RateLimitError,
)
from app.services.reports import client_ip
from app.templates_config import templates


router = APIRouter(tags=["tools"])


# ---------- Tool metadata ----------

TOOLS = {
    "password": {
        "name": "Password Generator",
        "icon": "🔐",
        "category": "security",
        "description": "Generate strong, cryptographically random passwords.",
    },
    "base64": {
        "name": "Base64 Encoder / Decoder",
        "icon": "📄",
        "category": "conversions",
        "description": "Encode text to Base64, or decode Base64 back to plain text.",
    },
    "url": {
        "name": "URL Encoder / Decoder",
        "icon": "🔗",
        "category": "conversions",
        "description": "Percent-encode or decode URL components.",
    },
    "timestamp": {
        "name": "Timestamp Converter",
        "icon": "🕐",
        "category": "conversions",
        "description": "Convert between Unix timestamps and human-readable dates.",
    },
    "hash": {
        "name": "Hash Generator",
        "icon": "🔒",
        "category": "developer",
        "description": "Generate SHA-1, SHA-256, or SHA-512 hashes.",
    },
    "uuid": {
        "name": "UUID Generator",
        "icon": "🆔",
        "category": "developer",
        "description": "Generate RFC 4122 version 4 UUIDs in bulk.",
    },
    "regex": {
        "name": "Regex Tester",
        "icon": "🔍",
        "category": "developer",
        "description": "Test JavaScript regular expressions with match highlighting.",
    },
}


CATEGORIES = [
    ("all", "All Tools"),
    ("security", "Security"),
    ("conversions", "Conversions"),
    ("developer", "Developer"),
]


@router.get("/tools", response_class=HTMLResponse)
async def tools_page(
    request: Request,
    q: str | None = Query(None),
    category: str | None = Query(None),
):
    # Filter by category
    current_category = category if category in {c[0] for c in CATEGORIES} else "all"

    filtered = []
    search = (q or "").strip().lower()

    for slug, meta in TOOLS.items():
        if current_category != "all" and meta["category"] != current_category:
            continue
        if search and search not in meta["name"].lower() and search not in meta["description"].lower():
            continue
        filtered.append({"slug": slug, **meta})

    return templates.TemplateResponse(
        "tools.html",
        {
            "request": request,
            "tools": filtered,
            "categories": CATEGORIES,
            "current_category": current_category,
            "search_query": q or "",
            "total": len(filtered),
        },
    )


@router.get("/tools/{slug}", response_class=HTMLResponse)
async def tool_detail(slug: str, request: Request):
    tool = TOOLS.get(slug)
    if not tool:
        raise HTTPException(status_code=404, detail="Tool not found")

    return templates.TemplateResponse(
        "tool_detail.html",
        {"request": request, "tool": tool, "slug": slug},
    )


# ---------- Tool suggestion endpoint ----------

class SuggestionRequest(BaseModel):
    tool_name: str | None = Field(None, max_length=100)
    category: str = Field(default="other")
    description: str = Field(..., min_length=10, max_length=2000)
    reason: str | None = Field(None, max_length=1000)
    reference_url: str | None = Field(None, max_length=500)
    email: str | None = Field(None, max_length=200)
    # Honeypot
    website: str | None = Field(None, max_length=100)


@router.post("/api/tool-suggestions")
async def submit_suggestion(
    payload: SuggestionRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_user),
    _csrf: None = Depends(require_api_csrf),
):
    # Honeypot
    if payload.website:
        return {"status": "ok", "message": "Suggestion received."}

    try:
        clean = validate_payload(payload.model_dump())
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    ip = client_ip(request)
    ip_hash = hash_ip(ip)

    try:
        await check_rate_limit(session, ip_hash, user.id)
    except RateLimitError as e:
        raise HTTPException(status_code=429, detail=str(e))

    suggestion = ToolSuggestion(
        user_id=user.id,
        tool_name=clean["tool_name"],
        category=clean["category"],
        description=clean["description"],
        reason=clean["reason"],
        reference_url=clean["reference_url"],
        email=clean["email"],
        status="pending",
        ip_hash=ip_hash,
        user_agent=(request.headers.get("user-agent") or "")[:500],
    )

    session.add(suggestion)
    await session.commit()
    await session.refresh(suggestion)

    return {
        "status": "ok",
        "suggestion_id": suggestion.id,
        "message": "Suggestion received. Thank you for helping shape the Radar Toolbox.",
    }