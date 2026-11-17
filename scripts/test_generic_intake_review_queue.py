"""Offline integration tests for the generic source-agnostic intake queue.

Uses synthetic fixtures and a per-process in-memory SQLite database only. It
never contacts a source, applies Alembic, or opens a persistent database.
"""
import asyncio
from datetime import timedelta
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel

from app.config import settings
from app.database import get_session
from app.main import app
from app.models import (
    AdminUser,
    Category,
    CommunityReport,
    ModerationAuditEvent,
    Opportunity,
    OpportunityIntakeCandidate,
    OpportunityIntakeSource,
    OpportunityStatus,
    ReportModeration,
    ReportType,
    Source,
    SourceType,
    VerificationStatus,
)
from app.models.types import utcnow
from app.services.auth import current_admin
from app.services.csrf import CSRF_COOKIE_NAME, create_csrf_nonce, generate_csrf_token
from app.services.opportunity_intake import (
    FetchedOpportunityInput,
    IntakePolicyError,
    approve_candidate_for_listing,
    record_candidate_outcome,
    stage_fetched_candidate,
    validate_public_https_url,
)
from app.services.opportunity_visibility import public_opportunity_clause
from app.services.submissions import find_listing_by_url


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


def fixture_payload(category_id: int, **changes) -> FetchedOpportunityInput:
    values = {
        "source_key": "synthetic-fixture",
        "source_record_id": "fixture-record-001",
        "title": "<img src=x onerror=alert(1)> Private Fixture Award",
        "description": "Synthetic <script>alert('fixture')</script> opportunity details.",
        "how_it_works": "Submit the synthetic fixture form.",
        "requirements": "A QA-only eligibility rule.",
        "reward_info": "Synthetic support only",
        "category_id": category_id,
        "source_url": "https://source.example.test.invalid/program/fixture-001",
        "destination_url": "https://apply.example.test.invalid/program/fixture-001",
        "eligibility_text": "<svg onload=alert(2)>Residents of Nigeria</svg>",
        "eligibility_scope": "explicit_nigeria",
        "deadline_text": "31 December 2026",
        "deadline_timezone": "Africa/Lagos",
        "source_status": "Open",
        "source_status_state": "open",
        "is_free": True,
        "requires_deposit": False,
        "requires_kyc": False,
    }
    values.update(changes)
    return FetchedOpportunityInput(**values)


