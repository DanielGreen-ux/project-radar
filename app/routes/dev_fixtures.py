"""Explicitly gated development-only synthetic fixture route.

The route stages invented records through the real private intake service. It
never makes an HTTP request and is not registered unless APP_ENV is exactly
`development` and WEB3CAREER_SYNTHETIC_DEMO_ENABLED=true.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_session
from app.models import AdminUser, OpportunityIntakeSource
from app.models.types import utcnow
from app.routes.admin_intake import verify_csrf
from app.services.auth import current_admin
from app.services.discovery.web3career_adapter import (
    MAX_RECORDS_PER_PAYLOAD,
    Web3CareerAdapterError,
    normalize_payload,
)
from app.services.discovery.web3career_fixture import (
    SYNTHETIC_PERMISSION_REFERENCE,
    SYNTHETIC_SOURCE_KEY,
    SYNTHETIC_SOURCE_NAME,
    build_synthetic_payload,
)
from app.services.opportunity_intake import (
    SUPPORTED_SOURCE_FIELDS,
    IntakePolicyError,
    stage_fetched_candidate,
)

router = APIRouter(prefix=settings.admin_url_prefix, tags=["local-synthetic-fixtures"])


def _require_demo_enabled() -> None:
    if (
        settings.app_env.lower() != "development"
        or not settings.web3career_synthetic_demo_enabled
        or not settings.generic_intake_queue_enabled
    ):
        raise HTTPException(status_code=404, detail="Not found")


@router.post("/dev-fixtures/web3career")
async def stage_web3career_fixture(
    _request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    _csrf: None = Depends(verify_csrf),
):
    """Stage fake jobs into the current disposable development database."""
    _ = admin  # Authentication is required; the fixture uses a synthetic actor label.
    _require_demo_enabled()
    now = utcnow()
    source = (
        await session.execute(
            select(OpportunityIntakeSource)
            .where(OpportunityIntakeSource.source_key == SYNTHETIC_SOURCE_KEY)
            .with_for_update()
        )
    ).scalars().first()
    if source is None:
        source = OpportunityIntakeSource(
            source_key=SYNTHETIC_SOURCE_KEY,
            name=SYNTHETIC_SOURCE_NAME,
            enabled=True,
            permission_reference=SYNTHETIC_PERMISSION_REFERENCE,
            terms_reviewed_at=now,
            terms_reviewed_by="local-synthetic-fixture",
            allowed_fields=sorted(SUPPORTED_SOURCE_FIELDS),
            max_items_per_run=MAX_RECORDS_PER_PAYLOAD,
            max_runs_per_day=1,
            created_at=now,
            updated_at=now,
        )
        session.add(source)
    elif (
        source.name != SYNTHETIC_SOURCE_NAME
        or source.permission_reference != SYNTHETIC_PERMISSION_REFERENCE
    ):
        raise HTTPException(
            status_code=409,
            detail="Synthetic source key is occupied by non-fixture metadata; no data staged.",
        )
    else:
        if source.terms_reviewed_by != "local-synthetic-fixture" or source.terms_reviewed_at is None:
            raise HTTPException(
                status_code=409,
                detail="Synthetic source metadata is incomplete or altered; no data staged.",
            )
        source.enabled = True
        source.allowed_fields = sorted(SUPPORTED_SOURCE_FIELDS)
        source.max_items_per_run = MAX_RECORDS_PER_PAYLOAD
        source.max_runs_per_day = 1
        source.updated_at = now
        session.add(source)

    try:
        normalized_records = normalize_payload(
            build_synthetic_payload(),
            source_key=SYNTHETIC_SOURCE_KEY,
        )
        if len(normalized_records) > min(source.max_items_per_run, MAX_RECORDS_PER_PAYLOAD):
            raise Web3CareerAdapterError("Synthetic batch exceeds the per-run record cap.")
        staged_ids: set[int] = set()
        for record in normalized_records:
            candidate = await stage_fetched_candidate(session, record, now=now)
            if candidate.id is not None:
                staged_ids.add(candidate.id)
        await session.commit()
    except (Web3CareerAdapterError, IntakePolicyError) as exc:
        await session.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        await session.rollback()
        raise

    # Return to the actual admin review queue. The duplicate fixture record is
    # collapsed by the existing source-key/record-ID deduplication policy.
    return RedirectResponse(
        url=(
            f"{settings.admin_url_prefix}/fetch-review?demo=synthetic"
            f"&records={len(normalized_records)}&unique={len(staged_ids)}"
        ),
        status_code=303,
    )
