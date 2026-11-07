"""Queue-claiming, single-source Grants.gov discovery worker.

The admin web process only creates/cancels requests; this isolated one-shot
worker atomically claims an unexpired request. It accepts an injected API
client for tests and has no scheduler or main-database URL fallback.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import hmac
import logging
import asyncio
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import load_only

from app.models.opportunity_discovery import (
    OpportunityDiscoveryCandidate,
    OpportunityDiscoveryCandidateEvent,
    OpportunityDiscoveryControl,
    OpportunityDiscoveryRun,
    OpportunityDiscoverySeenKey,
    OpportunityDiscoverySource,
)
from app.services.discovery.grants_gov_client import (
    GrantsGovAPIClient,
    GrantsGovAPIError,
    APIResponse,
)
from app.services.discovery.grants_gov_parser import (
    PARSER_VERSION,
    ParsedGrantsOpportunity,
    parse_grants_opportunity,
)


logger = logging.getLogger("radar.discovery.grants_gov")
MAX_PER_RUN = 20
MAX_PENDING = 20
DETAIL_DELAY_SECONDS = 0.20
ACTIVE_REVIEW_STATUSES = ("pending", "needs_re_review", "draft_needs_review")


@dataclass(frozen=True)
class WorkerRuntime:
    opportunity_discovery_enabled: bool
    discovery_database_url: str
    discovery_fingerprint_key: str
    discovery_contact_url: str


class KillSwitchActivated(RuntimeError):
    pass


class DiscoverySchemaError(RuntimeError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    """Normalize SQLite's naive timestamp values and PostgreSQL aware values."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def keyed_fingerprint(source_record_id: str, key: str) -> str:
    if len((key or "").strip()) < 32:
        raise ValueError("fingerprint_key_missing_or_short")
    message = f"grants-gov\n{source_record_id}".encode("utf-8")
    return hmac.new(key.encode("utf-8"), message, hashlib.sha256).hexdigest()


def _response_parts(response: APIResponse | dict[str, Any]) -> tuple[int, dict[str, Any]]:
    if isinstance(response, APIResponse):
        status_code, body = response.status_code, response.body
    elif isinstance(response, dict):
        status_code, body = int(response.get("status_code", 200)), response
    else:
        raise DiscoverySchemaError("invalid_api_response")
    if not isinstance(body, dict):
        raise DiscoverySchemaError("invalid_api_response")
    if str(body.get("errorcode")) != "0":
        raise GrantsGovAPIError("api_error", status_code=status_code)
    return status_code, body


def _unwrap_data(body: dict[str, Any], *, expected_key: str) -> dict[str, Any]:
    data = body.get("data")
    if not isinstance(data, dict) or expected_key not in data:
        raise DiscoverySchemaError("api_schema_mismatch")
    return data


def _initial_counters() -> dict[str, int]:
    return {
        "total_fetched": 0,
        "parseable": 0,
        "unique_parseable": 0,
        "explicit_non_us": 0,
        "individual_eligible": 0,
        "ambiguous_unknown": 0,
        "excluded_ineligible": 0,
        "not_posted": 0,
        "duplicate": 0,
        "changed": 0,
        "clearly_expired": 0,
        "expiry_unknown": 0,
        "deadline_timezone_unknown": 0,
        "admitted": 0,
        "queue_capacity_skipped": 0,
    }


def _record_machine_event(
    session: AsyncSession,
    *,
    candidate_id: int | None,
    run_id: int | None,
    event_type: str,
    previous_status: str | None = None,
    new_status: str | None = None,
    previous_hash: str | None = None,
    new_hash: str | None = None,
) -> None:
    session.add(
        OpportunityDiscoveryCandidateEvent(
            candidate_id=candidate_id,
            run_id=run_id,
            event_type=event_type,
            previous_status=previous_status,
            new_status=new_status,
            previous_hash=previous_hash,
            new_hash=new_hash,
            created_at=_now(),
        )
    )


def _assert_worker_gates(
    source: OpportunityDiscoverySource,
    control: OpportunityDiscoveryControl,
    runtime: WorkerRuntime,
) -> None:
    if not runtime.opportunity_discovery_enabled:
        raise KillSwitchActivated("environment_kill_switch")
    if not control.global_enabled:
        raise KillSwitchActivated("database_global_kill_switch")
    if not source.enabled:
        raise KillSwitchActivated("source_switch_off")
    if not source.terms_reviewed_at:
        raise KillSwitchActivated("terms_not_reviewed")
    if not control.privacy_notice_confirmed:
        raise KillSwitchActivated("privacy_notice_not_confirmed")
    if not control.retention_policy_confirmed:
        raise KillSwitchActivated("retention_policy_not_confirmed")
    if not control.audience_gate_confirmed:
        raise KillSwitchActivated("audience_gate_not_confirmed")
    if len(runtime.discovery_fingerprint_key.strip()) < 32:
        raise KillSwitchActivated("fingerprint_key_missing")
    if not runtime.discovery_contact_url.strip():
        raise KillSwitchActivated("contact_url_missing")


