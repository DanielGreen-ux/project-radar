"""robots.txt and sitemap.xml.

Kept here rather than in the listing router because app/routes/opportunities.py
serves GET /{slug} at the app root; a file route declared after that catch-all
would be shadowed. This router is included before it in app/main.py.

Only listings that are ACTIVE and pass public_opportunity_clause() appear in
the sitemap. That is the same visibility gate the public listing routes use, so
the sitemap cannot advertise a page that would 404.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from sqlalchemy import select

from app.config import settings
from app.database import async_session
from app.models.enums import OpportunityStatus
from app.models.opportunity import Opportunity
from app.services.opportunity_visibility import public_opportunity_clause

router = APIRouter()

_INDEXABLE_PAGES = (
    ("/", "1.0", "weekly"),
    ("/opportunities", "0.9", "daily"),
    ("/tools", "0.7", "weekly"),
    ("/checker", "0.7", "monthly"),
    ("/terms", "0.3", "yearly"),
    ("/privacy", "0.3", "yearly"),
    ("/dispute", "0.3", "yearly"),
)

_DISALLOW = (
    "/account",
    "/login",
    "/register",
    "/forgot-password",
    "/reset-password",
    "/email-action",
    "/submissions",
    "/admin",
    "/reports",
    "/fetch-review",
    "/tool-suggestions",
    "/report-vote-integrity",
    "/users",
    "/api/",
)


def _base_url(request: Request) -> str:
    """Absolute public base, with no trailing slash.

    settings.public_base_url wins: behind a proxy, request.base_url reports the
    internal host and the http scheme, which would put the wrong domain in the
    sitemap and point crawlers at an insecure origin. The same setting already
    builds the verification-email link, so both agree.
    """
    configured = str(getattr(settings, "public_base_url", "") or "").rstrip("/")
    if configured:
        return configured
    base = str(request.base_url).rstrip("/")
    if base.startswith("http://"):
        base = "https://" + base[len("http://"):]
    return base


@router.get("/robots.txt", response_class=PlainTextResponse, include_in_schema=False)
async def robots(request: Request) -> str:
    lines = ["User-agent: *", "Allow: /", ""]
    lines.append("# Account and review surfaces")
    for path in _DISALLOW[:7]:
        lines.append(f"Disallow: {path}")
    lines.append("")
    lines.append("# Admin and moderation queues")
    for path in _DISALLOW[7:]:
        lines.append(f"Disallow: {path}")
    lines.append("")
    lines.append(f"Sitemap: {_base_url(request)}/sitemap.xml")
    lines.append("")
    return "\n".join(lines)


@router.get("/sitemap.xml", include_in_schema=False)
async def sitemap(request: Request) -> Response:
    base = _base_url(request)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for path, priority, freq in _INDEXABLE_PAGES:
        parts.append(
            f"  <url><loc>{base}{path}</loc><lastmod>{today}</lastmod>"
            f"<changefreq>{freq}</changefreq><priority>{priority}</priority></url>"
        )

    async with async_session() as session:
        result = await session.execute(
            select(Opportunity)
            .where(
                Opportunity.status == OpportunityStatus.ACTIVE,
                public_opportunity_clause(Opportunity.id),
            )
            .order_by(Opportunity.updated_at.desc())
        )
        rows = result.scalars().all()

    for row in rows:
        stamp = row.updated_at or row.created_at or None
        lastmod = stamp.strftime("%Y-%m-%d") if stamp else today
        parts.append(
            f"  <url><loc>{base}/opportunities/{row.slug}</loc>"
            f"<lastmod>{lastmod}</lastmod><changefreq>weekly</changefreq>"
            f"<priority>0.8</priority></url>"
        )

    parts.append("</urlset>")
    return Response("\n".join(parts), media_type="application/xml")
