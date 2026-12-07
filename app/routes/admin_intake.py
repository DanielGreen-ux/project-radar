"""Default-off admin review UI for the generic intake candidate queue.

Two things happen here, and nothing else: an administrator may fetch a page
from Web3.Career on demand, and an administrator may approve a candidate into
a publicly visible Opportunity.

Fetching never publishes. Every fetched record lands in this queue as a
candidate and waits for a human decision. There is no timer and no background
worker - a fetch happens only when someone presses the button.
"""
import logging

import os

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import inspect as sa_inspect, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_session
from app.models import (
    AdminUser,
    Category,
    ModerationAuditEvent,
    ModerationSubjectType,
    Opportunity,
    OpportunityIntakeCandidate,
    OpportunityIntakeSource,
)
from app.models.types import utcnow
from app.services.auth import current_admin
from app.services.csrf import CSRF_FORM_FIELD, validate_csrf_token
from app.services.failure_report import format_failure
from app.services.discovery.preliminary_review_flags import preliminary_review_flags
from app.services.discovery.web3career_client import (
    TOKEN_ENV_VAR,
    Web3CareerAuthError,
    Web3CareerClientError,
    Web3CareerConfigurationError,
    Web3CareerTransportError,
)
from app.services.discovery.web3career_staging import (
    MAX_ITEMS_PER_RUN,
    SOURCE_KEY as WEB3CAREER_SOURCE_KEY,
    run_web3career_staging,
)
from app.services.moderation_audit import MAX_MODERATION_REASON_LENGTH
from app.services.notification_inbox import fan_out_publication_alerts
from app.services.opportunity_intake import (
    IntakePolicyError,
    REVIEWABLE_STATES,
    approve_candidate_for_listing,
    create_linked_draft_from_queue,
    parse_review_date,
    record_candidate_outcome,
)
from app.templates_config import templates


router = APIRouter(prefix=settings.admin_url_prefix, tags=["admin-intake"])

logger = logging.getLogger(__name__)


def _require_queue_enabled() -> None:
    if not settings.generic_intake_queue_enabled:
        raise HTTPException(status_code=404, detail="Not found")


async def verify_csrf(request: Request) -> None:
    form = await request.form()
    if not validate_csrf_token(form.get(CSRF_FORM_FIELD), request.state.csrf_nonce):
        raise HTTPException(
            status_code=403,
            detail="Your session expired or the form was not submitted from Radar. Reload and try again.",
        )


async def _load_candidate_for_update(
    session: AsyncSession,
    candidate_id: int,
) -> OpportunityIntakeCandidate:
    candidate = (
        await session.execute(
            select(OpportunityIntakeCandidate)
            .where(OpportunityIntakeCandidate.id == candidate_id)
            .with_for_update()
        )
    ).scalars().first()
    if candidate is None:
        raise HTTPException(status_code=404, detail="Intake candidate not found")
    return candidate