async def _get_run_and_gate(
    session: AsyncSession,
    run_id: int,
    runtime: WorkerRuntime,
    *,
    check_gates: bool = True,
) -> tuple[OpportunityDiscoveryRun, OpportunityDiscoverySource, OpportunityDiscoveryControl]:
    run = (
        await session.execute(
            select(OpportunityDiscoveryRun)
            .options(
                load_only(
                    OpportunityDiscoveryRun.id,
                    OpportunityDiscoveryRun.source_id,
                    OpportunityDiscoveryRun.status,
                    OpportunityDiscoveryRun.requested_at,
                    OpportunityDiscoveryRun.expires_at,
                    OpportunityDiscoveryRun.started_at,
                    OpportunityDiscoveryRun.finished_at,
                    OpportunityDiscoveryRun.cursor_before,
                    OpportunityDiscoveryRun.cursor_after,
                    OpportunityDiscoveryRun.requested_limit,
                    OpportunityDiscoveryRun.audience_review_override,
                    OpportunityDiscoveryRun.parser_version,
                    OpportunityDiscoveryRun.http_status,
                    OpportunityDiscoveryRun.error_code,
                    OpportunityDiscoveryRun.failure_streak,
                    OpportunityDiscoveryRun.counters,
                    raiseload=True,
                )
            )
            .where(OpportunityDiscoveryRun.id == run_id)
        )
    ).scalars().first()
    if not run:
        raise DiscoverySchemaError("run_not_found")
    source = await session.get(
        OpportunityDiscoverySource,
        run.source_id,
        options=[
            load_only(
                OpportunityDiscoverySource.id,
                OpportunityDiscoverySource.enabled,
                OpportunityDiscoverySource.terms_reviewed_at,
                raiseload=True,
            )
        ],
    )
    control = await session.get(
        OpportunityDiscoveryControl,
        1,
        options=[
            load_only(
                OpportunityDiscoveryControl.id,
                OpportunityDiscoveryControl.global_enabled,
                OpportunityDiscoveryControl.privacy_notice_confirmed,
                OpportunityDiscoveryControl.retention_policy_confirmed,
                OpportunityDiscoveryControl.audience_gate_confirmed,
                OpportunityDiscoveryControl.min_explicit_non_us_share,
                raiseload=True,
            )
        ],
    )
    if not source or not control:
        raise DiscoverySchemaError("discovery_configuration_missing")
    if check_gates:
        _assert_worker_gates(source, control, runtime)
    return run, source, control


async def _queue_count(session: AsyncSession, source_id: int) -> int:
    result = await session.execute(
        select(func.count(OpportunityDiscoveryCandidate.id)).where(
            OpportunityDiscoveryCandidate.source_id == source_id,
            OpportunityDiscoveryCandidate.status.in_(ACTIVE_REVIEW_STATUSES),
        )
    )
    return int(result.scalar_one())


async def _mark_run_terminal(
    session_factory: async_sessionmaker[AsyncSession],
    run_id: int,
    *,
    status: str,
    error_code: str | None = None,
    http_status: int | None = None,
    failure_streak: int | None = None,
    counters: dict[str, int] | None = None,
) -> str | None:
    """Finish only the claimed run row; never overwrite a cancelled/expired request."""
    values: dict[str, Any] = {
        "status": status,
        "error_code": error_code,
        "http_status": http_status,
        "finished_at": _now(),
    }
    if failure_streak is not None:
        values["failure_streak"] = failure_streak
    if counters is not None:
        values["counters"] = counters

    async with session_factory() as session:
        result = await session.execute(
            update(OpportunityDiscoveryRun)
            .where(
                OpportunityDiscoveryRun.id == run_id,
                OpportunityDiscoveryRun.status == "running",
            )
            .values(**values)
            .returning(OpportunityDiscoveryRun.id)
        )
        if result.scalar_one_or_none() is None:
            await session.rollback()
            return None
        _record_machine_event(
            session,
            candidate_id=None,
            run_id=run_id,
            event_type=f"run_{status}",
            previous_status="running",
            new_status=status,
        )
        await session.commit()
        return status


