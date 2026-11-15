"""Offline tests for staging Web3.Career records into the review queue.

In-memory SQLite, a stub transport-free client object, and synthetic-but-real-shaped
records. No network, no token, no persistent database, no publication.

Run:  python -m scripts.test_web3career_staging
"""
from __future__ import annotations

import asyncio
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import func, select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402

from app.config import settings  # noqa: E402
from app.models.enums import OpportunityStatus, VerificationStatus  # noqa: E402
from app.models import Opportunity, OpportunityIntakeCandidate, OpportunityIntakeSource  # noqa: E402
from app.services.opportunity_visibility import public_opportunity_clause  # noqa: E402
from app.services.discovery.web3career_adapter import normalize_payload  # noqa: E402
from app.services.discovery.web3career_fixture import build_live_shape_payload  # noqa: E402
from app.services.discovery.web3career_staging import (  # noqa: E402
    SOURCE_KEY,
    StageReport,
    ensure_source,
    run_web3career_staging,
    stage_records,
)

NOW = datetime(2026, 11, 8, 12, 0, tzinfo=timezone.utc)


class StubClient:
    """Stands in for Web3CareerClient: returns already-normalized records."""

    def __init__(self, payload=None, *, calls=None):
        self._records = normalize_payload(payload or build_live_shape_payload())
        self.calls = calls if calls is not None else []

    def fetch(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(records=list(self._records), payload=None, normalize_error=None)


async def make_engine():
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as connection:
        await connection.run_sync(SQLModel.metadata.create_all)
    return engine


class StagingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.original_flag = settings.generic_intake_queue_enabled
        settings.generic_intake_queue_enabled = True
        self.engine = await make_engine()
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False, class_=AsyncSession)

    async def asyncTearDown(self):
        settings.generic_intake_queue_enabled = self.original_flag
        await self.engine.dispose()

    async def count(self, model) -> int:
        async with self.sessions() as session:
            return int((await session.execute(select(func.count(model.id)))).scalar_one())

    # ---------------------------------------------------------------- dry run

    async def test_dry_run_writes_nothing(self):
        client = StubClient()
        report = await run_web3career_staging(
            client=client, session_factory=self.sessions, limit=5, dry_run=True
        )
        self.assertTrue(report.dry_run)
        self.assertEqual(report.fetched, 3)
        self.assertEqual(report.staged, 0)
        self.assertEqual(await self.count(OpportunityIntakeSource), 0)
        self.assertEqual(await self.count(OpportunityIntakeCandidate), 0)

    # ---------------------------------------------------------------- staging

    async def test_first_run_creates_the_source_and_stages_every_record(self):
        report = await run_web3career_staging(
            client=StubClient(), session_factory=self.sessions, limit=5, now=NOW
        )
        self.assertTrue(report.source_created)
        self.assertEqual(report.staged, 3)
        self.assertEqual(report.rejected, 0)
        self.assertEqual(await self.count(OpportunityIntakeSource), 1)
        self.assertEqual(await self.count(OpportunityIntakeCandidate), 3)

    async def test_nothing_is_public_after_staging(self):
        """Staging creates unverified drafts; the public clause must hide them."""
        await run_web3career_staging(
            client=StubClient(), session_factory=self.sessions, limit=5, now=NOW
        )
        self.assertEqual(await self.count(Opportunity), 3)
        async with self.sessions() as session:
            visible = (
                await session.execute(
                    select(func.count(Opportunity.id)).where(public_opportunity_clause(Opportunity.id))
                )
            ).scalar_one()
            drafts = (await session.execute(select(Opportunity))).scalars().all()
        self.assertEqual(visible, 0)
        self.assertEqual({draft.status for draft in drafts}, {OpportunityStatus.NEEDS_VERIFICATION})
        self.assertEqual({draft.verification_status for draft in drafts}, {VerificationStatus.UNVERIFIED})

    async def test_second_identical_run_refreshes_without_duplicating(self):
        await run_web3career_staging(
            client=StubClient(), session_factory=self.sessions, limit=5, now=NOW
        )
        second = await run_web3career_staging(
            client=StubClient(), session_factory=self.sessions, limit=5, now=NOW + timedelta(hours=1)
        )
        self.assertEqual(second.staged, 0)
        self.assertEqual(second.refreshed, 3)
        self.assertFalse(second.source_created)
        self.assertEqual(await self.count(OpportunityIntakeCandidate), 3)

    async def test_apply_url_and_source_url_survive_staging_unchanged(self):
        await run_web3career_staging(
            client=StubClient(), session_factory=self.sessions, limit=5, now=NOW
        )
        async with self.sessions() as session:
            candidates = (
                await session.execute(select(OpportunityIntakeCandidate).order_by(OpportunityIntakeCandidate.id))
            ).scalars().all()
        by_title = {candidate.title: candidate for candidate in candidates}
        events = by_title["Events Coordinator — Rain"]
        self.assertEqual(events.destination_url, "https://web3.career/r/wIDM2UTM__ZyLkVz")
        self.assertEqual(events.source_url, "https://web3.career/-/156020")
        self.assertEqual(urlparse(events.destination_url).hostname, "web3.career")

    async def test_candidates_are_queued_not_approved(self):
        await run_web3career_staging(
            client=StubClient(), session_factory=self.sessions, limit=5, now=NOW
        )
        async with self.sessions() as session:
            rows = (await session.execute(select(OpportunityIntakeCandidate))).scalars().all()
            statuses = {row.status for row in rows}
            self.assertEqual({row.public_approved_at for row in rows}, {None})
        self.assertEqual(statuses, {"draft_created"})

    async def test_item_limit_caps_what_is_staged(self):
        report = await run_web3career_staging(
            client=StubClient(), session_factory=self.sessions, limit=5, item_limit=2, now=NOW
        )
        self.assertEqual(report.fetched, 3)
        self.assertEqual(report.staged, 2)
        self.assertEqual(await self.count(OpportunityIntakeCandidate), 2)

    # ---------------------------------------------------------------- refusals

    async def test_global_switch_off_refuses_everything(self):
        settings.generic_intake_queue_enabled = False
        report = await run_web3career_staging(
            client=StubClient(), session_factory=self.sessions, limit=5, now=NOW
        )
        self.assertEqual(report.rejected, 3)
        self.assertEqual(report.staged, 0)
        self.assertTrue(any("disabled by the global feature gate" in reason for _, reason in report.rejections))

    async def test_disabled_source_stages_nothing_and_says_why(self):
        async with self.sessions() as session:
            source, _ = await ensure_source(session, now=NOW)
            source.enabled = False
            session.add(source)
            await session.commit()
        report = await run_web3career_staging(
            client=StubClient(), session_factory=self.sessions, limit=5, now=NOW
        )
        self.assertEqual(report.staged, 0)
        self.assertEqual(report.rejected, 3)
        self.assertTrue(any("disabled" in reason for _, reason in report.rejections))
        self.assertEqual(await self.count(OpportunityIntakeCandidate), 0)

    async def test_existing_source_is_never_silently_rewritten(self):
        async with self.sessions() as session:
            source, created = await ensure_source(session, now=NOW)
            self.assertTrue(created)
            source.permission_reference = "edited by a human"
            source.max_items_per_run = 1
            session.add(source)
            await session.commit()
        async with self.sessions() as session:
            again, created_again = await ensure_source(session, now=NOW)
            self.assertFalse(created_again)
            self.assertEqual(again.permission_reference, "edited by a human")
            self.assertEqual(again.max_items_per_run, 1)

    async def test_permission_row_matches_the_terms(self):
        async with self.sessions() as session:
            source, _ = await ensure_source(session, now=NOW)
        self.assertEqual(source.source_key, SOURCE_KEY)
        self.assertIn("apply_url", source.permission_reference)
        self.assertEqual(source.terms_reviewed_by, "Radar admin")
        for field in ("title", "description", "source_url", "destination_url"):
            self.assertIn(field, source.allowed_fields)

    # ---------------------------------------------------------------- dedupe

    async def test_stage_records_reports_a_fresh_run_as_new(self):
        records = normalize_payload(build_live_shape_payload())
        async with self.sessions() as session:
            await ensure_source(session, now=NOW)
            report = await stage_records(session, records, now=NOW)
            await session.commit()
        self.assertEqual(report.staged, 3)
        self.assertEqual(report.refreshed, 0)

    async def test_empty_fetch_is_a_no_op(self):
        report = await run_web3career_staging(
            client=StubClient(payload=["Web3 Jobs API", "", []]),
            session_factory=self.sessions,
            limit=5,
            now=NOW,
        )
        self.assertEqual(report.fetched, 0)
        self.assertEqual(report.staged, 0)
        self.assertEqual(await self.count(OpportunityIntakeCandidate), 0)

    async def test_report_lines_carry_counts_not_payload_text(self):
        report = StageReport(fetched=3, staged=2, rejected=1, rejections=[("Some Title", "reason")])
        rendered = "\n".join(report.lines())
        self.assertIn("fetched 3", rendered)
        self.assertIn("rejected 1", rendered)