async def _render_queue(
    request: Request,
    admin: AdminUser,
    session: AsyncSession,
    *,
    error: str | None = None,
    message: str | None = None,
    diagnostics: str | None = None,
    status_code: int = 200,
):
    _require_queue_enabled()
    # A rollback expires every ORM instance in this session, and current_admin
    # shares it. Rendering the layout reads admin.username from synchronous
    # template code, which would then trigger a lazy load that async SQLAlchemy
    # cannot perform (MissingGreenlet) - so the page died instead of showing the
    # refusal reason. Reload the row before rendering anything.
    try:
        admin_state = sa_inspect(admin, raiseerr=False)
        admin_identity = admin_state.identity if admin_state is not None else None
    except Exception:
        admin_identity = None
    if admin_identity:
        try:
            refreshed_admin = await session.get(
                AdminUser, admin_identity[0], populate_existing=True
            )
        except Exception:
            refreshed_admin = None
        if refreshed_admin is not None:
            admin = refreshed_admin
    candidates = (
        await session.execute(
            select(OpportunityIntakeCandidate)
            .where(OpportunityIntakeCandidate.status.in_(tuple(REVIEWABLE_STATES)))
            .order_by(OpportunityIntakeCandidate.first_seen_at.asc(), OpportunityIntakeCandidate.id.asc())
            .limit(200)
        )
    ).scalars().all()
    linked_ids = [candidate.linked_opportunity_id for candidate in candidates if candidate.linked_opportunity_id]
    opportunities: dict[int, Opportunity] = {}
    if linked_ids:
        opportunities = {
            opportunity.id: opportunity
            for opportunity in (
                await session.execute(select(Opportunity).where(Opportunity.id.in_(linked_ids)))
            ).scalars().all()
        }
    categories = (
        await session.execute(select(Category).order_by(Category.name.asc()))
    ).scalars().all()
    candidate_ids = [candidate.id for candidate in candidates if candidate.id]
    audit_history: dict[int, list[ModerationAuditEvent]] = {candidate_id: [] for candidate_id in candidate_ids}
    if candidate_ids:
        events = (
            await session.execute(
                select(ModerationAuditEvent)
                .where(
                    ModerationAuditEvent.subject_type
                    == ModerationSubjectType.OPPORTUNITY_INTAKE_CANDIDATE.value,
                    ModerationAuditEvent.subject_id.in_(candidate_ids),
                )
                .order_by(ModerationAuditEvent.created_at.desc(), ModerationAuditEvent.id.desc())
            )
        ).scalars().all()
        for event in events:
            audit_history[event.subject_id].append(event)
    # The fetch panel needs the cap and the recent attempts on every render,
    # including the error renders, so the numbers always match what happened.
    source_row = (
        await session.execute(
            select(OpportunityIntakeSource).where(
                OpportunityIntakeSource.source_key == WEB3CAREER_SOURCE_KEY
            )
        )
    ).scalars().first()
    return templates.TemplateResponse(
        "admin/intake_queue.html",
        {
            "request": request,
            "admin": admin,
            "candidates": candidates,
            "opportunities": opportunities,
            "categories": categories,
            "audit_history": audit_history,
            "candidate_review_flags": {
                candidate.id: preliminary_review_flags(
                    description=candidate.description,
                    source_url=candidate.source_url,
                    destination_url=candidate.destination_url,
                )
                for candidate in candidates
                if candidate.id is not None
            },
            "demo_fixture_enabled": (
                settings.app_env.lower() == "development"
                and settings.web3career_synthetic_demo_enabled
            ),
            "error": error,
            "message": message,
            "fetch_min": FETCH_MIN,
            "fetch_max": FETCH_MAX,
            "fetch_default": FETCH_DEFAULT,
            "fetch_cap": source_row.max_runs_per_day if source_row is not None else 4,
            "fetch_used": await _fetch_counts_today(session),
            "fetch_token_state": _token_presence(),
            "recent_runs": await _recent_fetch_runs(session),
            "diagnostics": diagnostics,
            "today": utcnow().date().isoformat(),
            "reason_max_length": MAX_MODERATION_REASON_LENGTH,
        },
        status_code=status_code,
    )


@router.get("/fetch-review", response_class=HTMLResponse)
async def intake_review_queue(
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    error: str | None = None,
    done: str | None = None,
    demo: str | None = None,
    records: int | None = None,
    unique: int | None = None,
):
    _require_queue_enabled()
    if demo == "synthetic":
        count_note = (
            f" {records} fixture records produced {unique} distinct candidates."
            if records is not None and unique is not None
            else ""
        )
        message = (
            f"Synthetic fixtures staged in this local review queue.{count_note} "
            "No Web3.Career API was contacted; this data is not a source-permission record."
        )
    else:
        message = "Review decision saved." if done == "1" else None
    return await _render_queue(request, admin, session, error=error, message=message)


@router.post("/fetch-review/{candidate_id}/create-draft")
async def create_intake_draft(
    candidate_id: int,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    title: str = Form(""),
    description: str = Form(""),
    category_id: str = Form(""),
    _csrf: None = Depends(verify_csrf),
):
    _require_queue_enabled()
    candidate = await _load_candidate_for_update(session, candidate_id)
    if candidate.source_key == "web3career.synthetic_local":
        raise HTTPException(status_code=403, detail="Synthetic fixtures are read-only in the review queue.")
    parsed_category_id = None
    if category_id.strip():
        if not category_id.strip().isdecimal() or int(category_id.strip()) <= 0:
            raise HTTPException(status_code=400, detail="Choose a valid category.")
        parsed_category_id = int(category_id.strip())
    try:
        opportunity = await create_linked_draft_from_queue(
            session,
            candidate,
            admin=admin,
            title=title,
            description=description,
            category_id=parsed_category_id,
        )
        await session.commit()
    except IntakePolicyError as exc:
        await session.rollback()
        return await _render_queue(
            request, admin, session, error=str(exc), status_code=400
        )
    return RedirectResponse(
        url=f"{settings.admin_url_prefix}/opportunities/{opportunity.id}/edit?intake=1",
        status_code=303,
    )