async def _close_queued_request(
    session: AsyncSession,
    run_id: int,
    *,
    status: str,
    error_code: str,
    event_type: str,
    failure_streak: int | None = None,
) -> bool:
    """Atomically close only this still-queued request and audit the transition."""
    values: dict[str, Any] = {
        "status": status,
        "error_code": error_code,
        "finished_at": _now(),
    }
    if failure_streak is not None:
        values["failure_streak"] = failure_streak
    result = await session.execute(
        update(OpportunityDiscoveryRun)
        .where(
            OpportunityDiscoveryRun.id == run_id,
            OpportunityDiscoveryRun.status == "queued",
        )
        .values(**values)
        .returning(OpportunityDiscoveryRun.id)
    )
    if result.scalar_one_or_none() is None:
        return False
    _record_machine_event(
        session,
        candidate_id=None,
        run_id=run_id,
        event_type=event_type,
        previous_status="queued",
        new_status=status,
    )
    await session.commit()
    return True


async def _switches_still_on(
    session_factory: async_sessionmaker[AsyncSession],
    run_id: int,
    runtime: WorkerRuntime,
) -> bool:
    if not runtime.opportunity_discovery_enabled:
        return False
    async with session_factory() as session:
        run = (
            await session.execute(
                select(OpportunityDiscoveryRun)
                .options(
                    load_only(
                        OpportunityDiscoveryRun.id,
                        OpportunityDiscoveryRun.source_id,
                        OpportunityDiscoveryRun.status,
                        raiseload=True,
                    )
                )
                .where(OpportunityDiscoveryRun.id == run_id)
            )
        ).scalars().first()
        if not run or run.status != "running":
            return False
        source = await session.get(
            OpportunityDiscoverySource,
            run.source_id,
            options=[
                load_only(
                    OpportunityDiscoverySource.id,
                    OpportunityDiscoverySource.enabled,
                    OpportunityDiscoverySource.terms_reviewed_at,
                    raiseload=True,
                )
            ],
        )
        control = await session.get(
            OpportunityDiscoveryControl,
            1,
            options=[
                load_only(
                    OpportunityDiscoveryControl.id,
                    OpportunityDiscoveryControl.global_enabled,
                    OpportunityDiscoveryControl.privacy_notice_confirmed,
                    OpportunityDiscoveryControl.retention_policy_confirmed,
                    OpportunityDiscoveryControl.audience_gate_confirmed,
                    OpportunityDiscoveryControl.min_explicit_non_us_share,
                    raiseload=True,
                )
            ],
        )
        return bool(
            source
            and control
            and source.enabled
            and source.terms_reviewed_at
            and control.global_enabled
            and control.privacy_notice_confirmed
            and control.retention_policy_confirmed
            and control.audience_gate_confirmed
        )


async def _run_failure_streak(
    session_factory: async_sessionmaker[AsyncSession],
    run_id: int,
) -> int:
    """Read only the current request's server-snapshotted prior streak."""
    async with session_factory() as session:
        run = (
            await session.execute(
                select(OpportunityDiscoveryRun)
                .options(
                    load_only(
                        OpportunityDiscoveryRun.id,
                        OpportunityDiscoveryRun.failure_streak,
                        raiseload=True,
                    )
                )
                .where(OpportunityDiscoveryRun.id == run_id)
            )
        ).scalars().first()
        return int(run.failure_streak) if run else 0


def _detail_data(response: APIResponse | dict[str, Any]) -> tuple[int, dict[str, Any]]:
    status_code, body = _response_parts(response)
    data = body.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("synopsis"), dict):
        raise DiscoverySchemaError("api_schema_mismatch")
    return status_code, data


def _search_data(response: APIResponse | dict[str, Any]) -> tuple[int, dict[str, Any], list[dict[str, Any]], int]:
    status_code, body = _response_parts(response)
    data = body.get("data")
    if not isinstance(data, dict):
        raise DiscoverySchemaError("api_schema_mismatch")
    hits = data.get("oppHits")
    hit_count = data.get("hitCount")
    if (
        not isinstance(hits, list)
        or not isinstance(hit_count, int)
        or hit_count < 0
        or any(not isinstance(hit, dict) for hit in hits)
    ):
        raise DiscoverySchemaError("api_schema_mismatch")
    if len(hits) > MAX_PER_RUN:
        raise DiscoverySchemaError("api_row_cap_exceeded")
    return status_code, data, hits, hit_count


