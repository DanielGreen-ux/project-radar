from contextlib import asynccontextmanager
from datetime import datetime, timezone
import logging

from fastapi import FastAPI, Request, Depends
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, func, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import settings
from app.database import async_session, init_db, get_session
from app.models import (
    Category,
    User,
    CommunityReport,
    Opportunity,
    OpportunityStatus,
    ReportModeration,
)
from app.services.user_auth import USER_COOKIE_NAME, read_user_session_token
from app.services.account_dependencies import ACCOUNTS_DISABLED_DETAIL
from app.services.opportunity_visibility import public_opportunity_clause
from app.services.csrf import (
    CSRF_COOKIE_NAME,
    CSRF_MAX_AGE_SECONDS,
    create_csrf_nonce,
    csrf_nonce_is_valid,
)
from app.routes import accounts as accounts_routes
from app.routes import account_avatar as account_avatar_routes
from app.routes import opportunities as opportunities_routes
from app.routes import people as people_routes
from app.routes import saved as saved_routes
from app.routes import seo as seo_routes
from app.routes import checker as checker_routes
from app.routes import reports as reports_routes
from app.routes import tools as tools_routes
from app.routes import admin as admin_routes
from app.routes import admin_discovery as admin_discovery_routes
from app.routes import admin_intake as admin_intake_routes
from app.routes import admin_fetch_schedule as admin_fetch_schedule_routes
from app.routes import admin_vote_integrity as admin_vote_integrity_routes
from app.templates_config import templates
from app.routes import community as community_routes
from app.routes import legal as legal_routes
from app.routes import feedback as feedback_routes
from app.routes import media as media_routes
from app.routes import about as about_routes
from app.routes.discussions import router as discussions_router
from app.routes import notifications as notifications_routes

logger = logging.getLogger(__name__)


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


@app.middleware("http")
async def attach_current_user(request: Request, call_next):
    """Resolve the public-user cookie for templates and account-gated endpoints.

    Anonymous requests avoid a database lookup. In public-only mode, ordinary-user
    cookies are ignored entirely while the account routes are paused; stored account
    records are untouched. Admin sessions use a different cookie and signing salt
    and are never interpreted as ordinary users.
    """
    request.state.current_user = None
    csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME)
    csrf_cookie_valid = csrf_nonce_is_valid(csrf_cookie)
    request.state.csrf_nonce = csrf_cookie if csrf_cookie_valid else create_csrf_nonce()
    request.state.set_csrf_cookie = not csrf_cookie_valid

    if settings.accounts_enabled and not request.url.path.startswith("/static/"):
        payload = read_user_session_token(request.cookies.get(USER_COOKIE_NAME))
        if payload:
            try:
                async with async_session() as session:
                    user = await session.get(User, payload["uid"])
                    if (
                        user
                        and user.is_active
                        and user.session_version == payload["sv"]
                    ):
                        request.state.current_user = user
            except Exception:
                # A bad/stale account cookie must not break public browsing.
                logger.exception("Could not resolve ordinary-user session")
    request.state.unread_notifications = 0
    if request.state.current_user is not None and not request.url.path.startswith("/static/"):
        try:
            from app.services.notification_inbox import unread_count
            async with async_session() as _nsession:
                request.state.unread_notifications = await unread_count(
                    _nsession, request.state.current_user.id
                )
        except Exception:
            # A badge that fails to load must not take the page down.
            logger.exception("Could not count notifications for the header badge")
    response = await call_next(request)
    if request.url.path in {"/account/reset-password", "/account/email-action"}:
        # These query strings contain bearer tokens. Routes and templates have
        # finished using them; scrub them before any outer access logger runs.
        request.scope["query_string"] = b""
    if (
        request.state.set_csrf_cookie
        and request.url.path != "/health"
        and not request.url.path.startswith("/static/")
    ):
        response.set_cookie(
            key=CSRF_COOKIE_NAME,
            value=request.state.csrf_nonce,
            max_age=CSRF_MAX_AGE_SECONDS,
            httponly=True,
            samesite="lax",
            secure=settings.is_production,
            path="/",
        )
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    if response.headers.get("content-type", "").lower().startswith("text/html"):
        # HTML carries a request-specific CSRF token; do not let a cache reuse it.
        response.headers["Cache-Control"] = "private, no-store"
    elif request.url.path == "/account" or request.url.path.startswith("/account/"):
        response.headers["Cache-Control"] = "no-store"
    if request.url.path == "/tools" or request.url.path.startswith("/tools/"):
        # Toolbox interactions are local-only. Allow same-origin connections for
        # the explicit suggestion form, keep workers same-origin, and prevent a
        # tool from opening an off-site form endpoint.
        response.headers["Content-Security-Policy"] = (
            "connect-src 'self'; form-action 'self'; worker-src 'self'"
        )
    return response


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
from fastapi.responses import JSONResponse, RedirectResponse


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    # Preserve intentional auth redirects (for example the admin session guard).
    location = next(
        (value for key, value in (exc.headers or {}).items() if key.lower() == "location"),
        None,
    )
    if 300 <= exc.status_code < 400 and location:
        return RedirectResponse(url=location, status_code=exc.status_code)

    # Only HTML routes get the HTML page; API clients keep JSON responses.
    accepts_html = "text/html" in request.headers.get("accept", "")
    if (
        exc.status_code == 503
        and exc.detail == ACCOUNTS_DISABLED_DETAIL
        and accepts_html
    ):
        return templates.TemplateResponse(
            "account/disabled.html", {"request": request}, status_code=503
        )
    if exc.status_code == 404 and accepts_html:
        return templates.TemplateResponse(
            "404.html", {"request": request}, status_code=404
        )
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)