async def main() -> None:
    original_flag = settings.generic_intake_queue_enabled
    original_accounts = settings.accounts_enabled
    settings.generic_intake_queue_enabled = False
    settings.accounts_enabled = True

    engine = create_async_engine(
        "sqlite+aiosqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    sessions = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with engine.begin() as connection:
        await connection.run_sync(SQLModel.metadata.create_all)

    admin = AdminUser(id=77, username="qa-admin", password_hash="not-used")
    try:
        async with sessions() as session:
            category = Category(name="Synthetic QA", slug="synthetic-qa", description="Fixtures only")
            session.add(category)
            await session.flush()
            category_id = category.id
            source = OpportunityIntakeSource(
                source_key="synthetic-fixture",
                name="<b>Fixture Source Office</b>",
                enabled=True,
                permission_reference="synthetic written-permission fixture ref QA-ONLY",
                terms_reviewed_at=utcnow() - timedelta(days=2),
                terms_reviewed_by="qa-reviewer",
                allowed_fields=ALL_SOURCE_FIELDS,
                max_items_per_run=10,
                max_runs_per_day=1,
            )
            session.add(source)
            await session.flush()

            # Both switches are required. The global switch is off by default.
            try:
                await stage_fetched_candidate(session, fixture_payload(category_id))
            except IntakePolicyError as exc:
                assert "global feature gate" in str(exc)
            else:
                raise AssertionError("Staging unexpectedly passed while the global flag was off.")
            await session.rollback()

            # Recreate the fixture objects after rollback; no persistent DB is involved.
            category = Category(name="Synthetic QA", slug="synthetic-qa", description="Fixtures only")
            source = OpportunityIntakeSource(
                source_key="synthetic-fixture",
                name="<b>Fixture Source Office</b>",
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
            category_id = category.id
            settings.generic_intake_queue_enabled = True

            # A source row must be enabled and carry reviewed written-permission evidence.
            disabled_source = OpportunityIntakeSource(
                source_key="disabled-fixture",
                name="Disabled fixture",
                enabled=False,
                permission_reference="",
                allowed_fields=ALL_SOURCE_FIELDS,
            )
            session.add(disabled_source)
            await session.flush()
            try:
                await stage_fetched_candidate(
                    session,
                    FetchedOpportunityInput(
                        source_key="disabled-fixture",
                        source_url="https://source.example.test.invalid/x",
                        destination_url="https://apply.example.test.invalid/x",
                        title="Disabled source",
                        description="Must fail closed.",
                    ),
                )
            except IntakePolicyError as exc:
                assert "not enabled" in str(exc)
            else:
                raise AssertionError("A disabled source was allowed to stage a candidate.")
            await session.delete(disabled_source)
            source.allowed_fields = ["title", "description", "source_url", "destination_url"]
            session.add(source)
            await session.flush()
            try:
                await stage_fetched_candidate(session, fixture_payload(category_id))
            except IntakePolicyError as exc:
                assert "allowlist" in str(exc)
            else:
                raise AssertionError("A source was allowed to pass fields outside its allowlist.")
            source.allowed_fields = ALL_SOURCE_FIELDS
            session.add(source)
            await session.flush()

            # Unsafe URL schemes, credentials, and local/private IP destinations fail closed.
            for unsafe in (
                "http://source.example/program",
                "javascript:alert(1)",
                "https://user:pass@source.example/program",
                "https://127.0.0.1/private",
                "https://192.168.1.12/private",
                "https://localhost/admin",
                "https://127.1/admin",
                "https://2130706433/admin",
                "https://0x7f000001/admin",
            ):
                try:
                    validate_public_https_url(unsafe, "fixture URL")
                except IntakePolicyError:
                    pass
                else:
                    raise AssertionError(f"Unsafe URL unexpectedly passed: {unsafe}")

            current = utcnow()
            candidate = await stage_fetched_candidate(
                session, fixture_payload(category_id), now=current
            )
            assert candidate.status == "draft_created"
            assert candidate.linked_opportunity_id is not None
            assert candidate.public_approved_at is None
            opportunity = await session.get(Opportunity, candidate.linked_opportunity_id)
            assert opportunity is not None
            assert opportunity.status == OpportunityStatus.NEEDS_VERIFICATION
            assert opportunity.verification_status == VerificationStatus.UNVERIFIED
            assert opportunity.verified_at is None
            assert opportunity.official_url == candidate.destination_url
            assert opportunity.name == candidate.title
            assert "Source-stated eligibility" in opportunity.requirements
            assert "31 December 2026 (Africa/Lagos)" in opportunity.requirements
            first_seen = candidate.first_seen_at
            candidate_id = candidate.id
            opportunity_id = opportunity.id
            opportunity_slug = opportunity.slug

            # Same source ID/fingerprint does not create a duplicate, and one hour of
            # elapsed time does not change private state or publish the draft.
            repeated = await stage_fetched_candidate(
                session,
                fixture_payload(category_id),
                now=current + timedelta(hours=1),
            )
            assert repeated.id == candidate_id
            assert repeated.first_seen_at == first_seen
            assert repeated.status == "draft_created"
            assert repeated.public_approved_at is None
            assert await session.scalar(select(func.count(OpportunityIntakeCandidate.id))) == 1
            assert await session.scalar(select(func.count(Opportunity.id))) == 1

            # An approved community report linked to this private draft must also stay hidden.
            report = CommunityReport(
                opportunity_id=opportunity_id,
                report_type=ReportType.OTHER,
                body="Synthetic report tied to a private QA listing.",
                display_name="Fixture Reporter",
                moderation_state=ReportModeration.APPROVED,
            )
            session.add(report)
            await session.commit()
            report_id = report.id

        async def override_session():
            async with sessions() as session:
                yield session

        app.dependency_overrides[get_session] = override_session
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # The existing public listing query, search/count, detail, subpage, home,
            # community report surfaces, and feedback picker all exclude the draft.
            listing = await client.get("/opportunities")
            assert listing.status_code == 200
            assert "Private Fixture Award" not in listing.text
            assert "Synthetic opportunity details" not in listing.text
            search = await client.get("/opportunities", params={"q": "Private Fixture Award"})
            assert search.status_code == 200 and opportunity_slug not in search.text
            assert (await client.get(f"/opportunities/{opportunity_slug}")).status_code == 404
            assert (await client.get(f"/opportunities/{opportunity_slug}/reports")).status_code == 404
            home = await client.get("/")
            assert home.status_code == 200 and "Private Fixture Award" not in home.text
            community = await client.get("/community")
            assert community.status_code == 200
            assert "Private Fixture Award" not in community.text
            assert "Synthetic report tied to a private QA listing" not in community.text
            archive = await client.get("/community/reports")
            assert archive.status_code == 200
            assert "Synthetic report tied to a private QA listing" not in archive.text
            feedback = await client.get("/feedback", params={"kind": "dispute"})
            assert feedback.status_code == 200 and "Private Fixture Award" not in feedback.text
            private_feedback = await client.get(
                "/feedback", params={"kind": "dispute", "opportunity_id": opportunity_id}
            )
            assert private_feedback.status_code == 404
            private_report_feedback = await client.get(
                "/feedback", params={"kind": "dispute", "report": report_id}
            )
            assert private_report_feedback.status_code == 404

            async with sessions() as session:
                # Hostname duplicate detection must not reveal a private draft.
                assert await find_listing_by_url(session, "https://apply.example.test.invalid/another") is None

            # Admin review requires authentication. Test the un-overridden guard first.
            unauthenticated = await client.get(f"{settings.admin_url_prefix}/fetch-review")
            assert unauthenticated.status_code == 303

            app.dependency_overrides[current_admin] = lambda: admin
            settings.generic_intake_queue_enabled = False
            disabled_queue = await client.get(f"{settings.admin_url_prefix}/fetch-review")
            assert disabled_queue.status_code == 404
            settings.generic_intake_queue_enabled = True
            csrf_nonce = create_csrf_nonce()
            client.cookies.set(CSRF_COOKIE_NAME, csrf_nonce)
            csrf_token = generate_csrf_token(csrf_nonce)

            queue = await client.get(f"{settings.admin_url_prefix}/fetch-review")
            assert queue.status_code == 200
            assert "Generic intake review" in queue.text
            assert "&lt;img src=x onerror=alert(1)&gt;" in queue.text
            assert "&lt;script&gt;alert(&#39;fixture&#39;)&lt;/script&gt;" in queue.text
            assert "&lt;b&gt;Fixture Source Office&lt;/b&gt;" in queue.text
            assert "<script>alert('fixture')</script>" not in queue.text
            assert "<b>Fixture Source Office</b>" not in queue.text
            assert "This queue does not fetch sources" in queue.text

            # Legacy status activation is not an alternate publication path.
            bypass = await client.post(
                f"{settings.admin_url_prefix}/opportunities/{opportunity_id}/status",
                data={"csrf_token": csrf_token, "new_status": "active"},
            )
            assert bypass.status_code == 409, bypass.text

            checked_date = utcnow().date().isoformat()
            missing_confirmation = await client.post(
                f"{settings.admin_url_prefix}/fetch-review/{candidate_id}/approve",
                data={
                    "csrf_token": csrf_token,
                    "source_last_checked_date": checked_date,
                    "confirm_source_current": "yes",
                },
            )
            assert missing_confirmation.status_code == 400
            async with sessions() as session:
                unchanged = await session.get(OpportunityIntakeCandidate, candidate_id)
                assert unchanged.status == "draft_created"
                assert unchanged.public_approved_at is None

            approval = await client.post(
                f"{settings.admin_url_prefix}/fetch-review/{candidate_id}/approve",
                data={
                    "csrf_token": csrf_token,
                    "source_last_checked_date": checked_date,
                    "confirm_source_current": "yes",
                    "confirm_draft_reviewed": "yes",
                },
            )
            assert approval.status_code == 303, approval.text
            async with sessions() as session:
                listed_candidate = await session.get(OpportunityIntakeCandidate, candidate_id)
                listed_opportunity = await session.get(Opportunity, opportunity_id)
                assert listed_candidate.status == "listed"
                assert listed_candidate.public_approved_at is not None
                assert listed_candidate.approved_content_hash == listed_candidate.content_hash
                assert listed_candidate.approved_destination_url == listed_opportunity.official_url
                assert listed_candidate.source_status_state == "open"
                assert listed_opportunity.status == OpportunityStatus.ACTIVE
                assert listed_opportunity.verification_status == VerificationStatus.UNVERIFIED
                assert listed_opportunity.verified_at is None
                # Approval runs on the draft's existing category.
                assert listed_opportunity.category_id == category_id

            # A category chosen in the approval form is applied in the same
            # transaction, so approving a draft that has none is possible
            # without a detour through the draft editor.
            async with sessions() as session:
                draft = await stage_fetched_candidate(
                    session,
                    fixture_payload(
                        None,
                        source_record_id="fixture-record-002",
                        title="Second Private Fixture",
                        description="A second synthetic opportunity for approval.",
                        source_url="https://source.example.test.invalid/program/fixture-002",
                        destination_url="https://apply.example.test.invalid/program/fixture-002",
                    ),
                )
                await session.commit()
                second_id = draft.id
                second_opportunity_id = draft.linked_opportunity_id
            assert second_opportunity_id is not None

            no_category = await client.post(
                f"{settings.admin_url_prefix}/fetch-review/{second_id}/approve",
                data={
                    "csrf_token": csrf_token,
                    "source_last_checked_date": checked_date,
                    "confirm_source_current": "yes",
                    "confirm_draft_reviewed": "yes",
                },
            )
            assert no_category.status_code == 409, no_category.text
            assert "Choose a category" in no_category.text, no_category.text

            with_category = await client.post(
                f"{settings.admin_url_prefix}/fetch-review/{second_id}/approve",
                data={
                    "csrf_token": csrf_token,
                    "source_last_checked_date": checked_date,
                    "confirm_source_current": "yes",
                    "confirm_draft_reviewed": "yes",
                    "category_id": str(category_id),
                },
            )
            assert with_category.status_code == 303, with_category.text
            async with sessions() as session:
                approved_draft = await session.get(Opportunity, second_opportunity_id)
                assert approved_draft.category_id == category_id
                assert approved_draft.status == OpportunityStatus.ACTIVE
                assert approved_draft.verification_status == VerificationStatus.UNVERIFIED
                official_source = (
                    await session.execute(
                        select(Source).where(
                            Source.opportunity_id == opportunity_id,
                            Source.source_type == SourceType.OFFICIAL,
                        )
                    )
                ).scalars().first()
                assert official_source is not None
                assert official_source.title == "<b>Fixture Source Office</b>"
                assert official_source.url == "https://source.example.test.invalid/program/fixture-001"
                assert official_source.is_verified is True
                assert official_source.last_checked_at.date().isoformat() == checked_date
                audit = (
                    await session.execute(
                        select(ModerationAuditEvent)
                        .where(
                            ModerationAuditEvent.subject_type == "opportunity_intake_candidate",
                            ModerationAuditEvent.subject_id == candidate_id,
                            ModerationAuditEvent.new_status == "listed",
                        )
                        .order_by(ModerationAuditEvent.id.desc())
                    )
                ).scalars().first()
                assert audit is not None and audit.actor == "admin:qa-admin"
                assert "explicitly_approved" in audit.reason
                approval_snapshot = json.loads(audit.subject_text_snapshot)
                assert approval_snapshot["approved_opportunity"]["name"] == opportunity.name
                assert approval_snapshot["approved_opportunity"]["description"]["length"] == len(opportunity.description)
                assert approval_snapshot["source_checked_at"].startswith(checked_date)

            # Only after the audited decision do public routes include the listing and
            # its approved report. Hostile text remains escaped in public HTML.
            listed = await client.get("/opportunities")
            assert listed.status_code == 200
            assert "Private Fixture Award" in listed.text
            detail = await client.get(f"/opportunities/{opportunity_slug}")
            assert detail.status_code == 200
            assert "<script>alert('fixture')</script>" not in detail.text
            assert "&lt;script&gt;alert(&#39;fixture&#39;)&lt;/script&gt;" in detail.text
            assert "Unverified" in detail.text
            assert "Fixture Source Office" in detail.text
            assert "<b>Fixture Source Office</b>" not in detail.text
            public_report_archive = await client.get("/community/reports")
            assert public_report_archive.status_code == 200
            assert "Synthetic report tied to a private QA listing" in public_report_archive.text
            feedback_after = await client.get("/feedback", params={"kind": "dispute"})
            assert "Private Fixture Award" in feedback_after.text

            # A refreshed permission snapshot with unchanged source content still
            # requires review, and the fresh staging pass updates the snapshot so
            # an administrator can explicitly reapprove it.
            async with sessions() as session:
                source_record = (
                    await session.execute(
                        select(OpportunityIntakeSource).where(
                            OpportunityIntakeSource.source_key == "synthetic-fixture"
                        )
                    )
                ).scalars().first()
                source_record.permission_reference = "synthetic written-permission fixture ref QA-REFRESHED"
                source_record.terms_reviewed_at = utcnow() - timedelta(days=1)
                source_record.terms_reviewed_by = "qa-reviewer-refresh"
                session.add(source_record)
                await session.flush()
                refreshed_candidate = await stage_fetched_candidate(
                    session,
                    fixture_payload(category_id),
                    now=utcnow() + timedelta(minutes=1),
                )
                assert refreshed_candidate.id == candidate_id
                assert refreshed_candidate.status == "needs_re_review"
                assert refreshed_candidate.permission_reference.endswith("QA-REFRESHED")
                assert refreshed_candidate.terms_reviewed_by == "qa-reviewer-refresh"
                assert refreshed_candidate.content_hash == refreshed_candidate.approved_content_hash
                permission_event = (
                    await session.execute(
                        select(ModerationAuditEvent)
                        .where(
                            ModerationAuditEvent.subject_type == "opportunity_intake_candidate",
                            ModerationAuditEvent.subject_id == candidate_id,
                            ModerationAuditEvent.reason == "source_permission_snapshot_changed_requires_human_review",
                        )
                        .order_by(ModerationAuditEvent.id.desc())
                    )
                ).scalars().first()
                assert permission_event is not None
                assert "QA-REFRESHED" in permission_event.subject_text_snapshot
                await session.commit()
            assert (await client.get(f"/opportunities/{opportunity_slug}")).status_code == 200
            permission_reapproval = await client.post(
                f"{settings.admin_url_prefix}/fetch-review/{candidate_id}/approve",
                data={
                    "csrf_token": csrf_token,
                    "source_last_checked_date": checked_date,
                    "confirm_source_current": "yes",
                    "confirm_draft_reviewed": "yes",
                },
            )
            assert permission_reapproval.status_code == 303, permission_reapproval.text

            # A later fixture fetch may update the candidate, but never overwrites the
            # public Opportunity. It returns the candidate to human re-review.
            updated_payload = fixture_payload(
                category_id,
                title="Updated Synthetic Fixture Award",
                description="Updated fixture description; never copied over automatically.",
                eligibility_text="Source-stated eligibility changed in fixture.",
            )
            async with sessions() as session:
                updated_candidate = await stage_fetched_candidate(
                    session, updated_payload, now=utcnow() + timedelta(hours=2)
                )
                assert updated_candidate.id == candidate_id
                assert updated_candidate.status == "needs_re_review"
                assert updated_candidate.approved_content_hash != updated_candidate.content_hash
                unchanged_opportunity = await session.get(Opportunity, opportunity_id)
                assert unchanged_opportunity.name == "<img src=x onerror=alert(1)> Private Fixture Award"
                assert unchanged_opportunity.description == "Synthetic <script>alert('fixture')</script> opportunity details."
                await session.commit()
            still_old = await client.get(f"/opportunities/{opportunity_slug}")
            assert still_old.status_code == 200
            assert "Updated Synthetic Fixture Award" not in still_old.text

            # Admin intentionally edits the private/current draft text, then performs
            # a second explicit review before that changed content is public.
            async with sessions() as session:
                current_opportunity = await session.get(Opportunity, opportunity_id)
                current_opportunity.name = "Updated Synthetic Fixture Award"
                current_opportunity.description = "Admin-reviewed fixture description."
                session.add(current_opportunity)
                await session.commit()
            reapproval = await client.post(
                f"{settings.admin_url_prefix}/fetch-review/{candidate_id}/approve",
                data={
                    "csrf_token": csrf_token,
                    "source_last_checked_date": checked_date,
                    "confirm_source_current": "yes",
                    "confirm_draft_reviewed": "yes",
                },
            )
            assert reapproval.status_code == 303, reapproval.text
            updated_public = await client.get(f"/opportunities/{opportunity_slug}")
            assert updated_public.status_code == 200
            assert "Updated Synthetic Fixture Award" in updated_public.text
            assert "Admin-reviewed fixture description." in updated_public.text
            async with sessions() as session:
                latest_approval = (
                    await session.execute(
                        select(ModerationAuditEvent)
                        .where(
                            ModerationAuditEvent.subject_type == "opportunity_intake_candidate",
                            ModerationAuditEvent.subject_id == candidate_id,
                            ModerationAuditEvent.new_status == "listed",
                        )
                        .order_by(ModerationAuditEvent.id.desc())
                    )
                ).scalars().first()
                approved_snapshot = json.loads(latest_approval.subject_text_snapshot)
                assert approved_snapshot["approved_opportunity"]["name"] == "Updated Synthetic Fixture Award"
                assert approved_snapshot["approved_opportunity"]["description"]["length"] == len(
                    "Admin-reviewed fixture description."
                )

            # Closed source state hides even a previously approved listing; a closed
            # item cannot be re-approved. A reasoned expired decision is audited.
            closed_payload = fixture_payload(
                category_id,
                title="Updated Synthetic Fixture Award",
                description="The source fixture is now closed.",
                source_status="Applications closed",
                source_status_state="closed",
            )
            async with sessions() as session:
                closed_candidate = await stage_fetched_candidate(
                    session, closed_payload, now=utcnow() + timedelta(hours=3)
                )
                assert closed_candidate.id == candidate_id
                assert closed_candidate.status == "needs_re_review"
                assert closed_candidate.source_status_state == "closed"
                assert closed_candidate.source_closed_at is not None
                await session.commit()
            assert (await client.get(f"/opportunities/{opportunity_slug}")).status_code == 404
            closed_approval = await client.post(
                f"{settings.admin_url_prefix}/fetch-review/{candidate_id}/approve",
                data={
                    "csrf_token": csrf_token,
                    "source_last_checked_date": checked_date,
                    "confirm_source_current": "yes",
                    "confirm_draft_reviewed": "yes",
                },
            )
            assert closed_approval.status_code == 409

            # A later open fetch updates source state but cannot undo the durable
            # withdrawal; only explicit reapproval restores the public listing.
            reopened_payload = fixture_payload(
                category_id,
                title="Updated Synthetic Fixture Award",
                description="The source fixture has reopened; admin review is still required.",
                source_status="Open again",
                source_status_state="open",
            )
            async with sessions() as session:
                reopened_candidate = await stage_fetched_candidate(
                    session, reopened_payload, now=utcnow() + timedelta(hours=4)
                )
                assert reopened_candidate.id == candidate_id
                assert reopened_candidate.status == "needs_re_review"
                assert reopened_candidate.source_status_state == "open"
                assert reopened_candidate.source_closed_at is not None
                await session.commit()
            assert (await client.get(f"/opportunities/{opportunity_slug}")).status_code == 404
            reopened_approval = await client.post(
                f"{settings.admin_url_prefix}/fetch-review/{candidate_id}/approve",
                data={
                    "csrf_token": csrf_token,
                    "source_last_checked_date": checked_date,
                    "confirm_source_current": "yes",
                    "confirm_draft_reviewed": "yes",
                },
            )
            assert reopened_approval.status_code == 303, reopened_approval.text
            async with sessions() as session:
                reapproved_after_reopen = await session.get(OpportunityIntakeCandidate, candidate_id)
                assert reapproved_after_reopen.status == "listed"
                assert reapproved_after_reopen.source_closed_at is None
            assert (await client.get(f"/opportunities/{opportunity_slug}")).status_code == 200

            # A second closure creates a fresh review item so the reasoned expiry
            # decision is also exercised on a previously listed opportunity.
            async with sessions() as session:
                closed_again = await stage_fetched_candidate(
                    session,
                    fixture_payload(
                        category_id,
                        title="Updated Synthetic Fixture Award",
                        description="Source closed again after explicit reapproval.",
                        source_status="Applications closed again",
                        source_status_state="closed",
                    ),
                    now=utcnow() + timedelta(hours=5),
                )
                assert closed_again.id == candidate_id
                assert closed_again.status == "needs_re_review"
                assert closed_again.source_closed_at is not None
                await session.commit()
            assert (await client.get(f"/opportunities/{opportunity_slug}")).status_code == 404

            expired = await client.post(
                f"{settings.admin_url_prefix}/fetch-review/{candidate_id}/decision",
                data={
                    "csrf_token": csrf_token,
                    "decision": "expired",
                    "reason": "The prior source closure triggered withdrawal; expire this listing until a new review is warranted.",
                },
            )
            assert expired.status_code == 303
            async with sessions() as session:
                expired_candidate = await session.get(OpportunityIntakeCandidate, candidate_id)
                assert expired_candidate.status == "expired"
                assert expired_candidate.public_approved_at is not None
                expired_audit = (
                    await session.execute(
                        select(ModerationAuditEvent).where(
                            ModerationAuditEvent.subject_type == "opportunity_intake_candidate",
                            ModerationAuditEvent.subject_id == candidate_id,
                            ModerationAuditEvent.new_status == "expired",
                        )
                    )
                ).scalars().first()
                assert expired_audit is not None
                assert expired_audit.actor == "admin:qa-admin"
                assert "closure" in expired_audit.reason

            # Missing minimum source text remains queued without a linked Opportunity;
            # an admin can create a private linked draft but cannot publish it directly.
            incomplete_payload = fixture_payload(
                None,
                source_record_id="fixture-record-missing-text",
                title="",
                description="",
                source_url="https://source.example.test.invalid/program/incomplete",
                destination_url="https://apply.example.test.invalid/program/incomplete",
                eligibility_text=None,
                deadline_text=None,
                deadline_timezone=None,
                source_status=None,
                source_status_state="unknown",
                is_free=None,
                requires_deposit=None,
                requires_kyc=None,
            )
            async with sessions() as session:
                incomplete = await stage_fetched_candidate(session, incomplete_payload)
                assert incomplete.status == "queued"
                assert incomplete.linked_opportunity_id is None
                incomplete_id = incomplete.id
                await session.commit()
            create_draft = await client.post(
                f"{settings.admin_url_prefix}/fetch-review/{incomplete_id}/create-draft",
                data={
                    "csrf_token": csrf_token,
                    "title": "Admin Completed Fixture Draft",
                    "description": "Human supplied the minimum review text.",
                    "category_id": str(category_id),
                },
            )
            assert create_draft.status_code == 303, create_draft.text
            async with sessions() as session:
                completed_candidate = await session.get(OpportunityIntakeCandidate, incomplete_id)
                completed_opportunity = await session.get(Opportunity, completed_candidate.linked_opportunity_id)
                assert completed_candidate.status == "draft_created"
                assert completed_opportunity.status == OpportunityStatus.NEEDS_VERIFICATION
                assert completed_opportunity.verification_status == VerificationStatus.UNVERIFIED
                assert (await session.scalar(
                    select(Opportunity.id)
                    .where(Opportunity.id == completed_opportunity.id)
                    .where(public_opportunity_clause(Opportunity.id))
                )) is None

            # A duplicate decision requires a target; every terminal decision is audited.
            async with sessions() as session:
                completed_candidate = await session.get(OpportunityIntakeCandidate, incomplete_id)
                try:
                    await record_candidate_outcome(
                        session,
                        completed_candidate,
                        admin=admin,
                        decision="duplicate",
                        reason="Synthetic duplicate fixture.",
                    )
                except IntakePolicyError as exc:
                    assert "duplicates" in str(exc)
                else:
                    raise AssertionError("Duplicate decision passed without a target candidate.")
                await session.rollback()

            duplicate_response = await client.post(
                f"{settings.admin_url_prefix}/fetch-review/{incomplete_id}/decision",
                data={
                    "csrf_token": csrf_token,
                    "decision": "duplicate",
                    "reason": "Same fixture program as the earlier reviewed candidate.",
                    "duplicate_of_candidate_id": str(candidate_id),
                },
            )
            assert duplicate_response.status_code == 303, duplicate_response.text
            async with sessions() as session:
                duplicate_candidate = await session.get(OpportunityIntakeCandidate, incomplete_id)
                assert duplicate_candidate.status == "duplicate"
                assert duplicate_candidate.duplicate_of_candidate_id == candidate_id
                duplicate_audit = (
                    await session.execute(
                        select(ModerationAuditEvent).where(
                            ModerationAuditEvent.subject_type == "opportunity_intake_candidate",
                            ModerationAuditEvent.subject_id == incomplete_id,
                            ModerationAuditEvent.new_status == "duplicate",
                        )
                    )
                ).scalars().first()
                assert duplicate_audit is not None
                assert "Same fixture program" in duplicate_audit.reason

            # Rejection also requires a reason and leaves a queued candidate private.
            rejected_payload = fixture_payload(
                None,
                source_record_id="fixture-record-reject",
                title="",
                description="",
                source_url="https://source.example.test.invalid/program/rejected",
                destination_url="https://apply.example.test.invalid/program/rejected",
                eligibility_text=None,
                deadline_text=None,
                deadline_timezone=None,
                source_status=None,
                source_status_state="unknown",
                is_free=None,
                requires_deposit=None,
                requires_kyc=None,
            )
            async with sessions() as session:
                rejected_candidate = await stage_fetched_candidate(session, rejected_payload)
                rejected_id = rejected_candidate.id
                await session.commit()
            rejected_response = await client.post(
                f"{settings.admin_url_prefix}/fetch-review/{rejected_id}/decision",
                data={
                    "csrf_token": csrf_token,
                    "decision": "rejected",
                    "reason": "Synthetic fixture is not suitable for listing.",
                },
            )
            assert rejected_response.status_code == 303, rejected_response.text
            async with sessions() as session:
                rejected_candidate = await session.get(OpportunityIntakeCandidate, rejected_id)
                assert rejected_candidate.status == "rejected"
                rejected_audit = (
                    await session.execute(
                        select(ModerationAuditEvent).where(
                            ModerationAuditEvent.subject_type == "opportunity_intake_candidate",
                            ModerationAuditEvent.subject_id == rejected_id,
                            ModerationAuditEvent.new_status == "rejected",
                        )
                    )
                ).scalars().first()
                assert rejected_audit is not None
                assert "not suitable" in rejected_audit.reason

            # Without a stable source record ID, mutable titles are not part of
            # the fallback identity; edits update one candidate for review.
            fallback_payload = fixture_payload(
                category_id,
                source_record_id=None,
                title="Fallback Identity Fixture One",
                description="Initial fixture text.",
                source_url="https://source.example.test.invalid/program/fallback",
                destination_url="https://apply.example.test.invalid/program/fallback",
            )
            async with sessions() as session:
                fallback_candidate = await stage_fetched_candidate(session, fallback_payload)
                fallback_id = fallback_candidate.id
                fallback_opportunity_id = fallback_candidate.linked_opportunity_id
                changed_fallback = await stage_fetched_candidate(
                    session,
                    fixture_payload(
                        category_id,
                        source_record_id=None,
                        title="Fallback Identity Fixture Two",
                        description="Changed fixture text; keep the same identity.",
                        source_url="https://source.example.test.invalid/program/fallback",
                        destination_url="https://apply.example.test.invalid/program/fallback",
                    ),
                )
                assert changed_fallback.id == fallback_id
                assert changed_fallback.status == "draft_needs_review"
                unchanged_fallback_opportunity = await session.get(
                    Opportunity, fallback_opportunity_id
                )
                assert unchanged_fallback_opportunity.name == "Fallback Identity Fixture One"
                await session.commit()

        print("PASS: generic intake staging, private visibility, explicit admin review, audit, deduplication, change handling, and offline security fixtures")
    finally:
        app.dependency_overrides.pop(get_session, None)
        app.dependency_overrides.pop(current_admin, None)
        await engine.dispose()
        settings.generic_intake_queue_enabled = original_flag
        settings.accounts_enabled = original_accounts


if __name__ == "__main__":
    asyncio.run(main())
