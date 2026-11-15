"""Offline tests for the admin-only failure detail on intake approval.

Covers two things the previous suite could not: that ``format_failure`` produces
a useful and credential-free report, and that a failing approval now renders on
the page (with a fallback page if the queue itself cannot be re-rendered)
instead of returning a bare 500.

Uses a per-process in-memory SQLite database only. It never contacts a source,
applies Alembic, or opens a persistent database.
"""
import asyncio
from datetime import timedelta
import logging
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel

from app.config import settings
from app.database import get_session
from app.main import app
from app.models import AdminUser, Category, Opportunity, OpportunityIntakeSource, OpportunityStatus
from app.models.types import utcnow
from app.routes import admin_intake as admin_intake_routes
from app.services.auth import current_admin
from app.services.csrf import CSRF_COOKIE_NAME, create_csrf_nonce, generate_csrf_token
from app.services.failure_report import format_failure, mask_credentials
from app.services.opportunity_intake import (
    FetchedOpportunityInput,
    IntakePolicyError,
    stage_fetched_candidate,
)

ALL_SOURCE_FIELDS = [
    "source_record_id",
    "title",
    "description",
    "how_it_works",
    "requirements",
    "reward_info",
    "category_id",
    "source_url",
    "destination_url",
    "eligibility_text",
    "eligibility_scope",
    "deadline_text",
    "deadline_timezone",
    "source_status",
    "source_status_state",
    "is_free",
    "requires_deposit",
    "requires_kyc",
]


def test_masking() -> None:
    assert mask_credentials("pw hunter2") == "pw hunter2"
    masked = mask_credentials("connect postgresql://radar:s3cret@db.example/app failed")
    assert "radar:***@" in masked and "s3cret" not in masked, masked
    pair = mask_credentials("DATABASE_URL password=hunter2 next")
    assert "hunter2" not in pair and "password=***" in pair, pair


def test_format_failure_shape() -> None:
    try:
        raise RuntimeError("primary failure")
    except RuntimeError as exc:
        primary = exc

    report = format_failure(primary)
    assert report.startswith("error type: builtins.RuntimeError"), report
    assert "error message: primary failure" in report
    # Windows renders the repo-relative path with backslashes; accept either.
    frame_path = "scripts/test_intake_failure_diagnostics.py"
    assert frame_path in report or frame_path.replace("/", "\\") in report, report
    assert "generated: " in report

    # A wrapped driver error is surfaced, because SQLAlchemy's own message is boilerplate.
    class FakeDriverError(Exception):
        pass

    class FakeDBAPIError(Exception):
        def __init__(self) -> None:
            super().__init__("(psycopg.errors.ForeignKeyViolation) insert or update failed")
            self.orig = FakeDriverError("violates foreign key constraint opportunities_category_id_fkey")
            self.statement = "UPDATE opportunities SET status = %(status)s"

    driver_report = format_failure(FakeDBAPIError())
    assert "driver error: " in driver_report, driver_report
    assert "foreign key constraint opportunities_category_id_fkey" in driver_report
    assert "failing statement: UPDATE opportunities" in driver_report

    # Chained re-raises must show both links.
    try:
        try:
            raise ValueError("root cause")
        except ValueError as inner:
            raise RuntimeError("wrapped") from inner
    except RuntimeError as outer:
        chained = format_failure(outer)
    assert "exception chain: RuntimeError -> ValueError" in chained, chained


def fixture_payload(category_id: int) -> FetchedOpportunityInput:
    return FetchedOpportunityInput(
        source_key="synthetic-fixture",
        source_record_id="failure-report-001",
        title="Diagnostics Fixture Role",
        description=(
            "A synthetic opportunity used only to exercise the failure screen. "
            "It is never published and never contacts a source."
        ),
        category_id=category_id,
        source_url="https://source.example.test.invalid/role",
        destination_url="https://apply.example.test.invalid/role",
        source_status_state="open",
        is_free=True,
        requires_deposit=False,
        requires_kyc=False,
    )


