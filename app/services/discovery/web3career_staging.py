"""Stage normalized Web3.Career records into the human review queue.

The pieces already exist and this module deliberately adds no policy of its own:

* transport and limits          app/services/discovery/web3career_client.py
* parsing and normalization     app/services/discovery/web3career_adapter.py
* the queue, permissions, audit app/services/opportunity_intake.py

So this is only the join: fetch, hand each normalized record to
`stage_fetched_candidate`, and report what happened. Nothing is published: the
intake engine writes an unverified draft Opportunity per record with
`public_approved_at` unset, and `public_opportunity_clause` keeps every such draft
out of the public listing until an administrator approves it in the review queue.
A candidate a human has already decided is never edited here.

Permissions are not widened here. `ensure_source` creates the one permission row
this source needs, and only if it does not already exist; an existing row is never
silently re-enabled or rewritten, because that is a human decision.
"""
from __future__ import annotations

import asyncio

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.opportunity_intake_source import OpportunityIntakeSource
from app.models.types import utcnow
from app.services.discovery.web3career_adapter import WEB3_CAREER_SOURCE_KEY
from app.services.discovery.web3career_client import (
    DEFAULT_LIMIT,
    Web3CareerClient,
)
from app.services.opportunity_intake import (
    FetchedOpportunityInput,
    IntakePolicyError,
    TERMINAL_REVIEW_STATES,
    stage_fetched_candidate,
)

SOURCE_KEY = WEB3_CAREER_SOURCE_KEY
SOURCE_NAME = "Web3.Career (Jobs API)"
# Written permission, as required before any staging. Kept short and factual: the
# terms were accepted when the token was issued.
PERMISSION_REFERENCE = (
    "Web3.Career API terms of usage (accepted at token issue, 7 Nov 2026): listings may be "
    "displayed with a link back; apply_url must be followed and never modified or given extra params."
)
TERMS_REVIEWED_BY = "Radar admin"

# Only fields the adapter actually produces. A tighter allowlist than the queue
# supports is intentional: nothing outside this set can be staged for this source.
ALLOWED_FIELDS: list[str] = sorted(
    {
        "category_id",
        "deadline_text",
        "description",
        "destination_url",
        "eligibility_scope",
        "eligibility_text",
        "requirements",
        "source_record_id",
        "source_status",
        "source_status_state",
        "source_url",
        "title",
    }
)

MAX_ITEMS_PER_RUN = 20
MAX_RUNS_PER_DAY = 4


@dataclass
class StageReport:
    """What one staging run did. Contains no payload text, only counts and codes."""

    fetched: int = 0
    staged: int = 0
    refreshed: int = 0
    terminal_kept: int = 0
    rejected: int = 0
    dry_run: bool = False
    rejections: list[tuple[str, str]] = field(default_factory=list)
    source_created: bool = False

    @property
    def considered(self) -> int:
        return self.staged + self.refreshed + self.terminal_kept + self.rejected

    def lines(self) -> list[str]:
        mode = "dry run (nothing written)" if self.dry_run else "staged"
        out = [
            f"{mode}: fetched {self.fetched}, new {self.staged}, refreshed {self.refreshed}, "
            f"terminal-kept {self.terminal_kept}, rejected {self.rejected}"
        ]
        if self.source_created:
            out.append(f"created the permission row for {SOURCE_KEY} (enabled, terms reviewed now)")
        for title, reason in self.rejections:
            out.append(f"  rejected: {title[:70]} — {reason}")
        return out


async def ensure_source(
    session: AsyncSession, *, now: datetime | None = None
) -> tuple[OpportunityIntakeSource, bool]:
    """Return the source row, creating it once if absent.

    Returns (source, created). An existing row is returned untouched, whatever its
    switch state: re-enabling a source someone turned off is not this module's job.
    """
    existing = (
        await session.execute(
            select(OpportunityIntakeSource).where(OpportunityIntakeSource.source_key == SOURCE_KEY)
        )
    ).scalars().first()
    if existing is not None:
        return existing, False

    current = now or utcnow()
    source = OpportunityIntakeSource(
        source_key=SOURCE_KEY,
        name=SOURCE_NAME,
        enabled=True,
        permission_reference=PERMISSION_REFERENCE,
        terms_reviewed_at=current,
        terms_reviewed_by=TERMS_REVIEWED_BY,
        allowed_fields=list(ALLOWED_FIELDS),
        max_items_per_run=MAX_ITEMS_PER_RUN,
        max_runs_per_day=MAX_RUNS_PER_DAY,
    )
    session.add(source)
    await session.flush()
    return source, True


async def stage_records(
    session: AsyncSession,
    records: list[FetchedOpportunityInput],
    *,
    now: datetime | None = None,
    item_limit: int | None = None,
    report: StageReport | None = None,
) -> StageReport:
    """Stage normalized records; the caller owns the transaction and the commit."""
    current = now or utcnow()
    outcome = report or StageReport()
    outcome.fetched = len(records)

    chosen = records if item_limit is None else records[: max(0, item_limit)]

    for record in chosen:
        try:
            candidate = await stage_fetched_candidate(session, record, now=current)
        except IntakePolicyError as exc:
            outcome.rejected += 1
            outcome.rejections.append((record.title or "(untitled)", str(exc)))
            continue

        # A brand-new row carries the timestamp we passed in; an existing row keeps
        # its original first_seen_at and only moves last_checked_at.
        is_new = candidate.first_seen_at == current
        if getattr(candidate, "status", None) in TERMINAL_REVIEW_STATES:
            outcome.terminal_kept += 1
        elif is_new:
            outcome.staged += 1
        else:
            outcome.refreshed += 1

    return outcome


async def run_web3career_staging(
    *,
    client: Any | None = None,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    limit: int = DEFAULT_LIMIT,
    item_limit: int | None = None,
    dry_run: bool = False,
    tag: str | None = None,
    country: str | None = None,
    remote: bool | None = None,
    now: datetime | None = None,
) -> StageReport:
    """Fetch one page, then stage it. `dry_run` fetches and normalizes but writes nothing."""
    active_client = client or Web3CareerClient()
    # The client is synchronous - urllib with retries and backoff. Awaiting it
    # directly would block the event loop for up to the timeout on every
    # attempt, stalling every other request. A worker thread costs one line and
    # keeps the caller responsive.
    result = await asyncio.to_thread(
        active_client.fetch, limit=limit, tag=tag, country=country, remote=remote
    )
    records: list[FetchedOpportunityInput] = list(result.records)

    if dry_run:
        return StageReport(fetched=len(records), dry_run=True)

    if session_factory is None:
        from app.database import async_session as default_session_factory

        session_factory = default_session_factory

    async with session_factory() as session:
        source, created = await ensure_source(session, now=now)
        report = StageReport(dry_run=False, source_created=created)
        if not source.enabled:
            # stage_fetched_candidate would reject every record individually; saying
            # so once is friendlier and leaves the queue untouched.
            report.fetched = len(records)
            report.rejected = len(records)
            report.rejections.append(
                (
                    SOURCE_KEY,
                    "the source permission row exists but is disabled; enable it deliberately "
                    "before staging anything",
                )
            )
            return report
        effective_limit = item_limit if item_limit is not None else source.max_items_per_run
        await stage_records(
            session,
            records,
            now=now,
            item_limit=effective_limit,
            report=report,
        )
        await session.commit()
    return report


__all__ = [
    "ALLOWED_FIELDS",
    "PERMISSION_REFERENCE",
    "SOURCE_KEY",
    "SOURCE_NAME",
    "StageReport",
    "ensure_source",
    "run_web3career_staging",
    "stage_records",
]
