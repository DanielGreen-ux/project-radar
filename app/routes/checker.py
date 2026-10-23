from datetime import datetime, timezone
from collections import defaultdict
import time
import json

from fastapi import APIRouter, Request, Depends, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.models import AnalysisRun
from app.services.provenance import link_run_to_opportunity
from app.services.analyzer.orchestrator import analyze_url
from app.services.reports import client_ip  # reuse the IP helper
from app.templates_config import templates


router = APIRouter(tags=["checker"])


# Simple in-memory rate limiter (5 per minute per IP)
# - Per-process (multiple workers = higher effective limit)
# - Redis later for true distributed limiting
_rate_limit_window = 60  # seconds
_rate_limit_max = 5
_rate_log: dict[str, list[float]] = defaultdict(list)


def check_rate_limit(ip: str) -> None:
    now = time.time()
    # Prune old entries
    _rate_log[ip] = [t for t in _rate_log[ip] if now - t < _rate_limit_window]
    if len(_rate_log[ip]) >= _rate_limit_max:
        raise HTTPException(
            status_code=429,
            detail="Too many checks. Please try again in a minute.",
        )
    _rate_log[ip].append(now)


class CheckerRequest(BaseModel):
    url: str = Field(..., min_length=1, max_length=2048)


@router.get("/checker", response_class=HTMLResponse)
async def checker_page(request: Request):
    return templates.TemplateResponse(
        "checker.html",
        {"request": request},
    )


@router.post("/api/checker")
async def run_checker(
    payload: CheckerRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    # Rate limit
    ip = client_ip(request)
    check_rate_limit(ip)

    # Run the analyzer
    try:
        result = await analyze_url(payload.url)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Analysis failed: {type(e).__name__}")

    # Persist to analysis_runs (best-effort)
    try:
        run = AnalysisRun(
            target_url=result.target_url,
            https_available=result.network.https_available,
            redirect_chain=json.dumps(result.network.redirect_chain),
            domain_age_days=result.domain.age_days if result.domain else None,
            registrar=result.domain.registrar if result.domain else None,
            hosting_country=result.domain.country if result.domain else None,
            page_title=result.content.title if result.content else None,
            page_description=result.content.description if result.content else None,
            raw_signals=json.dumps([s.model_dump(mode="json") for s in result.signals]),
            risk_score=result.risk_score,
            risk_level=result.risk_level,
            indicators_count=len(result.signals),
            duration_ms=result.duration_ms,
            error=result.error,
            created_at=datetime.now(timezone.utc),
        )
        session.add(run)
        await session.commit()
        # Same best-effort block: a run for a listed opportunity refreshes its
        # "last checked" stamp and automated source date. Never blocks the response.
        await link_run_to_opportunity(session, run)
    except Exception:
        await session.rollback()

    return result.model_dump(mode="json")