async def main() -> None:
    # The route logs a traceback on every failure by design; the suites here
    # expect those failures, so keep the console output readable.
    logging.getLogger("app.routes.admin_intake").setLevel(logging.CRITICAL)

    test_masking()
    test_format_failure_shape()

    original_flag = settings.generic_intake_queue_enabled
    original_accounts = settings.accounts_enabled
    settings.accounts_enabled = True
    settings.generic_intake_queue_enabled = True

    engine = create_async_engine(
        "sqlite+aiosqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    sessions = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with engine.begin() as connection:
        await connection.run_sync(SQLModel.metadata.create_all)

    # A persisted admin row: the override below hands the route a real ORM
    # instance from the same session, which is what a rollback expires - the
    # exact shape of the bug that turned a refusal into a bare 500.
    async with sessions() as session:
        admin_row = AdminUser(username="qa-admin", password_hash="not-used")
        session.add(admin_row)
        await session.commit()
        admin_id = admin_row.id
    approve_calls = {"count": 0}

    try:
        async with sessions() as session:
            category = Category(
                name="Synthetic QA", slug="synthetic-qa", description="Fixtures only"
            )
            source = OpportunityIntakeSource(
                source_key="synthetic-fixture",
                name="Fixture Source Office",
                enabled=True,
                permission_reference="synthetic written-permission fixture ref QA-ONLY",
                terms_reviewed_at=utcnow() - timedelta(days=2),
                terms_reviewed_by="qa-reviewer",
                allowed_fields=ALL_SOURCE_FIELDS,
                max_items_per_run=10,
                max_runs_per_day=1,
            )
            session.add_all([category, source])
            await session.flush()

            # A staged record that already carries a title and description gets its
            # private draft immediately; nothing is public until an admin approves.
            candidate = await stage_fetched_candidate(session, fixture_payload(category.id))
            await session.commit()
            assert candidate.linked_opportunity_id is not None
            candidate_id = candidate.id
            opportunity_id = candidate.linked_opportunity_id

        async def override_session():
            async with sessions() as session:
                yield session

        app.dependency_overrides[get_session] = override_session

        async def override_admin(session: AsyncSession = Depends(get_session)):
            # get_session is cached per request, so this is the same session
            # the route uses - the precondition for the expiry bug.
            return (
                await session.execute(
                    select(AdminUser).where(AdminUser.id == admin_id)
                )
            ).scalars().first()

        app.dependency_overrides[current_admin] = override_admin

        async def boom(*args, **kwargs):
            approve_calls["count"] += 1
            raise RuntimeError("simulated postgres failure: opportunities_category_id_fkey")

        original_approve = admin_intake_routes.approve_candidate_for_listing
        admin_intake_routes.approve_candidate_for_listing = boom

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            nonce = create_csrf_nonce()
            client.cookies.set(CSRF_COOKIE_NAME, nonce)
            form = {
                "csrf_token": generate_csrf_token(nonce),
                "source_last_checked_date": utcnow().date().isoformat(),
                "confirm_source_current": "yes",
                "confirm_draft_reviewed": "yes",
            }
            url = f"{settings.admin_url_prefix}/fetch-review/{candidate_id}/approve"

            failed = await client.post(url, data=form)
            assert approve_calls["count"] == 1, "the patched approval was not reached"
            assert failed.status_code == 500, failed.text
            body = failed.text
            assert f"Approval failed for candidate #{candidate_id}" in body, body
            assert "Technical detail (admin only)" in body, body
            assert "RuntimeError" in body and "simulated postgres failure" in body, body
            assert "Traceback (most recent call last)" not in body, "raw traceback should not leak"
            assert "Generic intake review" in body, "the queue page should still render"
            assert "Nothing was published" in body, body

            # The transaction was rolled back: the draft is not public and the
            # candidate is still awaiting review.
            async with sessions() as session:
                stored = await session.get(Opportunity, opportunity_id)
                assert stored is not None and stored.status != OpportunityStatus.ACTIVE
            async with sessions() as session:
                from app.models import OpportunityIntakeCandidate

                stored_candidate = await session.get(OpportunityIntakeCandidate, candidate_id)
                assert stored_candidate.status != "listed"

            # If the queue itself cannot be re-rendered, the fallback page still
            # carries the detail instead of collapsing into a bare 500.
            original_render = admin_intake_routes._render_queue

            async def broken_render(*args, **kwargs):
                raise RuntimeError("queue re-render failed")

            admin_intake_routes._render_queue = broken_render
            try:
                fallback = await client.post(url, data=form)
            finally:
                admin_intake_routes._render_queue = original_render
            assert fallback.status_code == 500, fallback.text
            assert "Approval failed" in fallback.text
            assert "simulated postgres failure" in fallback.text
            assert "reload the queue" in fallback.text

            # A policy refusal must be readable. The handler rolls back first,
            # which expires the admin object the layout prints; before the fix
            # the refusal page itself died with MissingGreenlet and the reason
            # was lost behind a bare 500.
            async def refuse(*args, **kwargs):
                raise IntakePolicyError(
                    "Choose a category for the linked draft before approval."
                )

            admin_intake_routes.approve_candidate_for_listing = refuse
            refused = await client.post(url, data=form)
            assert refused.status_code == 409, refused.text
            assert "Choose a category for the linked draft before approval." in refused.text
            assert "Generic intake review" in refused.text

            # Even when the queue cannot render at all, the refusal survives.
            async def broken_render_again(*args, **kwargs):
                raise RuntimeError("queue re-render failed")

            admin_intake_routes._render_queue = broken_render_again
            try:
                refused_fallback = await client.post(url, data=form)
            finally:
                admin_intake_routes._render_queue = original_render
            assert refused_fallback.status_code == 409, refused_fallback.text
            assert "Approval refused" in refused_fallback.text
            assert "Choose a category" in refused_fallback.text

        admin_intake_routes.approve_candidate_for_listing = original_approve
        print(
            "PASS: intake approval failures and policy refusals render readable pages "
            "(queue and fallback), survive an expired admin after rollback, mask "
            "credentials, and publish nothing"
        )
    finally:
        app.dependency_overrides.clear()
        settings.generic_intake_queue_enabled = original_flag
        settings.accounts_enabled = original_accounts
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
