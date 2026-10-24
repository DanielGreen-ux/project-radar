from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, Request, Depends
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import settings
from app.database import init_db, get_session
from app.models import (
    Category,
    CommunityReport,
    Opportunity,
    OpportunityStatus,
    ReportModeration,
)
from app.routes import opportunities as opportunities_routes
from app.routes import checker as checker_routes
from app.routes import reports as reports_routes
from app.routes import tools as tools_routes
from app.routes import admin as admin_routes
from app.templates_config import templates
from app.routes import community as community_routes
from app.routes import legal as legal_routes
from app.routes import feedback as feedback_routes

@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.validate_for_runtime()
    await init_db()
    yield


# Interactive API docs are disabled in production: they publish the full schema.
_docs_enabled = not settings.is_production
app = FastAPI(
    title=settings.app_name,
    lifespan=lifespan,
    docs_url="/docs" if _docs_enabled else None,
    redoc_url="/redoc" if _docs_enabled else None,
    openapi_url="/openapi.json" if _docs_enabled else None,
)


@app.get("/health", include_in_schema=False)
async def healthcheck():
    """Lightweight deployment health probe; startup already validates DB/migrations."""
    return {"status": "ok"}


app.mount("/static", StaticFiles(directory="app/static"), name="static")

# ---------------------------------------------------------------------------
# Error pages
#
# 404.html existed but nothing rendered it: unknown routes and HTTPException(404)
# both returned raw JSON ({"detail":"Not Found"}), which looks like a malfunction
# to anyone who mistypes a URL or follows a stale link.
# ---------------------------------------------------------------------------
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.responses import JSONResponse


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    # Only HTML routes get the HTML page; API clients keep JSON responses.
    accepts_html = "text/html" in request.headers.get("accept", "")
    if exc.status_code == 404 and accepts_html:
        return templates.TemplateResponse(
            "404.html", {"request": request}, status_code=404
        )
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)

# Routers
app.include_router(opportunities_routes.router)
app.include_router(checker_routes.router)
app.include_router(reports_routes.router)
app.include_router(tools_routes.router)
app.include_router(admin_routes.router)
app.include_router(community_routes.router)
app.include_router(legal_routes.router)
app.include_router(feedback_routes.router)

# Reuse status meta from opportunities route
STATUS_META = opportunities_routes.STATUS_META


@app.get("/")
async def homepage(
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    from app.models import AnalysisRun

    # Featured: 4 newest active opportunities
    featured_result = await session.execute(
        select(Opportunity)
        .options(selectinload(Opportunity.category))
        .where(Opportunity.status == OpportunityStatus.ACTIVE)
        .order_by(Opportunity.created_at.desc())
        .limit(4)
    )
    featured = featured_result.scalars().all()

    # Stats counts
    opp_count = (await session.execute(
        select(func.count(Opportunity.id))
    )).scalar_one()

    report_count = (await session.execute(
        select(func.count(CommunityReport.id))
        .where(CommunityReport.moderation_state == ReportModeration.APPROVED)
    )).scalar_one()

    analysis_count = (await session.execute(
        select(func.count(AnalysisRun.id))
    )).scalar_one()

    tool_count = 7

    # Relative time helper
    def _rel_time(dt):
        if dt is None:
            return ""
        now = datetime.now(timezone.utc)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = now - dt
        secs = int(delta.total_seconds())
        if secs < 60:
            return "just now"
        mins = secs // 60
        if mins < 60:
            return f"{mins}m ago"
        hours = mins // 60
        if hours < 24:
            return f"{hours}h ago"
        days = hours // 24
        if days < 30:
            return f"{days}d ago"
        months = days // 30
        if months < 12:
            return f"{months}mo ago"
        return f"{days // 365}y ago"

    featured_times = {
        opp.id: _rel_time(opp.updated_at or opp.created_at)
        for opp in featured
    }

    return templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "featured": featured,
            "featured_times": featured_times,
            "stats": {
                "opportunities": opp_count,
                "reports": report_count,
                "analyses": analysis_count,
                "tools": tool_count,
            },
            "status_meta": STATUS_META,
        },
    )