async def run_grants_gov_once(
    run_id: int,
    session_factory: async_sessionmaker[AsyncSession],
    *,
    api_client: Any | None = None,
    runtime: WorkerRuntime,
) -> str | None:
    """Atomically claim one queued request, execute at most one run, then exit."""
    active_runtime = runtime
    counters = _initial_counters()
    claimed = False

    try:
        async with session_factory() as session:
            run, source, control = await _get_run_and_gate(
                session, run_id, active_runtime, check_gates=False
            )
            if run.status != "queued":
                return None
            now = _now()
            if _as_utc(run.expires_at) <= now:
                closed = await _close_queued_request(
                    session,
                    run_id,
                    status="expired",
                    error_code="request_expired_worker",
                    event_type="run_expired",
                )
                return "expired" if closed else None

            # Check all startup gates before claiming. A blocked request remains
            # queued and can be cancelled or retried after an admin resolves it.
            _assert_worker_gates(source, control, active_runtime)
            if run.requested_limit < 1 or run.requested_limit > MAX_PER_RUN:
                closed = await _close_queued_request(
                    session,
                    run_id,
                    status="cancelled",
                    error_code="invalid_run_limit",
                    event_type="run_request_blocked",
                )
                return "cancelled" if closed else None

            pending = await _queue_count(session, source.id)
            if pending >= MAX_PENDING:
                closed = await _close_queued_request(
                    session,
                    run_id,
                    status="cancelled",
                    error_code="review_queue_full",
                    event_type="run_request_blocked",
                )
                return "cancelled" if closed else None
            requested_limit = min(
                run.requested_limit,
                MAX_PER_RUN,
                MAX_PENDING - pending,
            )
            if requested_limit < 1:
                closed = await _close_queued_request(
                    session,
                    run_id,
                    status="cancelled",
                    error_code="review_queue_full",
                    event_type="run_request_blocked",
                )
                return "cancelled" if closed else None

            failure_streak = int(run.failure_streak)
            seen_total = int(
                (await session.execute(
                    select(func.count(OpportunityDiscoverySeenKey.id)).where(
                        OpportunityDiscoverySeenKey.source_id == source.id
                    )
                )).scalar_one()
            )
            explicit_total = int(
                (await session.execute(
                    select(func.count(OpportunityDiscoverySeenKey.id)).where(
                        OpportunityDiscoverySeenKey.source_id == source.id,
                        OpportunityDiscoverySeenKey.is_explicit_non_us.is_(True),
                    )
                )).scalar_one()
            )
            if (
                seen_total >= MAX_PER_RUN
                and seen_total > 0
                and explicit_total / seen_total < control.min_explicit_non_us_share
                and not run.audience_review_override
            ):
                closed = await _close_queued_request(
                    session,
                    run_id,
                    status="cancelled",
                    error_code="audience_gate_below_threshold",
                    event_type="run_audience_gate_blocked",
                    failure_streak=failure_streak,
                )
                return "cancelled" if closed else None
            if failure_streak >= 3:
                closed = await _close_queued_request(
                    session,
                    run_id,
                    status="failed",
                    error_code="repeated_source_failures",
                    event_type="run_circuit_open",
                    failure_streak=failure_streak,
                )
                return "failed" if closed else None

            counters["effective_limit"] = requested_limit
            claimed_at = _now()
            claim = await session.execute(
                update(OpportunityDiscoveryRun)
                .where(
                    OpportunityDiscoveryRun.id == run_id,
                    OpportunityDiscoveryRun.status == "queued",
                    OpportunityDiscoveryRun.expires_at > claimed_at,
                )
                .values(
                    status="running",
                    started_at=claimed_at,
                    parser_version=PARSER_VERSION,
                    counters=counters,
                )
                .execution_options(synchronize_session=False)
                .returning(
                    OpportunityDiscoveryRun.id,
                    OpportunityDiscoveryRun.source_id,
                    OpportunityDiscoveryRun.cursor_before,
                )
            )
            claimed_row = claim.first()
            if claimed_row is None:
                await session.rollback()
                return None
            _record_machine_event(
                session,
                candidate_id=None,
                run_id=run_id,
                event_type="run_claimed",
                previous_status="queued",
                new_status="running",
            )
            await session.commit()
            claimed = True
            source_id = int(claimed_row.source_id)
            cursor_before = int(claimed_row.cursor_before)

        client = api_client or GrantsGovAPIClient(active_runtime.discovery_contact_url)
        if not await _switches_still_on(session_factory, run_id, active_runtime):
            raise KillSwitchActivated("kill_switch_activated")

        search_response = await client.search(
            start_record_num=cursor_before,
            rows=requested_limit,
        )
        search_status, search_data, hits, hit_count = _search_data(search_response)
        if len(hits) > requested_limit:
            raise DiscoverySchemaError("api_row_cap_exceeded")
        counters["total_fetched"] = len(hits)
        if hit_count > 0 and not hits:
            if cursor_before >= hit_count:
                if not await _switches_still_on(session_factory, run_id, active_runtime):
                    raise KillSwitchActivated("kill_switch_activated")
                # The open feed shrank since the previous page; wrap to the
                # first page rather than misclassifying a valid end-of-feed as
                # a schema/zero-parse incident.
                return await _complete_valid_empty_run(
                    run_id,
                    source_id,
                    hit_count,
                    0,
                    search_status,
                    counters,
                    session_factory,
                )
            raise DiscoverySchemaError("zero_parse_from_nonempty_feed")
        if not hits and hit_count == 0:
            if not await _switches_still_on(session_factory, run_id, active_runtime):
                raise KillSwitchActivated("kill_switch_activated")
            return await _complete_valid_empty_run(
                run_id,
                source_id,
                hit_count,
                cursor_before,
                search_status,
                counters,
                session_factory,
            )

        parsed_rows: list[ParsedGrantsOpportunity] = []
        for index, hit in enumerate(hits):
            if not await _switches_still_on(session_factory, run_id, active_runtime):
                raise KillSwitchActivated("kill_switch_activated")
            record_id = str(hit.get("id", "")).strip()
            if not record_id.isdigit() or len(record_id) > 20:
                raise DiscoverySchemaError("invalid_source_record_id")
            if index:
                # Sequential, low-concurrency requests; the API guide does not
                # publish a numeric per-minute quota for these public methods.
                await asyncio.sleep(DETAIL_DELAY_SECONDS)
            detail_response = await client.fetch_opportunity(record_id)
            _detail_status, detail_data = _detail_data(detail_response)
            parsed = parse_grants_opportunity(hit, detail_data)
            parsed_rows.append(parsed)
            counters["parseable"] += 1
            if parsed.source_status and parsed.source_status.lower() != "posted":
                counters["not_posted"] += 1
            if parsed.deadline_text and parsed.deadline_timezone is None:
                counters["deadline_timezone_unknown"] += 1
                counters["expiry_unknown"] += 1
        if hits and counters["parseable"] == 0:
            raise DiscoverySchemaError("zero_parse_from_nonempty_feed")

        if not await _switches_still_on(session_factory, run_id, active_runtime):
            raise KillSwitchActivated("kill_switch_activated")

        async with session_factory() as session:
            run, source, control = await _get_run_and_gate(session, run_id, active_runtime)
            if run.status != "running":
                raise KillSwitchActivated("run_no_longer_running")
            pending = await _queue_count(session, source.id)
            remaining_slots = max(0, MAX_PENDING - pending)
            now = _now()
            fingerprints: dict[str, str] = {
                row.source_record_id: keyed_fingerprint(
                    row.source_record_id, active_runtime.discovery_fingerprint_key
                )
                for row in parsed_rows
            }
            for row in parsed_rows:
                fingerprint = fingerprints[row.source_record_id]
                candidate = (
                    await session.execute(
                        select(OpportunityDiscoveryCandidate)
                        .options(
                            load_only(
                                OpportunityDiscoveryCandidate.id,
                                OpportunityDiscoveryCandidate.source_id,
                                OpportunityDiscoveryCandidate.fingerprint,
                                OpportunityDiscoveryCandidate.status,
                                OpportunityDiscoveryCandidate.content_hash,
                                OpportunityDiscoveryCandidate.source_status,
                                raiseload=True,
                            )
                        )
                        .where(
                            OpportunityDiscoveryCandidate.source_id == source.id,
                            OpportunityDiscoveryCandidate.fingerprint == fingerprint,
                        )
                        .with_for_update()
                    )
                ).scalars().first()
                source_status = (row.source_status or "").strip().lower()

                # Count every distinct parseable record fetched (posted, closed,
                # and archived) before eligibility filtering. Only posted records
                # can enter or update the review queue below.
                seen = (
                    await session.execute(
                        select(OpportunityDiscoverySeenKey).where(
                            OpportunityDiscoverySeenKey.source_id == source.id,
                            OpportunityDiscoverySeenKey.fingerprint == fingerprint,
                        )
                    )
                ).scalars().first()
                is_unique = seen is None
                if seen is None:
                    seen = OpportunityDiscoverySeenKey(
                        source_id=source.id,
                        last_run_id=run.id,
                        fingerprint=fingerprint,
                        is_explicit_non_us=row.is_explicit_non_us,
                        is_individual_eligible=row.is_individual_eligible,
                        is_ambiguous=row.is_ambiguous,
                        first_seen_at=now,
                        last_seen_at=now,
                    )
                    session.add(seen)
                    counters["unique_parseable"] += 1
                    if row.is_explicit_non_us:
                        counters["explicit_non_us"] += 1
                    if row.is_individual_eligible:
                        counters["individual_eligible"] += 1
                    if row.is_ambiguous:
                        counters["ambiguous_unknown"] += 1
                else:
                    counters["duplicate"] += 1
                    seen.last_run_id = run.id
                    seen.last_seen_at = now
                    seen.is_explicit_non_us = row.is_explicit_non_us
                    seen.is_individual_eligible = row.is_individual_eligible
                    seen.is_ambiguous = row.is_ambiguous
                    session.add(seen)

                if source_status != "posted":
                    if candidate is None:
                        continue
                    previous_status = candidate.status
                    previous_hash = candidate.content_hash
                    if previous_status in {"rejected", "archived"}:
                        candidate.last_checked_at = now
                        candidate.last_run_id = run.id
                        session.add(candidate)
                        continue
                    if previous_hash == row.content_hash and candidate.source_status == row.source_status:
                        candidate.last_checked_at = now
                        candidate.last_run_id = run.id
                        session.add(candidate)
                        continue
                    _apply_parsed_candidate(candidate, row, run.id, fingerprint, now)
                    counters["changed"] += 1
                    if previous_status == "listed":
                        candidate.status = "needs_re_review"
                    elif previous_status in {"draft_created", "draft_needs_review"}:
                        candidate.status = "draft_needs_review"
                    elif previous_status in {"pending", "needs_re_review"}:
                        candidate.status = "rejected" if previous_status == "pending" else "needs_re_review"
                        if previous_status == "pending":
                            candidate.review_reason_code = "source_no_longer_posted"
                            candidate.reviewed_at = now
                            candidate.reviewed_by = "collector"
                            _scrub_candidate_content(candidate)
                    session.add(candidate)
                    _record_machine_event(
                        session,
                        candidate_id=candidate.id,
                        run_id=run.id,
                        event_type="source_status_or_content_changed",
                        previous_status=previous_status,
                        new_status=candidate.status,
                        previous_hash=previous_hash,
                        new_hash=row.content_hash,
                    )
                    continue

                if not row.is_eligible_for_review:
                    if not row.is_ambiguous and is_unique:
                        counters["excluded_ineligible"] += 1
                    if candidate is not None and candidate.status == "pending":
                        previous = candidate.status
                        previous_hash = candidate.content_hash
                        candidate.status = "rejected"
                        candidate.review_reason_code = "eligibility_changed"
                        candidate.reviewed_at = now
                        candidate.reviewed_by = "collector"
                        _scrub_candidate_content(candidate)
                        session.add(candidate)
                        _record_machine_event(
                            session,
                            candidate_id=candidate.id,
                            run_id=run.id,
                            event_type="eligibility_filter_removed",
                            previous_status=previous,
                            new_status=candidate.status,
                            previous_hash=previous_hash,
                            new_hash=row.content_hash,
                        )
                    elif candidate is not None and candidate.status in {
                        "listed", "draft_created", "needs_re_review", "draft_needs_review"
                    }:
                        previous = candidate.status
                        previous_hash = candidate.content_hash
                        _apply_parsed_candidate(candidate, row, run.id, fingerprint, now)
                        if previous == "listed":
                            candidate.status = "needs_re_review"
                        elif previous == "draft_created":
                            candidate.status = "draft_needs_review"
                        else:
                            candidate.status = previous
                        session.add(candidate)
                        _record_machine_event(
                            session,
                            candidate_id=candidate.id,
                            run_id=run.id,
                            event_type="eligibility_changed",
                            previous_status=previous,
                            new_status=candidate.status,
                            previous_hash=previous_hash,
                            new_hash=row.content_hash,
                        )
                    continue

                if candidate is not None:
                    previous_hash = candidate.content_hash
                    previous_status = candidate.status
                    if previous_hash == row.content_hash:
                        candidate.last_checked_at = now
                        candidate.last_run_id = run.id
                        session.add(candidate)
                        continue
                    counters["changed"] += 1
                    if candidate.status in {"rejected", "archived"}:
                        # A new source revision never silently reopens a human
                        # rejection/archive. Keep only the keyed record marker.
                        candidate.last_checked_at = now
                        candidate.last_run_id = run.id
                        session.add(candidate)
                        continue
                    _apply_parsed_candidate(candidate, row, run.id, fingerprint, now)
                    if previous_status == "listed":
                        candidate.status = "needs_re_review"
                    elif previous_status == "draft_created":
                        candidate.status = "draft_needs_review"
                    else:
                        candidate.status = previous_status
                    session.add(candidate)
                    _record_machine_event(
                        session,
                        candidate_id=candidate.id,
                        run_id=run.id,
                        event_type="source_content_changed",
                        previous_status=previous_status,
                        new_status=candidate.status,
                        previous_hash=previous_hash,
                        new_hash=row.content_hash,
                    )
                    continue

                if remaining_slots <= 0:
                    counters["queue_capacity_skipped"] += 1
                    continue
                candidate = OpportunityDiscoveryCandidate(
                    source_id=source.id,
                    last_run_id=run.id,
                    source_record_id=row.source_record_id,
                    opportunity_number=row.opportunity_number,
                    fingerprint=fingerprint,
                    content_hash=row.content_hash,
                    title=row.title,
                    agency_name=row.agency_name,
                    agency_code=row.agency_code,
                    source_url=row.source_url,
                    destination_url=row.destination_url,
                    destination_host=row.destination_host,
                    effective_host=row.effective_host,
                    eligibility_text=row.eligibility_text,
                    applicant_types=row.applicant_types,
                    is_explicit_non_us=row.is_explicit_non_us,
                    is_individual_eligible=row.is_individual_eligible,
                    eligibility_route=row.eligibility_route,
                    deadline_text=row.deadline_text,
                    deadline_timezone=row.deadline_timezone,
                    deadline_utc=row.deadline_utc,
                    source_updated_text=row.source_updated_text,
                    source_status=row.source_status,
                    status="pending",
                    first_seen_at=now,
                    last_checked_at=now,
                )
                session.add(candidate)
                await session.flush()
                _record_machine_event(
                    session,
                    candidate_id=candidate.id,
                    run_id=run.id,
                    event_type="candidate_queued",
                    previous_status=None,
                    new_status="pending",
                    previous_hash=None,
                    new_hash=row.content_hash,
                )
                remaining_slots -= 1
                counters["admitted"] += 1

            # Refresh the switches in the same transaction/session. This avoids
            # cross-session transaction interference (notably with SQLite QA)
            # and prevents writes after an admin turned a switch off in flight.
            await session.refresh(
                control,
                attribute_names=[
                    "global_enabled",
                    "privacy_notice_confirmed",
                    "retention_policy_confirmed",
                    "audience_gate_confirmed",
                ],
            )
            await session.refresh(source, attribute_names=["enabled", "terms_reviewed_at"])
            if (
                not active_runtime.opportunity_discovery_enabled
                or not control.global_enabled
                or not control.privacy_notice_confirmed
                or not control.retention_policy_confirmed
                or not control.audience_gate_confirmed
                or not source.enabled
                or not source.terms_reviewed_at
            ):
                await session.rollback()
                raise KillSwitchActivated("kill_switch_activated_before_commit")

            # The cumulative audience check is enforced on the next run after a
            # minimum sample of 20 unique parseable records. The initial sample
            # is allowed only after the administrator confirms the gate.
            seen_total = int(
                (await session.execute(
                    select(func.count(OpportunityDiscoverySeenKey.id)).where(
                        OpportunityDiscoverySeenKey.source_id == source.id
                    )
                )).scalar_one()
            )
            explicit_total = int(
                (await session.execute(
                    select(func.count(OpportunityDiscoverySeenKey.id)).where(
                        OpportunityDiscoverySeenKey.source_id == source.id,
                        OpportunityDiscoverySeenKey.is_explicit_non_us.is_(True),
                    )
                )).scalar_one()
            )
            share = (explicit_total / seen_total) if seen_total else 0.0
            counters["cumulative_unique_parseable"] = seen_total
            counters["cumulative_explicit_non_us"] = explicit_total
            counters["cumulative_explicit_non_us_share_pct"] = round(share * 100, 2)

            run.status = "completed"
            run.http_status = search_status
            run.error_code = None
            run.finished_at = now
            next_cursor = cursor_before + len(hits)
            run.cursor_after = 0 if hit_count <= 0 or next_cursor >= hit_count else next_cursor
            run.failure_streak = 0
            run.counters = counters
            session.add(run)
            _record_machine_event(
                session,
                candidate_id=None,
                run_id=run.id,
                event_type="run_completed",
                previous_status="running",
                new_status="completed",
            )
            await session.commit()
            return "completed"

    except KillSwitchActivated as exc:
        if not claimed:
            return "blocked"
        status = await _mark_run_terminal(
            session_factory,
            run_id,
            status="cancelled",
            error_code=str(exc),
            counters=counters,
        )
        return status or "cancelled"
    except (GrantsGovAPIError, DiscoverySchemaError) as exc:
        code = getattr(exc, "code", str(exc))
        if not claimed:
            logger.warning("Discovery request %s was not claimable (%s)", run_id, code[:40])
            return "not_claimable"
        http_status = getattr(exc, "status_code", None)
        try:
            prior_streak = await _run_failure_streak(session_factory, run_id)
        except Exception:
            prior_streak = 0
        failure_streak = prior_streak + 1
        if isinstance(exc, DiscoverySchemaError):
            failure_streak = max(failure_streak, 3)
        status = await _mark_run_terminal(
            session_factory,
            run_id,
            status="failed",
            error_code=code[:40],
            http_status=http_status,
            failure_streak=failure_streak,
            counters=counters,
        )
        logger.warning("Grants.gov discovery run %s stopped: %s", run_id, code)
        return status or "not_claimable"
    except Exception as exc:
        # Do not log exception messages or response bodies; type names are enough
        # to diagnose the isolated worker without leaking API or source content.
        if not claimed:
            logger.warning(
                "Discovery request %s was not claimed (%s)",
                run_id,
                type(exc).__name__,
            )
            return "not_claimable"
        try:
            prior_streak = await _run_failure_streak(session_factory, run_id)
        except Exception:
            prior_streak = 0
        failure_streak = prior_streak + 1
        status = await _mark_run_terminal(
            session_factory,
            run_id,
            status="failed",
            error_code=f"internal_{type(exc).__name__}"[:40],
            failure_streak=failure_streak,
            counters=counters,
        )
        logger.exception("Grants.gov discovery run %s failed internally (%s)", run_id, type(exc).__name__)
        return status or "not_claimable"


