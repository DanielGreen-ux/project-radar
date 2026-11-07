"""Disposable in-memory ASGI test for the development-only synthetic fixture route.

The test uses invented fixture data, in-memory SQLite, and an authenticated test
admin. It never calls a source or opens the project's configured database.
"""
import asyncio
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Route registration is import-time and intentionally requires both gates.
os.environ["APP_ENV"] = "development"
os.environ["WEB3CAREER_SYNTHETIC_DEMO_ENABLED"] = "true"
os.environ["GENERIC_INTAKE_QUEUE_ENABLED"] = "true"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"

import httpx
from sqlalchemy import event, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel

from app.config import settings
from app.database import get_session
from app.main import app
from app.models import (
    AdminUser,
    Opportunity,
    OpportunityIntakeCandidate,
    OpportunityStatus,
    VerificationStatus,
)
from app.models.moderation_audit_event import ModerationAuditEvent
from app.services.auth import COOKIE_NAME, create_session_token
from app.services.csrf import CSRF_COOKIE_NAME, generate_csrf_token
from app.services.opportunity_visibility import public_opportunity_clause


DEMO_ROUTE = f"{settings.admin_url_prefix}/dev-fixtures/web3career"


class LocalSyntheticDemoTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        settings.app_env = "development"
        settings.web3career_synthetic_demo_enabled = True
        settings.generic_intake_queue_enabled = True
        self.engine = create_async_engine(
            "sqlite+aiosqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )

        @event.listens_for(self.engine.sync_engine, "connect")
        def enable_foreign_keys(dbapi_connection, _record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        async with self.engine.begin() as connection:
            await connection.run_sync(SQLModel.metadata.create_all)
        self.session_factory = async_sessionmaker(
            self.engine, class_=AsyncSession, expire_on_commit=False
        )

        async def override_get_session():
            async with self.session_factory() as session:
                yield session

        app.dependency_overrides[get_session] = override_get_session
        async with self.session_factory() as session:
            admin = AdminUser(
                username="fixture-reviewer",
                password_hash="unused-in-test",
                is_active=True,
            )
            session.add(admin)
            await session.commit()
            await session.refresh(admin)
            self.admin_cookie = create_session_token(admin.id, admin.username)

        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
            cookies={COOKIE_NAME: self.admin_cookie},
        )

    async def asyncTearDown(self):
        await self.client.aclose()
        app.dependency_overrides.clear()
        await self.engine.dispose()

    async def test_synthetic_records_flow_through_real_queue_and_dedupe(self):
        initial = await self.client.get(f"{settings.admin_url_prefix}/fetch-review")
        self.assertEqual(initial.status_code, 200)
        self.assertIn("Stage local synthetic fixtures", initial.text)

        csrf_nonce = self.client.cookies.get(CSRF_COOKIE_NAME)
        self.assertTrue(csrf_nonce)
        response = await self.client.post(
            DEMO_ROUTE,
            data={"csrf_token": generate_csrf_token(csrf_nonce)},
            follow_redirects=False,
        )
        self.assertEqual(response.status_code, 303)
        self.assertIn("demo=synthetic", response.headers["location"])

        queue = await self.client.get(response.headers["location"])
        self.assertEqual(queue.status_code, 200)
        self.assertIn("5 fixture records produced 4 distinct candidates", queue.text)
        self.assertIn("No Web3.Career API was contacted", queue.text)
        self.assertNotIn("Approve and list", queue.text)
        self.assertIn("publication controls disabled", queue.text.lower())
        self.assertIn("no provider permission", queue.text.lower())
        self.assertIn("SYNTHETIC ONLY", queue.text)

        # Source HTML is rendered as escaped text; script elements are stripped
        # from descriptions and their content never reaches the queue.
        self.assertIn("&lt;script&gt;alert", queue.text)
        self.assertNotIn("window.__syntheticFixtureExecuted", queue.text)
        self.assertNotIn("recruiting@nacre.example.com", queue.text)
        self.assertNotIn("+234 803 555 0199", queue.text)
        self.assertIn("[email removed]", queue.text)
        self.assertIn("[phone removed]", queue.text)

        # The test cues are visible only in the private review UI.
        self.assertIn("Preliminary review cues — not a fraud finding", queue.text)
        self.assertIn("Wallet or transaction-signing language detected", queue.text)
        self.assertIn("punycode/IDN hostname", queue.text)
        self.assertIn("application host differs from the listed employer website", queue.text)

        # Location/pay/date facts stay source-stated; no missing eligibility is
        # upgraded to a broader Nigeria or global classification.
        self.assertIn("Remote (global)", queue.text)
        self.assertIn("Nigeria, Ghana, Kenya", queue.text)
        self.assertIn("Enugu, Nigeria", queue.text)
        self.assertIn("18+", queue.text)
        self.assertIn("USD 74,000–92,000 per year", queue.text)
        self.assertIn("1.2–1.8 ETH per month", queue.text)
        self.assertIn("₦450,000–₦600,000", queue.text)
        self.assertIn("2026-11-12T23:59:59+01:00", queue.text)
        self.assertIn("30 Nov 2026 17:00 WAT", queue.text)
        self.assertIn("(unknown)", queue.text)
        self.assertIn("Not supplied", queue.text)

        async with self.session_factory() as session:
            candidates = (
                await session.execute(select(OpportunityIntakeCandidate))
            ).scalars().all()
            self.assertEqual(len(candidates), 4)
            synthetic_candidate_id = candidates[0].id
            opportunities = (
                await session.execute(select(Opportunity))
            ).scalars().all()
            self.assertEqual(len(opportunities), 4)
            synthetic_slugs = [item.slug for item in opportunities]
            synthetic_titles = [item.name for item in opportunities]
            synthetic_opportunity_id = opportunities[0].id
            self.assertTrue(all(item.status == "draft_created" for item in candidates))
            self.assertTrue(
                all(item.status == OpportunityStatus.NEEDS_VERIFICATION for item in opportunities)
            )
            self.assertTrue(
                all(item.verification_status == VerificationStatus.UNVERIFIED for item in opportunities)
            )
            public_count = (
                await session.execute(
                    select(func.count(Opportunity.id)).where(
                        public_opportunity_clause(Opportunity.id)
                    )
                )
            ).scalar_one()
            self.assertEqual(public_count, 0)
            audit_count = (
                await session.execute(select(func.count(ModerationAuditEvent.id)))
            ).scalar_one()
            self.assertEqual(audit_count, 4)

        # Verify the synthetic drafts are unreachable across the main public
        # listing surfaces, not only absent from the shared visibility query.
        public_list = await self.client.get("/opportunities")
        self.assertEqual(public_list.status_code, 200)
        public_home = await self.client.get("/")
        self.assertEqual(public_home.status_code, 200)
        for title, slug in zip(synthetic_titles, synthetic_slugs):
            with self.subTest(public_title=title):
                self.assertNotIn(title, public_list.text)
                self.assertNotIn(title, public_home.text)
                search = await self.client.get("/opportunities", params={"q": title})
                self.assertEqual(search.status_code, 200)
                self.assertNotIn(slug, search.text)
                self.assertEqual(
                    (await self.client.get(f"/opportunities/{slug}")).status_code,
                    404,
                )
                self.assertEqual(
                    (await self.client.get(f"/opportunities/{slug}/reports")).status_code,
                    404,
                )

        csrf_nonce = self.client.cookies.get(CSRF_COOKIE_NAME)
        legacy_activation = await self.client.post(
            f"{settings.admin_url_prefix}/opportunities/{synthetic_opportunity_id}/status",
            data={
                "csrf_token": generate_csrf_token(csrf_nonce),
                "new_status": "active",
            },
            follow_redirects=False,
        )
        self.assertEqual(legacy_activation.status_code, 409)
        async with self.session_factory() as session:
            still_private = await session.get(Opportunity, synthetic_opportunity_id)
            self.assertEqual(still_private.status, OpportunityStatus.NEEDS_VERIFICATION)

        csrf_nonce = self.client.cookies.get(CSRF_COOKIE_NAME)
        approve_attempt = await self.client.post(
            f"{settings.admin_url_prefix}/fetch-review/{synthetic_candidate_id}/approve",
            data={
                "csrf_token": generate_csrf_token(csrf_nonce),
                "source_last_checked_date": "2026-10-29",
                "confirm_source_current": "yes",
                "confirm_draft_reviewed": "yes",
            },
            follow_redirects=False,
        )
        self.assertEqual(approve_attempt.status_code, 403)
        self.assertIn("can never be approved or published", approve_attempt.text)

    def test_fixture_route_is_registered_only_with_development_flag(self):
        code = (
            "from app.main import app; "
            f"print('PRESENT' if any(getattr(route, 'path', None) == {DEMO_ROUTE!r} "
            "for route in app.routes) else 'ABSENT')"
        )
        for app_env, flag, expected in (
            ("development", "true", "PRESENT"),
            ("development", "false", "ABSENT"),
            ("production", "true", "ABSENT"),
        ):
            with self.subTest(app_env=app_env, flag=flag):
                env = os.environ.copy()
                env.update(
                    {
                        "APP_ENV": app_env,
                        "WEB3CAREER_SYNTHETIC_DEMO_ENABLED": flag,
                        "DATABASE_URL": "sqlite+aiosqlite:///:memory:",
                    }
                )
                result = subprocess.run(
                    [sys.executable, "-c", code],
                    cwd=ROOT,
                    env=env,
                    text=True,
                    capture_output=True,
                    check=True,
                )
                self.assertEqual(result.stdout.strip(), expected, result.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
