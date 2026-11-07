"""Route/template smoke test for private discovery drafts and public review states.

Uses an in-memory SQLite database and never calls Grants.gov.
"""
import asyncio
from datetime import timedelta
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine, AsyncSession
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel

from app.main import app
from app.config import settings
from app.routes.admin_discovery import _candidate_meets_worthwhile_criteria
from app.database import get_session
from app.models import (
    AdminUser,
    Category,
    ModerationAuditEvent,
    Opportunity,
    OpportunityStatus,
    VerificationStatus,
)
from app.services.auth import current_admin
from app.services.csrf import CSRF_COOKIE_NAME, create_csrf_nonce, generate_csrf_token
from app.models.opportunity_discovery import (
    OpportunityDiscoveryCandidate,
    OpportunityDiscoveryControl,
    OpportunityDiscoveryRun,
    OpportunityDiscoverySeenKey,
    OpportunityDiscoverySource,
)
from app.models.types import utcnow


async def main() -> None:
    original_settings = {
        "app_env": settings.app_env,
        "discovery_retention_enabled": settings.discovery_retention_enabled,
        "opportunity_discovery_enabled": settings.opportunity_discovery_enabled,
        "discovery_database_url": settings.discovery_database_url,
        "discovery_fingerprint_key": settings.discovery_fingerprint_key,
        "discovery_contact_url": settings.discovery_contact_url,
    }
    settings.app_env = "development"
    settings.discovery_retention_enabled = False
    settings.opportunity_discovery_enabled = True
    settings.discovery_database_url = "postgresql+asyncpg://radar_discovery_collector:test@db.example/radar"
    settings.discovery_fingerprint_key = "qa-only-fingerprint-key-longer-than-32-chars"
    settings.discovery_contact_url = "https://radar.example/privacy"
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    sessions = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with engine.begin() as connection:
        await connection.run_sync(SQLModel.metadata.create_all)

    async with sessions() as session:
        category = Category(name="Grant", slug="grant", description="Grants")
        session.add(category)
        source = OpportunityDiscoverySource(
            source_key="grants-gov",
            name="Grants.gov",
            api_base_url="https://api.grants.gov",
            terms_url="https://grants.gov/api/terms-conditions",
            docs_url="https://grants.gov/api/api-guide",
            enabled=True,
            terms_reviewed_at=utcnow(),
            terms_reviewed_by="qa-admin",
        )
        control = OpportunityDiscoveryControl(
            id=1,
            global_enabled=True,
            privacy_notice_confirmed=True,
            retention_policy_confirmed=True,
            audience_gate_confirmed=True,
            min_explicit_non_us_share=0.20,
            updated_at=utcnow(),
            updated_by="qa-admin",
        )
        session.add_all([source, control])
        await session.flush()
        opportunity = Opportunity(
            name="Private Grant Draft",
            slug="private-grant-draft",
            description="Unlisted QA draft.",
            official_url="https://www.grants.gov/search-results-detail/12345",
            category_id=category.id,
            status=OpportunityStatus.NEEDS_VERIFICATION,
            verification_status=VerificationStatus.UNVERIFIED,
            is_free=False,
        )
        session.add(opportunity)
        await session.flush()
        candidate = OpportunityDiscoveryCandidate(
            source_id=source.id,
            source_record_id="12345",
            fingerprint="a" * 64,
            content_hash="grantsgov-v1:" + "b" * 64,
            title="Private Grant Draft",
            source_url="https://www.grants.gov/search-results-detail/12345",
            destination_url="https://www.grants.gov/search-results-detail/12345",
            destination_host="www.grants.gov",
            effective_host="www.grants.gov",
            applicant_types=[{"id": "21", "description": "Individuals"}],
            is_explicit_non_us=True,
            is_individual_eligible=True,
            source_status="posted",
            status="draft_created",
            linked_opportunity_id=opportunity.id,
            first_seen_at=utcnow(),
            last_checked_at=utcnow(),
        )
        # The predeclared 50% numerator requires source-stated non-U.S.
        # eligibility, official Grants.gov destination, future/unknown deadline,
        # and a grant-category draft/list decision.
        assert _candidate_meets_worthwhile_criteria(candidate)
        candidate.is_explicit_non_us = False
        assert not _candidate_meets_worthwhile_criteria(candidate)
        candidate.is_explicit_non_us = True
        candidate.destination_url = "https://example.invalid/opportunity"
        assert not _candidate_meets_worthwhile_criteria(candidate)
        candidate.destination_url = candidate.source_url
        session.add(candidate)
        await session.commit()
        source_id_value = source.id
        opportunity_id = opportunity.id
        candidate_id = candidate.id
        content_hash = candidate.content_hash
        approved_url = candidate.destination_url

    async def override_session():
        async with sessions() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[current_admin] = lambda: AdminUser(
        id=1, username="qa-admin", password_hash="unused"
    )
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            dashboard = await client.get(f"{settings.admin_url_prefix}/opportunity-discovery")
            assert dashboard.status_code == 200, dashboard.text[:800]
            assert "Manual request queue" in dashboard.text
            assert "Worker not connected" in dashboard.text
            assert "Queueing does not start collection" in dashboard.text
            assert "Retention preview" in dashboard.text
            assert "Machine events, created" in dashboard.text
            assert "Terminal runs missing finished time" in dashboard.text
            assert "Pending review queue" in dashboard.text

            csrf_nonce = create_csrf_nonce()
            client.cookies.set(CSRF_COOKIE_NAME, csrf_nonce)
            csrf_token = generate_csrf_token(csrf_nonce)

            # Admin request only queues. It records requester/cap/expiry, does
            # not dispatch the worker, permits one active request, and supports
            # a CSRF-protected queued-only cancellation.
            queued_response = await client.post(
                f"{settings.admin_url_prefix}/opportunity-discovery/run",
                data={"csrf_token": csrf_token},
            )
            assert queued_response.status_code == 303, queued_response.text[:500]
            queued_location = queued_response.headers["location"]
            request_id = int(parse_qs(urlparse(queued_location).query)["run"][0])
            queued_dashboard = await client.get(queued_location)
            assert "Queued. Worker not connected. An operator must run it." in queued_dashboard.text
            assert "collection has not started" in queued_dashboard.text
            async with sessions() as session:
                queued_request = await session.get(OpportunityDiscoveryRun, request_id)
                assert queued_request is not None
                assert queued_request.status == "queued"
                assert queued_request.requested_by == "qa-admin"
                assert queued_request.requested_limit == 20
                assert (queued_request.expires_at - queued_request.requested_at).total_seconds() == 24 * 60 * 60

            duplicate_response = await client.post(
                f"{settings.admin_url_prefix}/opportunity-discovery/run",
                data={"csrf_token": csrf_token},
            )
            assert duplicate_response.status_code == 409
            cancel_response = await client.post(
                f"{settings.admin_url_prefix}/opportunity-discovery/runs/{request_id}/cancel",
                data={"csrf_token": csrf_token},
            )
            assert cancel_response.status_code == 303
            async with sessions() as session:
                cancelled_request = await session.get(OpportunityDiscoveryRun, request_id)
                assert cancelled_request.status == "cancelled"
                audit = (
                    await session.execute(
                        select(ModerationAuditEvent).where(
                            ModerationAuditEvent.subject_type == "opportunity_discovery_run",
                            ModerationAuditEvent.subject_id == request_id,
                            ModerationAuditEvent.new_status == "cancelled",
                        )
                    )
                ).scalars().first()
                assert audit is not None and audit.actor == "admin:qa-admin"

            # A below-threshold source pauses on the sample day. The one extra
            # capped request is available only on a later day, requires explicit
            # admin authorization and a note, and cannot be used twice.
            async with sessions() as session:
                source = await session.get(OpportunityDiscoverySource, source_id_value)
                sample_at = utcnow()
                sample_run = OpportunityDiscoveryRun(
                    source_id=source_id_value,
                    status="completed",
                    requested_at=sample_at,
                    requested_by="qa-operator",
                    expires_at=sample_at + timedelta(hours=24),
                    started_at=sample_at,
                    finished_at=sample_at,
                    requested_limit=20,
                    parser_version="grantsgov-v1",
                    counters={
                        "cumulative_unique_parseable": 20,
                        "cumulative_explicit_non_us": 3,
                    },
                )
                session.add(sample_run)
                session.add_all(
                    [
                        OpportunityDiscoverySeenKey(
                            source_id=source_id_value,
                            fingerprint=f"{index:064x}",
                            is_explicit_non_us=index < 3,
                            is_individual_eligible=False,
                            is_ambiguous=False,
                        )
                        for index in range(20)
                    ]
                )
                await session.commit()
                sample_run_id = sample_run.id

            same_day_response = await client.post(
                f"{settings.admin_url_prefix}/opportunity-discovery/run",
                data={"csrf_token": csrf_token},
            )
            assert same_day_response.status_code == 409
            assert "different UTC day" in same_day_response.text
            same_day_dashboard = await client.get(
                f"{settings.admin_url_prefix}/opportunity-discovery"
            )
            assert "The source is paused below 20" in same_day_dashboard.text

            async with sessions() as session:
                sample_run = await session.get(OpportunityDiscoveryRun, sample_run_id)
                sample_run.requested_at = utcnow() - timedelta(days=2)
                sample_run.started_at = sample_run.requested_at
                sample_run.finished_at = sample_run.requested_at
                sample_run.expires_at = sample_run.requested_at + timedelta(hours=24)
                session.add(sample_run)
                await session.commit()

            extra_run_dashboard = await client.get(
                f"{settings.admin_url_prefix}/opportunity-discovery"
            )
            assert "One extra capped run is available" in extra_run_dashboard.text
            unauthorized_extra = await client.post(
                f"{settings.admin_url_prefix}/opportunity-discovery/run",
                data={"csrf_token": csrf_token},
            )
            assert unauthorized_extra.status_code == 409
            invalid_note_extra = await client.post(
                f"{settings.admin_url_prefix}/opportunity-discovery/run",
                data={
                    "csrf_token": csrf_token,
                    "authorize_extra_audience_run": "1",
                    "audience_review_note": "Reviewed.",
                },
            )
            assert invalid_note_extra.status_code == 422
            authorization_note = "Reviewed 20-record sample: 3 records explicitly support non-U.S. applicants."
            authorized_extra = await client.post(
                f"{settings.admin_url_prefix}/opportunity-discovery/run",
                data={
                    "csrf_token": csrf_token,
                    "authorize_extra_audience_run": "1",
                    "audience_review_note": authorization_note,
                },
            )
            assert authorized_extra.status_code == 303, authorized_extra.text[:500]
            extra_location = authorized_extra.headers["location"]
            extra_run_id = int(parse_qs(urlparse(extra_location).query)["run"][0])
            async with sessions() as session:
                extra_run = await session.get(OpportunityDiscoveryRun, extra_run_id)
                assert extra_run.audience_review_override is True
                authorization_audit = (
                    await session.execute(
                        select(ModerationAuditEvent).where(
                            ModerationAuditEvent.subject_type == "opportunity_discovery_run",
                            ModerationAuditEvent.subject_id == extra_run_id,
                            ModerationAuditEvent.reason == "audience_one_time_extra_run_authorized",
                        )
                    )
                ).scalars().first()
                assert authorization_audit is not None
                assert authorization_audit.actor == "admin:qa-admin"
                assert authorization_note in authorization_audit.subject_text_snapshot
                extra_run.status = "completed"
                extra_run.started_at = utcnow()
                extra_run.finished_at = utcnow()
                extra_run.counters = {
                    "cumulative_unique_parseable": 20,
                    "cumulative_explicit_non_us": 3,
                }
                session.add(extra_run)
                await session.commit()
            second_extra_response = await client.post(
                f"{settings.admin_url_prefix}/opportunity-discovery/run",
                data={
                    "csrf_token": csrf_token,
                    "authorize_extra_audience_run": "1",
                    "audience_review_note": authorization_note,
                },
            )
            assert second_extra_response.status_code == 409
            final_no_go_dashboard = await client.get(
                f"{settings.admin_url_prefix}/opportunity-discovery"
            )
            assert "final no-go" in final_no_go_dashboard.text

            # Exercise the real review/publication endpoints: approving a
            # candidate first creates a private draft, and only a separate
            # human status change makes it publicly visible.

            # Source changes on a private draft remain private and can only be
            # acknowledged back into the draft state (never directly listed).
            async with sessions() as session:
                private_candidate = await session.get(OpportunityDiscoveryCandidate, candidate_id)
                private_opportunity = await session.get(Opportunity, opportunity_id)
                private_candidate.status = "draft_needs_review"
                private_candidate.title = "Private Grant Draft Updated"
                private_candidate.source_status = "posted"
                private_candidate.content_hash = "grantsgov-v1:" + "c" * 64
                private_opportunity.name = private_candidate.title
                session.add_all([private_candidate, private_opportunity])
                await session.commit()
            changed_draft_dashboard = await client.get(
                f"{settings.admin_url_prefix}/opportunity-discovery"
            )
            assert changed_draft_dashboard.status_code == 200
            assert "Acknowledge; keep unlisted" in changed_draft_dashboard.text
            draft_ack_response = await client.post(
                f"{settings.admin_url_prefix}/opportunity-discovery/candidates/{candidate_id}/draft-update-reviewed",
                data={
                    "csrf_token": csrf_token,
                    "review_minutes": "2",
                    "confirm_current_draft": "1",
                },
            )
            assert draft_ack_response.status_code == 303, draft_ack_response.text[:500]
            async with sessions() as session:
                private_candidate = await session.get(OpportunityDiscoveryCandidate, candidate_id)
                assert private_candidate.status == "draft_created"
                assert private_candidate.approved_content_hash is None

            async with sessions() as session:
                pending = OpportunityDiscoveryCandidate(
                    source_id=source_id_value,
                    source_record_id="23456",
                    fingerprint="d" * 64,
                    content_hash="grantsgov-v1:" + "e" * 64,
                    title="Human Approved QA Grant",
                    source_url="https://www.grants.gov/search-results-detail/23456",
                    destination_url="https://www.grants.gov/search-results-detail/23456",
                    destination_host="www.grants.gov",
                    effective_host="www.grants.gov",
                    applicant_types=[{"id": "21", "description": "Individuals"}],
                    is_explicit_non_us=True,
                    is_individual_eligible=True,
                    source_status="posted",
                    status="pending",
                    first_seen_at=utcnow(),
                    last_checked_at=utcnow(),
                )
                session.add(pending)
                await session.commit()
                pending_id = pending.id

            review_response = await client.post(
                f"{settings.admin_url_prefix}/opportunity-discovery/candidates/{pending_id}/draft",
                data={"csrf_token": csrf_token, "review_minutes": "4"},
            )
            assert review_response.status_code == 303, review_response.text[:500]
            async with sessions() as session:
                pending = await session.get(OpportunityDiscoveryCandidate, pending_id)
                assert pending.status == "draft_created"
                approved_draft_id = pending.linked_opportunity_id
                approved_draft = await session.get(Opportunity, approved_draft_id)
                approved_slug = approved_draft.slug
                assert approved_draft.status == OpportunityStatus.NEEDS_VERIFICATION
                assert "not an endorsement" in approved_draft.description

            response = await client.get(f"/opportunities/{approved_slug}")
            assert response.status_code == 404
            publish_response = await client.post(
                f"{settings.admin_url_prefix}/opportunities/{approved_draft_id}/status",
                data={"csrf_token": csrf_token, "new_status": "active"},
            )
            assert publish_response.status_code == 303, publish_response.text[:500]
            async with sessions() as session:
                pending = await session.get(OpportunityDiscoveryCandidate, pending_id)
                assert pending.status == "listed"
                assert pending.approved_content_hash == pending.content_hash
                approved_slug = (await session.get(Opportunity, approved_draft_id)).slug
            response = await client.get(f"/opportunities/{approved_slug}")
            assert response.status_code == 200
            assert "Listed after review" in response.text
            assert "Date found:" in response.text
            assert "https://www.grants.gov/search-results-detail/23456" in response.text
            listing_response = await client.get("/opportunities")
            assert listing_response.status_code == 200
            assert "Grants.gov · Found" in listing_response.text
            assert "last checked" in listing_response.text
            assert "This product uses the Grants.gov API but is not endorsed or certified by the U.S. Department of Health and Human Services." in listing_response.text

            # Re-review restores only the changed, still-posted source record.
            async with sessions() as session:
                pending = await session.get(OpportunityDiscoveryCandidate, pending_id)
                pending.content_hash = "grantsgov-v1:" + "f" * 64
                pending.status = "needs_re_review"
                pending.source_status = "closed"
                session.add(pending)
                await session.commit()
            closed_review_dashboard = await client.get(
                f"{settings.admin_url_prefix}/opportunity-discovery"
            )
            assert closed_review_dashboard.status_code == 200
            assert "The source is closed" in closed_review_dashboard.text
            assert "Re-review and restore link" not in closed_review_dashboard.text
            closed_re_review_response = await client.post(
                f"{settings.admin_url_prefix}/opportunity-discovery/candidates/{pending_id}/re-review",
                data={
                    "csrf_token": csrf_token,
                    "review_minutes": "2",
                    "confirm_current_listing": "1",
                },
            )
            assert closed_re_review_response.status_code == 409
            async with sessions() as session:
                pending = await session.get(OpportunityDiscoveryCandidate, pending_id)
                assert pending.status == "needs_re_review"
                pending.source_status = "posted"
                session.add(pending)
                await session.commit()
            re_review_response = await client.post(
                f"{settings.admin_url_prefix}/opportunity-discovery/candidates/{pending_id}/re-review",
                data={
                    "csrf_token": csrf_token,
                    "review_minutes": "2",
                    "confirm_current_listing": "1",
                },
            )
            assert re_review_response.status_code == 303, re_review_response.text[:500]
            async with sessions() as session:
                pending = await session.get(OpportunityDiscoveryCandidate, pending_id)
                assert pending.status == "listed"
                assert pending.approved_content_hash == pending.content_hash

            # QA retention remains disabled and cannot mutate the candidate.
            retention_response = await client.post(
                f"{settings.admin_url_prefix}/opportunity-discovery/retention/apply",
                data={"csrf_token": csrf_token, "confirm_backup_and_apply": "1"},
            )
            assert retention_response.status_code == 409
            async with sessions() as session:
                pending = await session.get(OpportunityDiscoveryCandidate, pending_id)
                assert pending.status == "listed"

            rejection_response = await client.post(
                f"{settings.admin_url_prefix}/opportunity-discovery/candidates/{pending_id}/reject",
                data={
                    "csrf_token": csrf_token,
                    "reason_code": "outdated",
                    "review_minutes": "1",
                },
            )
            assert rejection_response.status_code == 303, rejection_response.text[:500]
            async with sessions() as session:
                pending = await session.get(OpportunityDiscoveryCandidate, pending_id)
                assert pending.status == "rejected"
                assert pending.source_record_id is None
                assert pending.title == "[content removed]"
                audit_events = (
                    await session.execute(
                        select(ModerationAuditEvent).where(
                            ModerationAuditEvent.subject_id == pending_id,
                            ModerationAuditEvent.subject_type == "opportunity_discovery_candidate",
                        )
                    )
                ).scalars().all()
                assert any(event.new_status == "rejected" and event.reason == "outdated" for event in audit_events)
            response = await client.get(f"/opportunities/{approved_slug}")
            assert response.status_code == 404

            response = await client.get("/opportunities")
            assert response.status_code == 200, response.text[:500]
            assert "Private Grant Draft" not in response.text

            response = await client.get("/opportunities/private-grant-draft")
            assert response.status_code == 404

            # A changed previously published item is visible, but its external
            # destination must be disabled while human re-review is pending.
            async with sessions() as session:
                candidate = await session.get(OpportunityDiscoveryCandidate, candidate_id)
                opportunity = await session.get(Opportunity, opportunity_id)
                candidate.status = "needs_re_review"
                candidate.approved_content_hash = "grantsgov-v1:" + "c" * 64
                opportunity.status = OpportunityStatus.ACTIVE
                session.add_all([candidate, opportunity])
                await session.commit()

            response = await client.get("/opportunities")
            assert response.status_code == 200
            assert "Private Grant Draft" in response.text
            assert "Changed since review" in response.text

            response = await client.get("/opportunities/private-grant-draft")
            assert response.status_code == 200, response.text[:500]
            assert "Outbound link disabled pending human review." in response.text
            assert "not endorsed or certified by the U.S. Department of Health and Human Services" in response.text
            assert f'href="{approved_url}"' not in response.text

            # Only a human-approved listed state with matching hash restores the
            # source link on the public page.
            async with sessions() as session:
                candidate = await session.get(OpportunityDiscoveryCandidate, candidate_id)
                candidate.status = "listed"
                candidate.approved_content_hash = candidate.content_hash
                candidate.approved_destination_url = approved_url
                candidate.approved_destination_host = "www.grants.gov"
                candidate.approved_effective_host = "www.grants.gov"
                session.add(candidate)
                await session.commit()

            response = await client.get("/opportunities/private-grant-draft")
            assert response.status_code == 200
            assert "Listed after review" in response.text
            assert f'href="{approved_url}"' in response.text

            # A human-rejected discovery listing is no longer publicly routable.
            async with sessions() as session:
                candidate = await session.get(OpportunityDiscoveryCandidate, candidate_id)
                candidate.status = "rejected"
                session.add(candidate)
                await session.commit()
            response = await client.get("/opportunities/private-grant-draft")
            assert response.status_code == 404
    finally:
        app.dependency_overrides.pop(get_session, None)
        app.dependency_overrides.pop(current_admin, None)
        await engine.dispose()
        settings.app_env = original_settings["app_env"]
        settings.discovery_retention_enabled = original_settings["discovery_retention_enabled"]
        settings.opportunity_discovery_enabled = original_settings["opportunity_discovery_enabled"]
        settings.discovery_database_url = original_settings["discovery_database_url"]
        settings.discovery_fingerprint_key = original_settings["discovery_fingerprint_key"]
        settings.discovery_contact_url = original_settings["discovery_contact_url"]


if __name__ == "__main__":
    asyncio.run(main())
    print("PASS: queue-only admin flow, dated one-time audience override/audit, and public visibility/re-review gates.")
