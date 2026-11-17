"""Private admin UI for queue-only, manually operated Grants.gov requests."""
from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_session
from app.models import (
    AdminUser,
    Category,
    ModerationAuditEvent,
    ModerationSubjectType,
    Opportunity,
    OpportunityStatus,
    Source,
    SourceType,
    VerificationStatus,
)
from app.models.opportunity_discovery import (
    OpportunityDiscoveryCandidate,
    OpportunityDiscoveryCandidateEvent,
    OpportunityDiscoveryControl,
    OpportunityDiscoveryRun,
    OpportunityDiscoverySeenKey,
    OpportunityDiscoverySource,
)
from app.models.types import utcnow
from app.services.auth import current_admin
from app.services.csrf import CSRF_FORM_FIELD, validate_csrf_token
from app.services.discovery.review import append_candidate_review_event
from app.services.discovery.retention import (
    archived_candidate_12m_filters,
    candidate_12m_purge_preview_filters,
    machine_event_12m_filters,
    pending_candidate_30d_filters,
    seen_key_12m_filters,
    terminal_run_60d_filters,
    terminal_run_missing_finish_filters,
)
from app.services.discovery.worker import (
    ACTIVE_REVIEW_STATUSES,
    MAX_PENDING,
    MAX_PER_RUN,
)
from app.services.moderation_audit import append_moderation_audit_event
from app.services.slugs import slugify
from app.templates_config import templates


router = APIRouter(
    prefix=f"{settings.admin_url_prefix}/opportunity-discovery",
    tags=["admin-opportunity-discovery"],
)
SOURCE_KEY = "grants-gov"
REJECTION_REASONS = {
    "not_relevant": "Not relevant to Radar users",
    "eligibility_unclear": "Eligibility unclear or not in scope",
    "outdated": "Outdated or no longer available",
    "duplicate": "Duplicate listing",
    "other": "Other editorial reason",
}


async def _verify_csrf(request: Request) -> None:
    form = await request.form()
    if not validate_csrf_token(
        form.get(CSRF_FORM_FIELD), request.state.csrf_nonce
    ):
        raise HTTPException(
            status_code=403,
            detail="Your session expired or the form was not submitted from Radar. Reload the page and try again.",
        )


def _audit_snapshot(kind: str, record_id: int, extra: str = "") -> str:
    return f"Discovery {kind} ID: {record_id}\n{extra}".strip()


def _record_run_event(
    session: AsyncSession,
    run: OpportunityDiscoveryRun,
    *,
    event_type: str,
    previous_status: str | None,
    new_status: str,
) -> None:
    session.add(
        OpportunityDiscoveryCandidateEvent(
            candidate_id=None,
            run_id=run.id,
            event_type=event_type,
            previous_status=previous_status,
            new_status=new_status,
            created_at=utcnow(),
        )
    )


def _append_system_run_audit(
    session: AsyncSession,
    run: OpportunityDiscoveryRun,
    *,
    previous_status: str | None,
    new_status: str,
    actor: str,
    reason_code: str,
    detail: str,
) -> None:
    append_moderation_audit_event(
        session,
        subject_type=ModerationSubjectType.OPPORTUNITY_DISCOVERY_RUN,
        subject_id=run.id,
        previous_status=previous_status,
        new_status=new_status,
        actor=actor,
        reason=reason_code,
        subject_text_snapshot=_audit_snapshot("run", run.id, detail),
        require_reason=False,
    )


async def _expire_stale_queued_requests(
    session: AsyncSession,
    source_id: int,
) -> int:
    now = utcnow()
    expired = (
        await session.execute(
            select(OpportunityDiscoveryRun)
            .where(
                OpportunityDiscoveryRun.source_id == source_id,
                OpportunityDiscoveryRun.status == "queued",
                OpportunityDiscoveryRun.expires_at <= now,
            )
            .with_for_update()
        )
    ).scalars().all()
    for run in expired:
        previous_status = run.status
        run.status = "expired"
        run.error_code = "request_expired_admin"
        run.finished_at = now
        session.add(run)
        _record_run_event(
            session,
            run,
            event_type="run_expired",
            previous_status=previous_status,
            new_status="expired",
        )
        _append_system_run_audit(
            session,
            run,
            previous_status=previous_status,
            new_status="expired",
            actor="system:discovery-expiry",
            reason_code="request_expired",
            detail="Queued request expired before an operator claimed it.",
        )
    return len(expired)


def _append_control_audit(
    session: AsyncSession,
    *,
    subject_type: ModerationSubjectType,
    subject_id: int,
    previous_status: str | None,
    new_status: str,
    admin: AdminUser,
    reason_code: str,
    snapshot: str,
) -> None:
    append_moderation_audit_event(
        session,
        subject_type=subject_type,
        subject_id=subject_id,
        previous_status=previous_status,
        new_status=new_status,
        actor=f"admin:{admin.username}",
        reason=reason_code,
        subject_text_snapshot=snapshot,
        require_reason=False,
    )