async def _complete_valid_empty_run(
    run_id: int,
    source_id: int,
    hit_count: int,
    cursor_before: int,
    http_status: int,
    counters: dict[str, int],
    session_factory: async_sessionmaker[AsyncSession],
) -> str:
    async with session_factory() as session:
        total = int(
            (await session.execute(
                select(func.count(OpportunityDiscoverySeenKey.id)).where(
                    OpportunityDiscoverySeenKey.source_id == source_id
                )
            )).scalar_one()
        )
        explicit = int(
            (await session.execute(
                select(func.count(OpportunityDiscoverySeenKey.id)).where(
                    OpportunityDiscoverySeenKey.source_id == source_id,
                    OpportunityDiscoverySeenKey.is_explicit_non_us.is_(True),
                )
            )).scalar_one()
        )
        counters["cumulative_unique_parseable"] = total
        counters["cumulative_explicit_non_us"] = explicit
        counters["cumulative_explicit_non_us_share_pct"] = round(
            (explicit / total * 100) if total else 0.0, 2
        )
        result = await session.execute(
            update(OpportunityDiscoveryRun)
            .where(
                OpportunityDiscoveryRun.id == run_id,
                OpportunityDiscoveryRun.status == "running",
            )
            .values(
                status="completed",
                error_code=None,
                http_status=http_status,
                finished_at=_now(),
                cursor_after=0 if hit_count <= 0 else cursor_before,
                failure_streak=0,
                counters=counters,
            )
            .returning(OpportunityDiscoveryRun.id)
        )
        if result.scalar_one_or_none() is None:
            await session.rollback()
            return "not_claimable"
        _record_machine_event(
            session,
            candidate_id=None,
            run_id=run_id,
            event_type="run_completed_empty",
            previous_status="running",
            new_status="completed",
        )
        await session.commit()
        return "completed"