async def _render_refusal(
    request: Request,
    admin: AdminUser,
    session: AsyncSession,
    exc: BaseException,
    candidate_id: int,
    *,
    status_code: int,
) -> HTMLResponse:
    """Show a policy refusal on the queue page, with a fallback if that fails.

    The transaction is already rolled back by the caller, so nothing was
    written. If the queue page cannot render at all, the standalone detail
    page still carries the reason to whoever can act on it.
    """
    message = str(exc)
    try:
        return await _render_queue(
            request, admin, session, error=message, status_code=status_code
        )
    except Exception:
        logger.exception("Intake queue could not be re-rendered after a refusal.")
        return HTMLResponse(
            status_code=status_code,
            content=templates.env.get_template("admin/intake_failure.html").render(
                request=request,
                admin=admin,
                error=f"Approval refused for candidate #{candidate_id}: {message}",
                diagnostics=format_failure(exc),
            ),
        )


async def _render_approval_failure(
    request: Request,
    admin: AdminUser,
    session: AsyncSession,
    exc: BaseException,
    candidate_id: int,
) -> HTMLResponse:
    """Show a failed approval instead of an empty 500 page.

    Nothing was published: the caller rolls the transaction back before this
    runs. If the queue itself cannot be re-rendered, a minimal standalone
    page still carries the detail to whoever can act on it.
    """
    diagnostics = format_failure(exc)
    message = (
        f"Approval failed for candidate #{candidate_id}: {type(exc).__name__}. "
        "Nothing was published and the database change was rolled back. "
        "The technical detail below is admin-only."
    )
    try:
        return await _render_queue(
            request,
            admin,
            session,
            error=message,
            diagnostics=diagnostics,
            status_code=500,
        )
    except Exception:  # The fallback must not raise as well.
        logger.exception("Intake queue could not be re-rendered after a failed approval.")
        return HTMLResponse(
            status_code=500,
            content=templates.env.get_template("admin/intake_failure.html").render(
                request=request,
                admin=admin,
                error=message,
                diagnostics=diagnostics,
            ),
        )


@router.post("/fetch-review/{candidate_id}/approve")
async def approve_intake_candidate(
    candidate_id: int,
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    source_last_checked_date: str = Form(""),
    confirm_source_current: str = Form(""),
    confirm_draft_reviewed: str = Form(""),
    category_id: str = Form(""),
    how_it_works: str = Form(""),
    requirements: str = Form(""),
    _csrf: None = Depends(verify_csrf),
):
    _require_queue_enabled()
    candidate = await _load_candidate_for_update(session, candidate_id)
    if candidate.source_key == "web3career.synthetic_local":
        raise HTTPException(
            status_code=403,
            detail="Synthetic local fixtures can never be approved or published.",
        )
    if confirm_source_current != "yes" or confirm_draft_reviewed != "yes":
        return await _render_queue(
            request,
            admin,
            session,
            error="Check both explicit confirmations before approving this item.",
            status_code=400,
        )
    chosen_category_id: int | None = None
    if category_id.strip():
        try:
            chosen_category_id = int(category_id.strip())
        except ValueError:
            return await _render_queue(
                request,
                admin,
                session,
                error="The chosen category is not a valid selection.",
                status_code=400,
            )
    try:
        checked_at = parse_review_date(source_last_checked_date)
        opportunity = await approve_candidate_for_listing(
            session,
            candidate,
            admin=admin,
            checked_at=checked_at,
            confirm_source_current=True,
            confirm_draft_reviewed=True,
            category_id=chosen_category_id,
            how_it_works=how_it_works,
            requirements=requirements,
        )
        if opportunity is None and getattr(candidate, 'linked_opportunity_id', None) is not None:
            opportunity = await session.get(Opportunity, candidate.linked_opportunity_id)
        if opportunity is not None:
            await fan_out_publication_alerts(session, opportunity)
        await session.commit()
    except IntakePolicyError as exc:
        await session.rollback()
        return await _render_refusal(
            request, admin, session, exc, candidate_id, status_code=409
        )
    except Exception as exc:  # Admin-only diagnostic surface; nothing is published.
        await session.rollback()
        logger.exception("Intake approval failed for candidate %s", candidate_id)
        return await _render_approval_failure(request, admin, session, exc, candidate_id)
    return RedirectResponse(
        url=f"{settings.admin_url_prefix}/fetch-review?done=1",
        status_code=303,
    )