def _as_utc(value: datetime) -> datetime:
    """Normalize SQLite's naive timestamps and PostgreSQL's aware timestamps."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _contact_url_is_configured() -> bool:
    value = (settings.discovery_contact_url or "").strip()
    if not value:
        return False
    parsed = urlsplit(value)
    return bool(
        parsed.scheme.lower() == "https"
        and parsed.hostname
        and not parsed.username
        and not parsed.password
        and not parsed.query
        and not parsed.fragment
        and parsed.hostname.lower() not in {"localhost", "127.0.0.1", "::1"}
    )


async def _ensure_seed_rows(session: AsyncSession) -> tuple[OpportunityDiscoveryControl, OpportunityDiscoverySource]:
    control = await session.get(OpportunityDiscoveryControl, 1)
    if control is None:
        control = OpportunityDiscoveryControl(id=1)
        session.add(control)
        await session.flush()
    source = (
        await session.execute(
            select(OpportunityDiscoverySource).where(
                OpportunityDiscoverySource.source_key == SOURCE_KEY
            )
        )
    ).scalars().first()
    if source is None:
        source = OpportunityDiscoverySource(
            source_key=SOURCE_KEY,
            name="Grants.gov",
            api_base_url="https://api.grants.gov",
            terms_url="https://grants.gov/api/terms-conditions",
            docs_url="https://grants.gov/api/api-guide",
            enabled=False,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        session.add(source)
        await session.flush()
    return control, source


async def _count(session: AsyncSession, statement) -> int:
    return int((await session.execute(statement)).scalar_one())


async def _latest_runs(session: AsyncSession, source_id: int, limit: int = 10):
    return (
        await session.execute(
            select(OpportunityDiscoveryRun)
            .where(OpportunityDiscoveryRun.source_id == source_id)
            .order_by(OpportunityDiscoveryRun.requested_at.desc())
            .limit(limit)
        )
    ).scalars().all()


async def _source_circuit_open(
    session: AsyncSession,
    source: OpportunityDiscoverySource,
) -> tuple[bool, int]:
    query = (
        select(OpportunityDiscoveryRun)
        .where(OpportunityDiscoveryRun.source_id == source.id)
        .order_by(OpportunityDiscoveryRun.requested_at.desc())
        .limit(3)
    )
    if source.circuit_reset_at is not None:
        query = query.where(OpportunityDiscoveryRun.requested_at > source.circuit_reset_at)
    runs = (await session.execute(query)).scalars().all()
    if runs and runs[0].status == "failed" and runs[0].failure_streak >= 3:
        return True, 3
    streak = 0
    for run in runs:
        if run.status != "failed":
            break
        streak = max(streak + 1, int(run.failure_streak))
    return streak >= 3, min(streak, 3)


async def _audience_metrics(session: AsyncSession, source_id: int) -> dict[str, Any]:
    total = await _count(
        session,
        select(func.count(OpportunityDiscoverySeenKey.id)).where(
            OpportunityDiscoverySeenKey.source_id == source_id
        ),
    )
    explicit = await _count(
        session,
        select(func.count(OpportunityDiscoverySeenKey.id)).where(
            OpportunityDiscoverySeenKey.source_id == source_id,
            OpportunityDiscoverySeenKey.is_explicit_non_us.is_(True),
        ),
    )
    individuals = await _count(
        session,
        select(func.count(OpportunityDiscoverySeenKey.id)).where(
            OpportunityDiscoverySeenKey.source_id == source_id,
            OpportunityDiscoverySeenKey.is_individual_eligible.is_(True),
        ),
    )
    ambiguous = await _count(
        session,
        select(func.count(OpportunityDiscoverySeenKey.id)).where(
            OpportunityDiscoverySeenKey.source_id == source_id,
            OpportunityDiscoverySeenKey.is_ambiguous.is_(True),
        ),
    )
    return {
        "unique_parseable": total,
        "explicit_non_us": explicit,
        "individual_eligible": individuals,
        "ambiguous": ambiguous,
        "explicit_non_us_share_pct": round((explicit / total * 100) if total else 0.0, 2),
    }


async def _first_low_sample_run(
    session: AsyncSession,
    source_id: int,
    minimum_share: float,
) -> OpportunityDiscoveryRun | None:
    """Find the first completed 20-record sample that fell below policy."""
    runs = (
        await session.execute(
            select(OpportunityDiscoveryRun)
            .where(
                OpportunityDiscoveryRun.source_id == source_id,
                OpportunityDiscoveryRun.status == "completed",
            )
            .order_by(OpportunityDiscoveryRun.requested_at.asc())
        )
    ).scalars().all()
    for run in runs:
        counters = run.counters or {}
        total = int(counters.get("cumulative_unique_parseable", 0) or 0)
        explicit = int(counters.get("cumulative_explicit_non_us", 0) or 0)
        if total >= MAX_PER_RUN and total > 0 and explicit / total < minimum_share:
            return run
    return None


async def _run_readiness(
    session: AsyncSession,
    control: OpportunityDiscoveryControl,
    source: OpportunityDiscoverySource,
) -> tuple[bool, list[str], int, dict[str, Any], bool, int]:
    blockers: list[str] = []
    queue_count = await _count(
        session,
        select(func.count(OpportunityDiscoveryCandidate.id)).where(
            OpportunityDiscoveryCandidate.source_id == source.id,
            OpportunityDiscoveryCandidate.status.in_(ACTIVE_REVIEW_STATUSES),
        ),
    )
    metrics = await _audience_metrics(session, source.id)
    circuit_open, failure_streak = await _source_circuit_open(session, source)
    active_run = await _count(
        session,
        select(func.count(OpportunityDiscoveryRun.id)).where(
            OpportunityDiscoveryRun.status.in_(("queued", "running")),
        ),
    )

    if not settings.opportunity_discovery_enabled:
        blockers.append("Environment kill switch OPPORTUNITY_DISCOVERY_ENABLED is off.")
    if not settings.discovery_database_url.strip():
        blockers.append("Isolated DISCOVERY_DATABASE_URL is not configured.")
    if len(settings.discovery_fingerprint_key.strip()) < 32:
        blockers.append("Persistent DISCOVERY_FINGERPRINT_KEY (32+ characters) is not configured.")
    if not _contact_url_is_configured():
        blockers.append("Stable public HTTPS DISCOVERY_CONTACT_URL is not configured.")
    if not control.global_enabled:
        blockers.append("Database global hard kill switch is off.")
    if not control.privacy_notice_confirmed:
        blockers.append("The existing Privacy page has not been confirmed for this processing.")
    if not control.retention_policy_confirmed:
        blockers.append("The proposed retention policy has not been confirmed.")
    if not control.audience_gate_confirmed:
        blockers.append("The explicit non-U.S. eligibility gate has not been confirmed.")
    if not source.enabled:
        blockers.append("Grants.gov source switch is off.")
    if not source.terms_reviewed_at:
        blockers.append("Current Grants.gov API terms have not been reviewed and recorded.")
    if queue_count >= MAX_PENDING:
        blockers.append("The active review queue is at its 20-item cap.")
    if circuit_open:
        blockers.append("Source circuit is open; an admin must review and reset it.")
    if active_run:
        blockers.append("A queued or running source run already exists.")
    metrics["audience_threshold_pct"] = round(control.min_explicit_non_us_share * 100, 2)
    metrics["audience_below_threshold"] = False
    metrics["audience_extra_run_available"] = False
    metrics["audience_extra_run_used"] = False
    low_sample = (
        int(metrics["unique_parseable"]) >= MAX_PER_RUN
        and float(metrics["explicit_non_us_share_pct"])
        < control.min_explicit_non_us_share * 100
    )
    if low_sample:
        metrics["audience_below_threshold"] = True
        first_low_run = await _first_low_sample_run(
            session, source.id, control.min_explicit_non_us_share
        )
        override_started = await _count(
            session,
            select(func.count(OpportunityDiscoveryRun.id)).where(
                OpportunityDiscoveryRun.source_id == source.id,
                OpportunityDiscoveryRun.audience_review_override.is_(True),
                OpportunityDiscoveryRun.started_at.is_not(None),
            ),
        )
        metrics["audience_extra_run_used"] = override_started > 0
        if first_low_run is not None:
            sample_time = _as_utc(first_low_run.finished_at or first_low_run.requested_at)
            metrics["audience_low_sample_date"] = sample_time.date().isoformat()
        else:
            sample_time = None
        if override_started:
            blockers.append(
                f"The one additional capped audience-review run has already started; if the rate remains below {metrics['audience_threshold_pct']:g}%, record final no-go."
            )
        elif sample_time is None:
            blockers.append(
                f"Audience rate is below {metrics['audience_threshold_pct']:g}%; pause and review the completed sample before any further request."
            )
        elif _as_utc(utcnow()).date() <= sample_time.date():
            blockers.append(
                f"Audience rate is below {metrics['audience_threshold_pct']:g}%; the one additional capped run cannot be requested until a different UTC day after the {sample_time.date().isoformat()} UTC review sample."
            )
        else:
            metrics["audience_extra_run_available"] = True
    return not blockers, blockers, queue_count, metrics, circuit_open, failure_streak


def _candidate_meets_worthwhile_criteria(candidate: OpportunityDiscoveryCandidate) -> bool:
    """Predeclared Phase 6 metric rule, independent of later source volume."""
    destination_is_official = (
        candidate.source_url.startswith("https://www.grants.gov/search-results-detail/")
        and candidate.destination_url == candidate.source_url
        and candidate.destination_host == "www.grants.gov"
        and candidate.effective_host == "www.grants.gov"
    )
    deadline_is_current_or_unknown = (
        candidate.deadline_utc is None or _as_utc(candidate.deadline_utc) > utcnow()
    )
    # This single-source adapter only yields Grants.gov grant opportunities;
    # source-stated explicit foreign eligibility is required for the 50% numerator.
    return bool(
        candidate.status in {"draft_created", "listed"}
        and candidate.is_explicit_non_us
        and destination_is_official
        and deadline_is_current_or_unknown
    )


def _record_review_metric(
    session: AsyncSession,
    candidate: OpportunityDiscoveryCandidate,
    review_minutes: int,
) -> None:
    session.add(
        OpportunityDiscoveryCandidateEvent(
            candidate_id=candidate.id,
            run_id=candidate.last_run_id,
            event_type="human_review_metric",
            previous_status=None,
            new_status=candidate.status,
            previous_hash=None,
            new_hash=candidate.content_hash,
            review_minutes=review_minutes,
            worthwhile_to_list=_candidate_meets_worthwhile_criteria(candidate),
            created_at=utcnow(),
        )
    )


def _scrub_rejected_candidate(candidate: OpportunityDiscoveryCandidate) -> None:
    """Remove source-derived text/link fields; keep only a keyed audit marker."""
    candidate.source_record_id = None
    candidate.opportunity_number = None
    candidate.title = "[content removed]"
    candidate.agency_name = None
    candidate.agency_code = None
    candidate.source_url = "https://www.grants.gov/"
    candidate.destination_url = "https://www.grants.gov/"
    candidate.destination_host = "www.grants.gov"
    candidate.effective_host = "www.grants.gov"
    candidate.eligibility_text = None
    candidate.applicant_types = []
    candidate.is_explicit_non_us = False
    candidate.is_individual_eligible = False
    candidate.eligibility_route = None
    candidate.deadline_text = None
    candidate.deadline_timezone = None
    candidate.deadline_utc = None
    candidate.source_updated_text = None
    candidate.source_status = None
    candidate.approved_content_hash = None
    candidate.approved_destination_url = None
    candidate.approved_destination_host = None
    candidate.approved_effective_host = None


def _validate_review_minutes(value: int) -> int:
    if value < 0 or value > 180:
        raise HTTPException(status_code=422, detail="Review time must be between 0 and 180 minutes.")
    return value


@router.get("", response_class=HTMLResponse)
async def discovery_dashboard(
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
):
    control, source = await _ensure_seed_rows(session)
    await _expire_stale_queued_requests(session, source.id)
    await session.commit()
    ready, blockers, queue_count, metrics, circuit_open, failure_streak = await _run_readiness(
        session, control, source
    )
    global_switch_blockers = [
        item for item in blockers
        if item != "Database global hard kill switch is off."
    ]
    global_switch_ready = not global_switch_blockers
    candidates = (
        await session.execute(
            select(OpportunityDiscoveryCandidate)
            .where(
                OpportunityDiscoveryCandidate.source_id == source.id,
                OpportunityDiscoveryCandidate.status.in_(ACTIVE_REVIEW_STATUSES),
            )
            .order_by(OpportunityDiscoveryCandidate.first_seen_at.asc())
            .limit(MAX_PENDING)
        )
    ).scalars().all()
    runs = await _latest_runs(session, source.id, 10)

    candidate_ids = [candidate.id for candidate in candidates if candidate.id is not None]
    candidate_audit: dict[int, list[ModerationAuditEvent]] = {cid: [] for cid in candidate_ids}
    if candidate_ids:
        audit_rows = (
            await session.execute(
                select(ModerationAuditEvent)
                .where(
                    ModerationAuditEvent.subject_type
                    == ModerationSubjectType.OPPORTUNITY_DISCOVERY_CANDIDATE.value,
                    ModerationAuditEvent.subject_id.in_(candidate_ids),
                )
                .order_by(ModerationAuditEvent.created_at.desc())
            )
        ).scalars().all()
        for item in audit_rows:
            candidate_audit.setdefault(item.subject_id, []).append(item)

    review_events = (
        await session.execute(
            select(OpportunityDiscoveryCandidateEvent)
            .where(
                OpportunityDiscoveryCandidateEvent.event_type == "human_review_metric",
                OpportunityDiscoveryCandidateEvent.review_minutes.is_not(None),
            )
            .order_by(OpportunityDiscoveryCandidateEvent.created_at.asc())
        )
    ).scalars().all()
    durations = [event.review_minutes for event in review_events if event.review_minutes is not None]
    median_review_minutes = round(float(median(durations)), 1) if durations else None
    latest_worthwhile_metric: dict[int, bool | None] = {}
    for event in review_events:
        if event.candidate_id is not None:
            latest_worthwhile_metric[event.candidate_id] = event.worthwhile_to_list

    decision_events = (
        await session.execute(
            select(ModerationAuditEvent)
            .where(
                ModerationAuditEvent.subject_type
                == ModerationSubjectType.OPPORTUNITY_DISCOVERY_CANDIDATE.value,
            )
            .order_by(ModerationAuditEvent.created_at.asc())
        )
    ).scalars().all()
    latest_decision: dict[int, ModerationAuditEvent] = {}
    for event in decision_events:
        if event.new_status in {"draft_created", "listed", "rejected"}:
            latest_decision[event.subject_id] = event
    reviewed_total = len(latest_decision)
    worthwhile = sum(
        1
        for candidate_id in latest_decision
        if latest_worthwhile_metric.get(candidate_id) is True
    )
    worthwhile_pct = round((worthwhile / reviewed_total * 100) if reviewed_total else 0.0, 1)

    now = utcnow()
    retention_preview = {
        "pending_30d": await _count(
            session,
            select(func.count(OpportunityDiscoveryCandidate.id)).where(
                *pending_candidate_30d_filters(source.id, now)
            ),
        ),
        "candidate_12m": await _count(
            session,
            select(func.count(OpportunityDiscoveryCandidate.id)).where(
                *candidate_12m_purge_preview_filters(source.id, now)
            ),
        ),
        "run_60d": await _count(
            session,
            select(func.count(OpportunityDiscoveryRun.id)).where(
                *terminal_run_60d_filters(source.id, now)
            ),
        ),
        "run_missing_finished": await _count(
            session,
            select(func.count(OpportunityDiscoveryRun.id)).where(
                *terminal_run_missing_finish_filters(source.id)
            ),
        ),
        "seen_12m": await _count(
            session,
            select(func.count(OpportunityDiscoverySeenKey.id)).where(
                *seen_key_12m_filters(source.id, now)
            ),
        ),
        "machine_event_12m": await _count(
            session,
            select(func.count(OpportunityDiscoveryCandidateEvent.id)).where(
                *machine_event_12m_filters(now)
            ),
        ),
    }

    return templates.TemplateResponse(
        "admin/opportunity_discovery.html",
        {
            "request": request,
            "admin": admin,
            "control": control,
            "source": source,
            "candidates": candidates,
            "candidate_audit": candidate_audit,
            "runs": runs,
            "ready": ready,
            "blockers": blockers,
            "global_switch_ready": global_switch_ready,
            "global_switch_blockers": global_switch_blockers,
            "queue_count": queue_count,
            "metrics": metrics,
            "circuit_open": circuit_open,
            "failure_streak": failure_streak,
            "env_switch": settings.opportunity_discovery_enabled,
            "collector_db_configured": bool(settings.discovery_database_url.strip()),
            "fingerprint_key_configured": len(settings.discovery_fingerprint_key.strip()) >= 32,
            "contact_url_configured": _contact_url_is_configured(),
            "median_review_minutes": median_review_minutes,
            "reviewed_total": reviewed_total,
            "worthwhile": worthwhile,
            "worthwhile_pct": worthwhile_pct,
            "retention_preview": retention_preview,
            "retention_execution_enabled": settings.is_production and settings.discovery_retention_enabled,
            "reason_labels": REJECTION_REASONS,
            "attribution_notice": "This product uses the Grants.gov API but is not endorsed or certified by the U.S. Department of Health and Human Services.",
        },
    )


@router.post("/policy")
async def save_policy_confirmation(
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    privacy_notice_confirmed: str = Form(""),
    retention_policy_confirmed: str = Form(""),
    audience_gate_confirmed: str = Form(""),
    min_explicit_non_us_percent: float = Form(20.0),
    threshold_decision_note: str = Form(""),
    _csrf: None = Depends(_verify_csrf),
):
    if not (1.0 <= min_explicit_non_us_percent <= 100.0):
        raise HTTPException(status_code=422, detail="The explicit non-U.S. threshold must be between 1% and 100%.")
    if len(threshold_decision_note.strip()) > 500:
        raise HTTPException(status_code=422, detail="The threshold decision note must be 500 characters or fewer.")
    control, _source = await _ensure_seed_rows(session)
    if (
        abs(min_explicit_non_us_percent / 100.0 - control.min_explicit_non_us_share) > 1e-9
        and len(threshold_decision_note.strip()) < 15
    ):
        raise HTTPException(
            status_code=422,
            detail="Changing the threshold requires a new dated decision note (at least 15 characters).",
        )
    old = {
        "privacy": control.privacy_notice_confirmed,
        "retention": control.retention_policy_confirmed,
        "audience": control.audience_gate_confirmed,
        "threshold": control.min_explicit_non_us_share,
    }
    control.privacy_notice_confirmed = privacy_notice_confirmed == "1"
    control.retention_policy_confirmed = retention_policy_confirmed == "1"
    control.audience_gate_confirmed = audience_gate_confirmed == "1"
    control.min_explicit_non_us_share = min_explicit_non_us_percent / 100.0
    control.updated_at = utcnow()
    control.updated_by = admin.username
    session.add(control)
    for field, before, after in (
        ("privacy", old["privacy"], control.privacy_notice_confirmed),
        ("retention", old["retention"], control.retention_policy_confirmed),
        ("audience_gate", old["audience"], control.audience_gate_confirmed),
        ("threshold", old["threshold"], control.min_explicit_non_us_share),
    ):
        if before != after:
            _append_control_audit(
                session,
                subject_type=ModerationSubjectType.OPPORTUNITY_DISCOVERY_CONTROL,
                subject_id=control.id,
                previous_status=str(before),
                new_status=str(after),
                admin=admin,
                reason_code=f"policy_{field}_updated",
                snapshot=_audit_snapshot(
                    "control",
                    control.id,
                    (
                        f"Setting changed: {field}; threshold={min_explicit_non_us_percent}%\n"
                        f"New dated decision: {threshold_decision_note.strip()}"
                        if field == "threshold"
                        else f"Setting changed: {field}"
                    ),
                ),
            )
    await session.commit()
    return RedirectResponse(url=f"{settings.admin_url_prefix}/opportunity-discovery", status_code=303)


@router.post("/terms-review")
async def record_terms_review(
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    confirm_current_terms: str = Form(""),
    _csrf: None = Depends(_verify_csrf),
):
    _control, source = await _ensure_seed_rows(session)
    old_status = "terms_reviewed" if source.terms_reviewed_at else "terms_unreviewed"
    if confirm_current_terms == "1":
        source.terms_reviewed_at = utcnow()
        source.terms_reviewed_by = admin.username
        new_status = "terms_reviewed"
    else:
        source.terms_reviewed_at = None
        source.terms_reviewed_by = None
        source.enabled = False
        new_status = "terms_unreviewed"
    source.updated_at = utcnow()
    session.add(source)
    _append_control_audit(
        session,
        subject_type=ModerationSubjectType.OPPORTUNITY_DISCOVERY_SOURCE,
        subject_id=source.id,
        previous_status=old_status,
        new_status=new_status,
        admin=admin,
        reason_code="terms_review_recorded" if confirm_current_terms == "1" else "terms_review_revoked",
        snapshot=_audit_snapshot("source", source.id, f"Terms URL: {source.terms_url}"),
    )
    await session.commit()
    return RedirectResponse(url=f"{settings.admin_url_prefix}/opportunity-discovery", status_code=303)


@router.post("/source-switch")
async def set_source_switch(
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    enabled: str = Form(...),
    _csrf: None = Depends(_verify_csrf),
):
    _control, source = await _ensure_seed_rows(session)
    turn_on = enabled == "1"
    if turn_on and not source.terms_reviewed_at:
        raise HTTPException(status_code=409, detail="Review and record the current Grants.gov API terms first.")
    previous = "enabled" if source.enabled else "disabled"
    source.enabled = turn_on
    source.updated_at = utcnow()
    session.add(source)
    if previous != ("enabled" if turn_on else "disabled"):
        _append_control_audit(
            session,
            subject_type=ModerationSubjectType.OPPORTUNITY_DISCOVERY_SOURCE,
            subject_id=source.id,
            previous_status=previous,
            new_status="enabled" if turn_on else "disabled",
            admin=admin,
            reason_code="source_switch_changed",
            snapshot=_audit_snapshot("source", source.id, "Source: Grants.gov"),
        )
    await session.commit()
    return RedirectResponse(url=f"{settings.admin_url_prefix}/opportunity-discovery", status_code=303)


@router.post("/global-switch")
async def set_global_switch(
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    enabled: str = Form(...),
    _csrf: None = Depends(_verify_csrf),
):
    control, source = await _ensure_seed_rows(session)
    turn_on = enabled == "1"
    if turn_on:
        ready, blockers, _queue, _metrics, _circuit, _streak = await _run_readiness(
            session, control, source
        )
        # Ignore the current database kill-switch blocker when enabling it; all
        # other safeguards must already be satisfied.
        meaningful_blockers = [item for item in blockers if item != "Database global hard kill switch is off."]
        if meaningful_blockers:
            raise HTTPException(status_code=409, detail="Cannot enable collector: " + " ".join(meaningful_blockers))
    previous = "enabled" if control.global_enabled else "disabled"
    control.global_enabled = turn_on
    control.updated_at = utcnow()
    control.updated_by = admin.username
    session.add(control)
    if previous != ("enabled" if turn_on else "disabled"):
        _append_control_audit(
            session,
            subject_type=ModerationSubjectType.OPPORTUNITY_DISCOVERY_CONTROL,
            subject_id=control.id,
            previous_status=previous,
            new_status="enabled" if turn_on else "disabled",
            admin=admin,
            reason_code="global_kill_switch_changed",
            snapshot=_audit_snapshot("control", control.id, "Global collector hard kill switch"),
        )
    await session.commit()
    return RedirectResponse(url=f"{settings.admin_url_prefix}/opportunity-discovery", status_code=303)


@router.post("/circuit-reset")
async def reset_source_circuit(
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    confirm_source_review: str = Form(""),
    _csrf: None = Depends(_verify_csrf),
):
    if confirm_source_review != "1":
        raise HTTPException(status_code=422, detail="Confirm you reviewed the circuit-breaker cause before resetting it.")
    _control, source = await _ensure_seed_rows(session)
    old_reset_at = source.circuit_reset_at
    source.circuit_reset_at = utcnow()
    source.circuit_reset_by = admin.username
    source.updated_at = utcnow()
    session.add(source)
    _append_control_audit(
        session,
        subject_type=ModerationSubjectType.OPPORTUNITY_DISCOVERY_SOURCE,
        subject_id=source.id,
        previous_status="circuit_open" if old_reset_at else "unreset",
        new_status="circuit_reset",
        admin=admin,
        reason_code="circuit_reset_after_manual_review",
        snapshot=_audit_snapshot("source", source.id, "Source: Grants.gov"),
    )
    await session.commit()
    return RedirectResponse(url=f"{settings.admin_url_prefix}/opportunity-discovery", status_code=303)


@router.post("/run")
async def queue_discovery_run_request(
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    authorize_extra_audience_run: str = Form(""),
    audience_review_note: str = Form(""),
    _csrf: None = Depends(_verify_csrf),
):
    control, source = await _ensure_seed_rows(session)
    await _expire_stale_queued_requests(session, source.id)
    await session.commit()
    ready, blockers, queue_count, metrics, _circuit_open, failure_streak = await _run_readiness(
        session, control, source
    )
    if not ready:
        raise HTTPException(status_code=409, detail="Request was not queued: " + " ".join(blockers))
    audience_review_override = bool(metrics.get("audience_below_threshold"))
    audience_review_note = audience_review_note.strip()
    if audience_review_override:
        if not metrics.get("audience_extra_run_available"):
            raise HTTPException(status_code=409, detail="The one-time audience-review run is not available.")
        if authorize_extra_audience_run != "1":
            raise HTTPException(
                status_code=409,
                detail="Below-threshold request requires explicit authorization for the one additional capped run.",
            )
        if len(audience_review_note) < 15 or len(audience_review_note) > 500:
            raise HTTPException(
                status_code=422,
                detail="The one-time audience review note must be between 15 and 500 characters.",
            )
    if queue_count >= MAX_PENDING:
        raise HTTPException(status_code=409, detail="Review queue is at capacity.")

    cursor_result = await session.execute(
        select(OpportunityDiscoveryRun)
        .where(
            OpportunityDiscoveryRun.source_id == source.id,
            OpportunityDiscoveryRun.status == "completed",
            OpportunityDiscoveryRun.cursor_after.is_not(None),
        )
        .order_by(OpportunityDiscoveryRun.requested_at.desc())
        .limit(1)
    )
    previous_run = cursor_result.scalars().first()
    cursor_before = previous_run.cursor_after if previous_run and previous_run.cursor_after is not None else 0
    requested_limit = min(MAX_PER_RUN, MAX_PENDING - queue_count)
    requested_at = utcnow()
    run = OpportunityDiscoveryRun(
        source_id=source.id,
        status="queued",
        requested_at=requested_at,
        requested_by=admin.username,
        expires_at=requested_at + timedelta(hours=24),
        cursor_before=cursor_before,
        requested_limit=requested_limit,
        audience_review_override=audience_review_override,
        parser_version="grantsgov-v1",
        failure_streak=failure_streak,
        counters={},
    )
    session.add(run)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="A source request is already queued or running.") from exc

    _record_run_event(
        session,
        run,
        event_type="run_queued",
        previous_status=None,
        new_status="queued",
    )
    _append_control_audit(
        session,
        subject_type=ModerationSubjectType.OPPORTUNITY_DISCOVERY_RUN,
        subject_id=run.id,
        previous_status=None,
        new_status="queued",
        admin=admin,
        reason_code=(
            "audience_one_time_extra_run_authorized"
            if audience_review_override
            else "manual_run_request_queued"
        ),
        snapshot=_audit_snapshot(
            "run",
            run.id,
            (
                f"Requester: {admin.username}; cap: {requested_limit}; expires: {run.expires_at.isoformat()}"
                + (
                    f"\nOne-time audience review note: {audience_review_note}"
                    if audience_review_override
                    else ""
                )
            ),
        ),
    )
    await session.commit()
    return RedirectResponse(url=f"{settings.admin_url_prefix}/opportunity-discovery?run={run.id}", status_code=303)


@router.post("/runs/{run_id}/cancel")
async def cancel_discovery_run_request(
    run_id: int,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    _csrf: None = Depends(_verify_csrf),
):
    _control, source = await _ensure_seed_rows(session)
    run = (
        await session.execute(
            select(OpportunityDiscoveryRun)
            .where(
                OpportunityDiscoveryRun.id == run_id,
                OpportunityDiscoveryRun.source_id == source.id,
            )
            .with_for_update()
        )
    ).scalars().first()
    if run is None:
        raise HTTPException(status_code=404, detail="Run request not found.")
    if run.status != "queued":
        raise HTTPException(status_code=409, detail="Only a queued request can be cancelled.")

    now = utcnow()
    if _as_utc(run.expires_at) <= now:
        previous_status = run.status
        run.status = "expired"
        run.error_code = "request_expired_admin"
        run.finished_at = now
        session.add(run)
        _record_run_event(
            session,
            run,
            event_type="run_expired",
            previous_status=previous_status,
            new_status="expired",
        )
        _append_system_run_audit(
            session,
            run,
            previous_status=previous_status,
            new_status="expired",
            actor="system:discovery-expiry",
            reason_code="request_expired",
            detail="Queued request expired before an operator claimed it.",
        )
        await session.commit()
        return RedirectResponse(
            url=f"{settings.admin_url_prefix}/opportunity-discovery?expired={run.id}",
            status_code=303,
        )

    previous_status = run.status
    run.status = "cancelled"
    run.error_code = "admin_cancelled"
    run.finished_at = now
    session.add(run)
    _record_run_event(
        session,
        run,
        event_type="run_cancelled",
        previous_status=previous_status,
        new_status="cancelled",
    )
    _append_control_audit(
        session,
        subject_type=ModerationSubjectType.OPPORTUNITY_DISCOVERY_RUN,
        subject_id=run.id,
        previous_status=previous_status,
        new_status="cancelled",
        admin=admin,
        reason_code="queued_run_cancelled",
        snapshot=_audit_snapshot("run", run.id, f"Cancelled by admin:{admin.username} before worker claim."),
    )
    await session.commit()
    return RedirectResponse(
        url=f"{settings.admin_url_prefix}/opportunity-discovery?cancelled={run.id}",
        status_code=303,
    )


@router.post("/candidates/{candidate_id}/draft")
async def create_candidate_draft(
    candidate_id: int,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    review_minutes: int = Form(...),
    _csrf: None = Depends(_verify_csrf),
):
    review_minutes = _validate_review_minutes(review_minutes)
    candidate = await session.get(OpportunityDiscoveryCandidate, candidate_id, with_for_update=True)
    if not candidate:
        raise HTTPException(status_code=404, detail="Candidate not found")
    if candidate.status != "pending" or candidate.linked_opportunity_id is not None:
        raise HTTPException(status_code=409, detail="Only an unlinked pending candidate can become a draft.")

    base_slug = slugify(candidate.title) or f"grants-opportunity-{candidate.id}"
    slug = f"{base_slug}-grants-{candidate.source_record_id or candidate.id}"
    suffix = 2
    while (
        await session.execute(select(Opportunity.id).where(Opportunity.slug == slug))
    ).first():
        slug = f"{base_slug}-grants-{candidate.source_record_id or candidate.id}-{suffix}"
        suffix += 1

    grant_category = (
        await session.execute(select(Category).where(Category.slug == "grant"))
    ).scalars().first()
    opportunity = Opportunity(
        name=candidate.title,
        slug=slug,
        description=(
            "Discovered through the Grants.gov API. Confirm the current opportunity, "
            "eligibility, deadlines, and application instructions directly at the "
            "official source before publication. This Radar draft is not an endorsement."
        ),
        official_url=candidate.source_url,
        category_id=grant_category.id if grant_category else None,
        status=OpportunityStatus.NEEDS_VERIFICATION,
        verification_status=VerificationStatus.UNVERIFIED,
        is_free=False,
        requires_deposit=False,
        requires_kyc=None,
        date_discovered=candidate.first_seen_at,
        last_checked_at=candidate.last_checked_at,
    )
    session.add(opportunity)
    await session.flush()
    session.add(
        Source(
            opportunity_id=opportunity.id,
            source_type=SourceType.AUTOMATED,
            url=candidate.source_url,
            title="Grants.gov",
            notes=None,
            is_verified=False,
            last_checked_at=candidate.last_checked_at,
            created_at=utcnow(),
        )
    )
    previous_status = candidate.status
    candidate.linked_opportunity_id = opportunity.id
    append_candidate_review_event(
        session,
        candidate,
        previous_status=previous_status,
        new_status="draft_created",
        actor=f"admin:{admin.username}",
        reason_code="worth_listing_draft_created",
    )
    _record_review_metric(session, candidate, review_minutes)
    await session.commit()
    return RedirectResponse(
        url=f"{settings.admin_url_prefix}/opportunities/{opportunity.id}/edit?discovery=1",
        status_code=303,
    )


@router.post("/candidates/{candidate_id}/reject")
async def reject_discovery_candidate(
    candidate_id: int,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    reason_code: str = Form(...),
    review_minutes: int = Form(...),
    _csrf: None = Depends(_verify_csrf),
):
    review_minutes = _validate_review_minutes(review_minutes)
    if reason_code not in REJECTION_REASONS:
        raise HTTPException(status_code=422, detail="Choose a valid rejection reason.")
    candidate = await session.get(OpportunityDiscoveryCandidate, candidate_id, with_for_update=True)
    if not candidate:
        raise HTTPException(status_code=404, detail="Candidate not found")
    if candidate.status not in {"pending", "needs_re_review", "draft_needs_review", "draft_created", "listed"}:
        raise HTTPException(status_code=409, detail="This candidate is already closed to review.")
    previous_status = candidate.status
    if candidate.linked_opportunity_id:
        opportunity = await session.get(Opportunity, candidate.linked_opportunity_id)
        if opportunity:
            opportunity.status = OpportunityStatus.NEEDS_VERIFICATION
            opportunity.verification_status = VerificationStatus.UNVERIFIED
            opportunity.updated_at = utcnow()
            session.add(opportunity)
    append_candidate_review_event(
        session,
        candidate,
        previous_status=previous_status,
        new_status="rejected",
        actor=f"admin:{admin.username}",
        reason_code=reason_code,
        require_reason=True,
    )
    _scrub_rejected_candidate(candidate)
    session.add(candidate)
    _record_review_metric(session, candidate, review_minutes)
    await session.commit()
    return RedirectResponse(url=f"{settings.admin_url_prefix}/opportunity-discovery", status_code=303)


@router.post("/candidates/{candidate_id}/draft-update-reviewed")
async def acknowledge_private_draft_update(
    candidate_id: int,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    review_minutes: int = Form(...),
    confirm_current_draft: str = Form(""),
    _csrf: None = Depends(_verify_csrf),
):
    review_minutes = _validate_review_minutes(review_minutes)
    if confirm_current_draft != "1":
        raise HTTPException(status_code=422, detail="Confirm that you reviewed the current source and private draft.")
    candidate = await session.get(OpportunityDiscoveryCandidate, candidate_id, with_for_update=True)
    if not candidate:
        raise HTTPException(status_code=404, detail="Candidate not found")
    if candidate.status != "draft_needs_review" or not candidate.linked_opportunity_id:
        raise HTTPException(status_code=409, detail="Only a linked private draft with source changes can be acknowledged here.")
    if (candidate.source_status or "").strip().lower() != "posted":
        raise HTTPException(status_code=409, detail="The source is not currently posted. Keep the draft unpublished and reject or close it after review.")
    opportunity = await session.get(Opportunity, candidate.linked_opportunity_id)
    if not opportunity:
        raise HTTPException(status_code=409, detail="The linked private Radar draft no longer exists.")
    if opportunity.status == OpportunityStatus.ACTIVE:
        raise HTTPException(status_code=409, detail="The listing is already active; use the public listing re-review workflow instead.")
    if (opportunity.official_url or "") != candidate.source_url:
        raise HTTPException(status_code=409, detail="Restore the Grants.gov source URL on the private Radar draft before acknowledgement.")
    if opportunity.name.strip() != candidate.title.strip():
        raise HTTPException(status_code=409, detail="Update the private Radar draft title to match the current source title before acknowledgement.")

    previous_status = candidate.status
    append_candidate_review_event(
        session,
        candidate,
        previous_status=previous_status,
        new_status="draft_created",
        actor=f"admin:{admin.username}",
        reason_code="source_update_reviewed_private_draft",
    )
    _record_review_metric(session, candidate, review_minutes)
    await session.commit()
    return RedirectResponse(url=f"{settings.admin_url_prefix}/opportunity-discovery", status_code=303)


@router.post("/candidates/{candidate_id}/re-review")
async def re_review_discovery_candidate(
    candidate_id: int,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    review_minutes: int = Form(...),
    confirm_current_listing: str = Form(""),
    _csrf: None = Depends(_verify_csrf),
):
    review_minutes = _validate_review_minutes(review_minutes)
    if confirm_current_listing != "1":
        raise HTTPException(status_code=422, detail="Confirm that you reviewed the updated source and Radar listing.")
    candidate = await session.get(OpportunityDiscoveryCandidate, candidate_id, with_for_update=True)
    if not candidate:
        raise HTTPException(status_code=404, detail="Candidate not found")
    if candidate.status != "needs_re_review" or not candidate.linked_opportunity_id:
        raise HTTPException(status_code=409, detail="Only a linked changed candidate can be re-reviewed.")
    opportunity = await session.get(Opportunity, candidate.linked_opportunity_id)
    if not opportunity:
        raise HTTPException(status_code=409, detail="The linked Radar listing no longer exists.")
    if (candidate.source_status or "").strip().lower() != "posted":
        raise HTTPException(status_code=409, detail="The Grants.gov source is no longer posted; do not restore its outbound link.")
    if opportunity.status != OpportunityStatus.ACTIVE:
        raise HTTPException(status_code=409, detail="Set the Radar listing to Active after reviewing it, then re-review this source record.")
    if (opportunity.official_url or "") != candidate.source_url:
        raise HTTPException(status_code=409, detail="Restore the Grants.gov source URL on the Radar listing before re-review.")
    if opportunity.name.strip() != candidate.title.strip():
        raise HTTPException(status_code=409, detail="Update the Radar listing title to match the current source title before re-review.")

    previous_status = candidate.status
    candidate.approved_content_hash = candidate.content_hash
    candidate.approved_destination_url = candidate.destination_url
    candidate.approved_destination_host = candidate.destination_host
    candidate.approved_effective_host = candidate.effective_host
    append_candidate_review_event(
        session,
        candidate,
        previous_status=previous_status,
        new_status="listed",
        actor=f"admin:{admin.username}",
        reason_code="re_reviewed_after_source_change",
    )
    _record_review_metric(session, candidate, review_minutes)
    await session.commit()
    return RedirectResponse(url=f"{settings.admin_url_prefix}/opportunity-discovery", status_code=303)


@router.post("/retention/apply")
async def apply_discovery_retention(
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    confirm_backup_and_apply: str = Form(""),
    _csrf: None = Depends(_verify_csrf),
):
    # A second environment-level switch is required after the user's deployment
    # cutover, backup, and validation. QA/browser data must not be cleaned up.
    if not settings.is_production or not settings.discovery_retention_enabled:
        raise HTTPException(status_code=409, detail="Retention execution is disabled unless the post-cutover production retention switch is explicitly enabled.")
    if confirm_backup_and_apply != "1":
        raise HTTPException(status_code=422, detail="Confirm the backup/validation and retention action first.")
    control, source = await _ensure_seed_rows(session)
    if control.global_enabled or source.enabled:
        raise HTTPException(status_code=409, detail="Turn off the global and Grants.gov source switches before applying retention.")
    if not control.retention_policy_confirmed:
        raise HTTPException(status_code=409, detail="The retention policy has not been confirmed.")

    now = utcnow()
    pending_old = (
        await session.execute(
            select(OpportunityDiscoveryCandidate)
            .where(*pending_candidate_30d_filters(source.id, now))
            .with_for_update()
        )
    ).scalars().all()
    for candidate in pending_old:
        previous = candidate.status
        candidate.status = "archived"
        candidate.review_reason_code = "retention_30d_archive"
        _scrub_rejected_candidate(candidate)
        session.add(candidate)
        append_moderation_audit_event(
            session,
            subject_type=ModerationSubjectType.OPPORTUNITY_DISCOVERY_CANDIDATE,
            subject_id=candidate.id,
            previous_status=previous,
            new_status="archived",
            actor=f"admin:{admin.username}",
            reason="retention_30d_archive",
            subject_text_snapshot=candidate_audit_snapshot(candidate),
            require_reason=False,
        )

    old_candidate_ids = (
        await session.execute(
            select(OpportunityDiscoveryCandidate.id).where(
                *archived_candidate_12m_filters(source.id, now)
            )
        )
    ).scalars().all()
    if old_candidate_ids:
        await session.execute(
            delete(OpportunityDiscoveryCandidate).where(
                OpportunityDiscoveryCandidate.id.in_(old_candidate_ids)
            )
        )
    old_seen = await session.execute(
        delete(OpportunityDiscoverySeenKey).where(
            *seen_key_12m_filters(source.id, now)
        )
    )
    old_runs = await session.execute(
        delete(OpportunityDiscoveryRun).where(
            *terminal_run_60d_filters(source.id, now)
        )
    )
    old_machine_events = await session.execute(
        delete(OpportunityDiscoveryCandidateEvent).where(
            *machine_event_12m_filters(now)
        )
    )
    _append_control_audit(
        session,
        subject_type=ModerationSubjectType.OPPORTUNITY_DISCOVERY_CONTROL,
        subject_id=control.id,
        previous_status="retention_previewed",
        new_status="retention_applied",
        admin=admin,
        reason_code="manual_retention_after_backup",
        snapshot=(
            f"Archived pending: {len(pending_old)}; purged candidates: {len(old_candidate_ids)}; "
            f"seen keys: {old_seen.rowcount or 0}; runs: {old_runs.rowcount or 0}; "
            f"machine events: {old_machine_events.rowcount or 0}."
        ),
    )
    await session.commit()
    return RedirectResponse(url=f"{settings.admin_url_prefix}/opportunity-discovery?retention=applied", status_code=303)