# Routers
# seo first: /robots.txt and /sitemap.xml must be declared before the
# listing router, which serves GET /{slug} at the app root.
app.include_router(seo_routes.router)
app.include_router(people_routes.router)
app.include_router(opportunities_routes.router)
app.include_router(saved_routes.router)
app.include_router(checker_routes.router)
app.include_router(reports_routes.router)
app.include_router(tools_routes.router)
app.include_router(admin_routes.router)
app.include_router(admin_discovery_routes.router)
app.include_router(admin_intake_routes.router)
app.include_router(admin_fetch_schedule_routes.router)
# The synthetic Web3.Career-shaped fixture route is absent unless both the
# explicit demo flag and development environment are set. It is never mounted
# in production, even if an operator accidentally sets the flag there.
if settings.app_env.lower() == "development" and settings.web3career_synthetic_demo_enabled:
    from app.routes import dev_fixtures as dev_fixture_routes

    app.include_router(dev_fixture_routes.router)
app.include_router(media_routes.router)
app.include_router(about_routes.router)
app.include_router(admin_vote_integrity_routes.router)
app.include_router(accounts_routes.router)
app.include_router(account_avatar_routes.router)
app.include_router(community_routes.router)
app.include_router(legal_routes.router)
app.include_router(feedback_routes.router)
app.include_router(discussions_router)
app.include_router(notifications_routes.router)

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
        .where(public_opportunity_clause(Opportunity.id))
        .order_by(Opportunity.created_at.desc())
        .limit(4)
    )
    featured = featured_result.scalars().all()

    # Stats counts
    opp_count = (await session.execute(
        select(func.count(Opportunity.id)).where(public_opportunity_clause(Opportunity.id))
    )).scalar_one()

    report_count = (await session.execute(
        select(func.count(CommunityReport.id))
        .where(CommunityReport.moderation_state == ReportModeration.APPROVED)
        .where(
            or_(
                CommunityReport.opportunity_id.is_(None),
                public_opportunity_clause(CommunityReport.opportunity_id),
            )
        )
    )).scalar_one()

    analysis_count = (await session.execute(
        select(func.count(AnalysisRun.id))
    )).scalar_one()

    tool_count = len(tools_routes.TOOLS)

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
            "tool_count": tool_count,
            "stats": {
                "opportunities": opp_count,
                "reports": report_count,
                "analyses": analysis_count,
                "tools": tool_count,
            },
            "status_meta": STATUS_META,
        },
    )