def _apply_parsed_candidate(
    candidate: OpportunityDiscoveryCandidate,
    row: ParsedGrantsOpportunity,
    run_id: int,
    fingerprint: str,
    now: datetime,
) -> None:
    candidate.last_run_id = run_id
    candidate.source_record_id = row.source_record_id
    candidate.opportunity_number = row.opportunity_number
    candidate.fingerprint = fingerprint
    candidate.content_hash = row.content_hash
    candidate.title = row.title
    candidate.agency_name = row.agency_name
    candidate.agency_code = row.agency_code
    candidate.source_url = row.source_url
    candidate.destination_url = row.destination_url
    candidate.destination_host = row.destination_host
    candidate.effective_host = row.effective_host
    candidate.eligibility_text = row.eligibility_text
    candidate.applicant_types = row.applicant_types
    candidate.is_explicit_non_us = row.is_explicit_non_us
    candidate.is_individual_eligible = row.is_individual_eligible
    candidate.eligibility_route = row.eligibility_route
    candidate.deadline_text = row.deadline_text
    candidate.deadline_timezone = row.deadline_timezone
    candidate.deadline_utc = row.deadline_utc
    candidate.source_updated_text = row.source_updated_text
    candidate.source_status = row.source_status
    candidate.last_checked_at = now


def _scrub_candidate_content(candidate: OpportunityDiscoveryCandidate) -> None:
    """Keep only keyed review/audit metadata after an explicit/system rejection."""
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



