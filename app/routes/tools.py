from datetime import datetime, timezone
from collections import defaultdict
import time

from fastapi import APIRouter, Request, HTTPException, Depends
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.config import settings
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


async def _tool_suggestion_user(request: Request) -> User | None:
    """Require login when accounts are enabled; otherwise keep suggestions unlinked."""
    if not settings.accounts_enabled:
        return None
    return await require_user(request)


# ---------- Tool metadata ----------

TOOLS = {
    "password": {
        "name": "Password Generator",
        "icon": "🔐",
        "category": "security",
        "description": "Generate strong, cryptographically random passwords.",
        "keywords": ["random", "secure", "credential", "passphrase"],
    },
    "link-inspector": {
        "name": "Link Inspector",
        "icon": "🔗",
        "category": "security",
        "description": (
            "Check the parts of a web link without opening it. It can point out "
            "shortened links, tracking tags, and unusual characters—but it cannot "
            "tell whether a site is safe."
        ),
        "keywords": [
            "url", "link", "domain", "shortener", "short link", "tracking",
            "utm", "punycode", "lookalike", "redirect", "web address",
            "phishing", "scam", "suspicious", "check a link",
        ],
    },
    "sensitive-info-scanner": {
        "name": "Sensitive Info Scanner",
        "icon": "🛡️",
        "category": "security",
        "description": (
            "Check text for common personal details and secret-like values before "
            "sharing. Results show types and line numbers, never the matched text."
        ),
        "keywords": [
            "privacy", "personal information", "personal data", "email", "phone",
            "credit card", "payment card", "password", "API key", "token",
            "private key", "secret", "NIN", "BVN", "SSN", "redact",
            "before sharing", "scan text", "data leak",
        ],
    },
    "message-offer-analyzer": {
        "name": "Suspicious Message & Offer Analyzer",
        "icon": "⚠️",
        "category": "security",
        "description": (
            "Review a message for common pressure, payment, and secret-request warning signs. "
            "It reports indicators only—not a scam verdict or source verification."
        ),
        "keywords": [
            "suspicious message", "offer", "job offer", "grant", "scam message",
            "phishing", "upfront fee", "registration fee", "guaranteed returns",
            "OTP", "PIN", "gift card", "crypto", "WhatsApp", "Telegram",
            "check an offer", "verify a message",
        ],
    },
    "screenshot-redactor": {
        "name": "Screenshot Redactor",
        "icon": "🛡️",
        "category": "security",
        "description": (
            "Cover sensitive areas in a screenshot with solid masks and export a new PNG. "
            "Image processing stays in this browser; the exported image is re-encoded without source metadata."
        ),
        "keywords": [
            "screenshot", "redact image", "image redaction", "cover details", "hide personal information",
            "remove image metadata", "remove exif", "black out phone number", "hide account details",
            "mask screenshot", "redact a photo",
        ],
    },
    "earnings-net-return-calculator": {
        "name": "Earnings & Net Return Calculator",
        "icon": "💰",
        "category": "opportunity_research",
        "description": (
            "Estimate net payout after fees, effective hourly rate, and break-even amounts from your own inputs. "
            "No live exchange rates or earnings predictions."
        ),
        "keywords": [
            "earnings", "net return", "payout calculator", "take-home pay", "after fees",
            "task pay", "hourly rate", "effective hourly", "break-even", "job costs",
            "reward costs", "commission", "application fee", "withdrawal fee",
        ],
    },
    "naira-reward-converter": {
        "name": "Naira Reward Converter",
        "icon": "💱",
        "category": "opportunity_research",
        "description": (
            "Estimate a reward's Naira value using a rate you enter. No live exchange rates are fetched; "
            "results are estimates, not promised payouts."
        ),
        "keywords": [
            "naira", "NGN", "USD to NGN", "USDT to naira", "reward conversion", "crypto payout",
            "manual exchange rate", "dollar reward", "convert reward to naira", "Nigerian currency",
        ],
    },
    "base64": {
        "name": "Base64 Encoder / Decoder",
        "icon": "📄",
        "category": "conversions",
        "description": "Encode text to Base64, or decode Base64 back to plain text.",
        "keywords": ["encode", "decode", "text", "string", "binary"],
    },
    "deadline-time-zone": {
        "name": "Deadline & Time Zone Converter",
        "icon": "🗓️",
        "category": "conversions",
        "description": (
            "Convert a deadline between time zones, see how much time remains, and "
            "download a calendar event. Defaults to Lagos time; no live service is used."
        ),
        "keywords": [
            "deadline", "time zone", "timezone", "time converter", "local time",
            "UTC", "calendar", "ICS", "time remaining", "meeting time",
            "Africa/Lagos", "Lagos", "due date", "application deadline",
        ],
    },
    "url": {
        "name": "URL Encoder / Decoder",
        "icon": "🔗",
        "category": "conversions",
        "description": "Percent-encode or decode URL components.",
        "keywords": ["percent encoding", "query string", "link", "encode", "decode"],
    },
    "timestamp": {
        "name": "Timestamp Converter",
        "icon": "🕐",
        "category": "conversions",
        "description": "Convert between Unix timestamps and human-readable dates.",
        "keywords": ["unix", "epoch", "date", "time", "seconds", "milliseconds"],
    },
    "hash": {
        "name": "Hash Generator",
        "icon": "🔒",
        "category": "developer",
        "description": "Generate SHA-1, SHA-256, or SHA-512 hashes.",
        "keywords": ["digest", "checksum", "sha-1", "sha-256", "sha-512"],
    },
    "uuid": {
        "name": "UUID Generator",
        "icon": "🆔",
        "category": "developer",
        "description": "Generate RFC 4122 version 4 UUIDs in bulk.",
        "keywords": ["guid", "identifier", "random", "unique id"],
    },
    "regex": {
        "name": "Regex Tester",
        "icon": "🔍",
        "category": "developer",
        "description": "Test JavaScript regular expressions with match highlighting.",
        "keywords": ["regular expression", "pattern", "match", "developer"],
    },
}


CATEGORIES = [
    ("all", "All Tools"),
    ("security", "Security & Safety"),
    ("conversions", "Converters"),
    ("opportunity_research", "Opportunity Research"),
    ("developer", "Developer Utilities"),
]
CATEGORY_LABELS = {slug: label for slug, label in CATEGORIES}


@router.get("/tools", response_class=HTMLResponse)
async def tools_page(request: Request):
    # Search and category filtering are deliberately performed in the browser.
    # User-entered search terms therefore do not become URL/query parameters.
    tools = []
    for slug, meta in TOOLS.items():
        search_text = " ".join(
            [slug, meta["name"], meta["description"], CATEGORY_LABELS[meta["category"]]]
            + meta["keywords"]
        )
        tools.append({"slug": slug, **meta, "search_text": search_text})

    return templates.TemplateResponse(
        "tools.html",
        {
            "request": request,
            "tools": tools,
            "categories": CATEGORIES,
            "total": len(tools),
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
    user: User | None = Depends(_tool_suggestion_user),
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
        await check_rate_limit(session, ip_hash, user.id if user else None)
    except RateLimitError as e:
        raise HTTPException(status_code=429, detail=str(e))

    suggestion = ToolSuggestion(
        user_id=user.id if user else None,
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