@router.post("/fetch-review/{candidate_id}/decision")
async def decide_intake_candidate(
    candidate_id: int,
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    decision: str = Form(""),
    reason: str = Form(""),
    duplicate_of_candidate_id: str = Form(""),
    _csrf: None = Depends(verify_csrf),
):
    _require_queue_enabled()
    candidate = await _load_candidate_for_update(session, candidate_id)
    if candidate.source_key == "web3career.synthetic_local":
        raise HTTPException(status_code=403, detail="Synthetic fixtures are read-only in the review queue.")
    duplicate_id = None
    if duplicate_of_candidate_id.strip():
        if not duplicate_of_candidate_id.strip().isdecimal() or int(duplicate_of_candidate_id.strip()) <= 0:
            return await _render_queue(
                request, admin, session, error="Enter a valid duplicate target candidate ID.", status_code=400
            )
        duplicate_id = int(duplicate_of_candidate_id.strip())
    try:
        await record_candidate_outcome(
            session,
            candidate,
            admin=admin,
            decision=decision,
            reason=reason,
            duplicate_of_candidate_id=duplicate_id,
        )
        await session.commit()
    except IntakePolicyError as exc:
        await session.rollback()
        return await _render_queue(request, admin, session, error=str(exc), status_code=400)
    return RedirectResponse(
        url=f"{settings.admin_url_prefix}/fetch-review?done=1",
        status_code=303,
    )


# ----------------------------------------------------------------- fetching --
# The amount a person may ask for in one go. Above MAX_ITEMS_PER_RUN the
# staging layer would ask the provider for records it then refuses to keep,
# which spends our allowance for nothing.
FETCH_MIN = 1
FETCH_MAX = MAX_ITEMS_PER_RUN
FETCH_DEFAULT = 10
# Run-log rows reuse the moderation audit table with this subject id, which no
# candidate can have.
RUN_LOG_SUBJECT_ID = 0
RECENT_RUN_LIMIT = 5


async def _fetch_counts_today(session: AsyncSession) -> int:
    """How many fetches have already run today, from the run log itself."""
    since = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    events = (
        await session.execute(
            select(ModerationAuditEvent.id).where(
                ModerationAuditEvent.subject_type
                == ModerationSubjectType.OPPORTUNITY_INTAKE_CANDIDATE.value,
                ModerationAuditEvent.subject_id == RUN_LOG_SUBJECT_ID,
                ModerationAuditEvent.created_at >= since,
            )
        )
    ).scalars().all()
    return len(events)


async def _recent_fetch_runs(session: AsyncSession, limit: int = RECENT_RUN_LIMIT):
    return (
        await session.execute(
            select(ModerationAuditEvent)
            .where(
                ModerationAuditEvent.subject_type
                == ModerationSubjectType.OPPORTUNITY_INTAKE_CANDIDATE.value,
                ModerationAuditEvent.subject_id == RUN_LOG_SUBJECT_ID,
            )
            .order_by(
                ModerationAuditEvent.created_at.desc(), ModerationAuditEvent.id.desc()
            )
            .limit(limit)
        )
    ).scalars().all()


async def _log_fetch_run(
    session: AsyncSession,
    admin: AdminUser,
    *,
    status: str,
    reason: str,
    requested: int,
) -> None:
    """Write one run-log row.

    ModerationAuditEvent requires new_status and subject_text_snapshot as NOT
    NULL. Both get an honest, non-payload value here: a fetch has no previous
    status to compare against and stages no text in this row.
    """
    session.add(
        ModerationAuditEvent(
            subject_type=ModerationSubjectType.OPPORTUNITY_INTAKE_CANDIDATE.value,
            subject_id=RUN_LOG_SUBJECT_ID,
            previous_status=None,
            new_status=status,
            actor=admin.username,
            reason=f"requested={requested} {reason}"[:MAX_MODERATION_REASON_LENGTH],
            # No payload text is stored: a provider can change what a field
            # means, and the summary above already says what happened.
            subject_text_snapshot="web3career fetch run",
        )
    )
    await session.commit()