class CliTests(unittest.TestCase):
    """The real entry point, synchronous, no database, stubbed client."""

    def setUp(self):
        self.original_flag = settings.generic_intake_queue_enabled
        settings.generic_intake_queue_enabled = True

    def tearDown(self):
        settings.generic_intake_queue_enabled = self.original_flag

    def run_main(self, argv):
        import contextlib
        import io

        from scripts import web3career_stage

        calls = []
        original = web3career_stage.Web3CareerClient
        web3career_stage.Web3CareerClient = lambda: StubClient(calls=calls)
        out, err = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = web3career_stage.main(argv)
        finally:
            web3career_stage.Web3CareerClient = original
        return code, out.getvalue(), err.getvalue(), calls

    def test_dry_run_exits_clean_and_writes_nothing(self):
        code, out, err, calls = self.run_main(["--dry-run", "--limit", "5"])
        self.assertEqual(code, 0, err)
        self.assertEqual(len(calls), 1)
        self.assertIn("fetched 3", out)
        self.assertIn("nothing was written", out)

    def test_gate_off_exits_two_without_fetching(self):
        settings.generic_intake_queue_enabled = False
        code, out, err, calls = self.run_main(["--dry-run"])
        self.assertEqual(code, 2)
        self.assertEqual(calls, [])
        self.assertIn("GENERIC_INTAKE_QUEUE_ENABLED", err)


if __name__ == "__main__":
    unittest.main(verbosity=2)