@router.post("/fetch-review/fetch")
async def fetch_web3career_now(
    request: Request,
    admin: AdminUser = Depends(current_admin),
    session: AsyncSession = Depends(get_session),
    _csrf: None = Depends(verify_csrf),
    amount: int = Form(FETCH_DEFAULT),
):
    """Fetch one page from Web3.Career and stage it for review.

    Nothing here publishes. The fetch is bounded by the provider's page limit,
    by the staging cap, and by the daily run cap stored on the source row.
    """
    _require_queue_enabled()

    if not (FETCH_MIN <= amount <= FETCH_MAX):
        return await _render_queue(
            request,
            admin,
            session,
            error=f"Choose between {FETCH_MIN} and {FETCH_MAX}. The provider page limit is "
            "higher, but Radar stages at most that many records per run.",
        )

    source = (
        await session.execute(
            select(OpportunityIntakeSource).where(
                OpportunityIntakeSource.source_key == WEB3CAREER_SOURCE_KEY
            )
        )
    ).scalars().first()

    # The daily cap was stored on the source row from the beginning and never
    # read by anything. A button makes that omission reachable, so enforce it.
    daily_cap = source.max_runs_per_day if source is not None else 4
    if await _fetch_counts_today(session) >= daily_cap:
        return await _render_queue(
            request,
            admin,
            session,
            error=f"Today's limit of {daily_cap} fetches has been reached. "
            "The limit is stored on the source row and exists to protect the "
            "provider's API allowance.",
        )

    try:
        report = await run_web3career_staging(limit=amount)
    except Web3CareerAuthError:
        # 401/403. The token was sent and refused. Never retried by the client.
        await _log_fetch_run(
            session, admin, status="auth_rejected", reason="token rejected", requested=amount
        )
        return await _render_queue(
            request,
            admin,
            session,
            error="Web3.Career rejected the token (HTTP 401/403). The value Radar "
            f"holds was sent and refused, so it is wrong, expired, or was not "
            "pasted whole.",
        )
    except Web3CareerConfigurationError as exc:
        # Raised for several reasons. Report which, rather than blaming the token.
        reason = str(exc)
        token_seen = _token_presence()
        if TOKEN_ENV_VAR not in reason:
            detail = f"Radar refused to send the request: {reason}"
        elif not token_seen:
            detail = (
                f"This process cannot see {TOKEN_ENV_VAR}. It is not in the "
                "environment that is serving this page, whatever other Railway "
                "services may hold it."
            )
        else:
            detail = (
                f"{TOKEN_ENV_VAR} is visible to this process but reads as blank "
                "after trimming. Check for a stray space or a quote."
            )
        await _log_fetch_run(
            session, admin, status="configuration", reason=detail[:120], requested=amount
        )
        return await _render_queue(
            request, admin, session, error=f"The fetch could not run. {detail}"
        )
    except Web3CareerTransportError:
        await _log_fetch_run(
            session, admin, status="transport", reason="transport failure", requested=amount
        )
        return await _render_queue(
            request,
            admin,
            session,
            error="Web3.Career could not be reached: the request failed at the "
            "network layer or timed out. The token is not implicated and nothing "
            "was staged.",
        )
    except Web3CareerClientError as exc:
        # Anything else the client raises. The text contains no token.
        await _log_fetch_run(
            session, admin, status="failed", reason=type(exc).__name__, requested=amount
        )
        return await _render_queue(
            request,
            admin,
            session,
            error=f"Web3.Career did not answer successfully ({type(exc).__name__}). "
            "Nothing was staged. The cause is in the server log.",
        )

    summary = (
        f"Fetched {report.fetched}: {report.staged} new, "
        f"{report.refreshed} already known, {report.rejected} rejected."
    )
    if report.source_created:
        summary += " The source permission row was created by this run."
    if report.rejected:
        # The reason, not the payload. Providers can change what a field means.
        summary += " A rejection usually means a record failed the field allowlist."

    await _log_fetch_run(
        session,
        admin,
        status="ok" if report.staged or report.refreshed else "no_new_items",
        reason=summary,
        requested=amount,
    )

    return RedirectResponse(
        url=f"{settings.admin_url_prefix}/fetch-review?fetched={report.fetched}&staged={report.staged}",
        status_code=303,
    )


def _token_presence() -> str:
    """Describe the token without revealing it.

    Length only. A prefix or a hash would still narrow the space an attacker
    has to search when combined with a leak elsewhere, and neither helps here:
    the question is simply whether this process can see a non-blank value.
    """
    raw = os.environ.get(TOKEN_ENV_VAR)
    if raw is None:
        return ""
    return f"present, {len(raw)} characters" if raw.strip() else ""
