"""Mock-only Phase 6 discovery tests. This script never makes a live request."""
import asyncio
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel

from app.models import Opportunity, OpportunityStatus
from app.models.opportunity_discovery import (
    OpportunityDiscoveryCandidate,
    OpportunityDiscoveryCandidateEvent,
    OpportunityDiscoveryControl,
    OpportunityDiscoveryRun,
    OpportunityDiscoverySeenKey,
    OpportunityDiscoverySource,
)
from app.models.types import utcnow
from app.services.discovery.grants_gov_client import (
    APIResponse,
    GrantsGovAPIClient,
    GrantsGovAPIError,
)
import app.services.discovery.grants_gov_client as grants_gov_client_module
from app.services.discovery.grants_gov_parser import parse_grants_opportunity
from app.services.discovery.worker import (
    ACTIVE_REVIEW_STATUSES,
    MAX_PENDING,
    WorkerRuntime,
    keyed_fingerprint,
    run_grants_gov_once,
)


TEST_KEY = "test-only-key-longer-than-thirty-two-characters"
RUNTIME = WorkerRuntime(
    opportunity_discovery_enabled=True,
    discovery_database_url="sqlite+aiosqlite:///:memory:",
    discovery_fingerprint_key=TEST_KEY,
    discovery_contact_url="https://radar.example/privacy",
)


def make_hit(
    record_id: str,
    *,
    title: str = "International Study Grant",
    status: str = "posted",
) -> dict:
    return {
        "id": record_id,
        "number": f"TEST-{record_id}",
        "title": title,
        "agencyCode": "ED",
        "agencyName": "Department of Education",
        "closeDate": "10/31/2026",
        "oppStatus": status,
    }


def make_detail(
    record_id: str,
    *,
    title: str = "International Study Grant",
    applicant_id: str = "21",
    eligibility: str = "Applicants outside the United States may apply.",
    contact_in_eligibility: bool = False,
) -> dict:
    if contact_in_eligibility:
        eligibility = "Contact grants@example.gov at 202-555-0123 for eligibility details."
    return {
        "id": record_id,
        "opportunityNumber": f"TEST-{record_id}",
        "opportunityTitle": title,
        "synopsis": {
            "agencyName": "Department of Education",
            "agencyCode": "ED",
            "agencyContactName": "Fake Contact Name",
            "agencyContactEmail": "agency.person@example.gov",
            "agencyContactPhone": "202-555-0134",
            "synopsisDesc": "<p>Long raw description with contact agency.person@example.gov</p>",
            "applicantTypes": [
                {
                    "id": applicant_id,
                    "description": "Individuals" if applicant_id == "21" else "Unrestricted",
                }
            ],
            "applicantEligibilityDesc": eligibility,
            "lastUpdatedDate": "Oct 01, 2026 12:00:00 PM EDT",
        },
        "synopsisAttachmentFolders": [{"fileName": "never persisted.pdf"}],
    }


class FakeGrantsGovAPI:
    def __init__(self, hits: list[dict], details: dict[str, dict]):
        self.hits = hits
        self.details = details
        self.search_calls = 0
        self.search_rows: list[int] = []
        self.detail_calls: list[str] = []

    async def search(self, *, start_record_num: int, rows: int):
        self.search_calls += 1
        self.search_rows.append(rows)
        assert 1 <= rows <= 20
        page = self.hits[:rows]
        return APIResponse(
            200,
            {
                "errorcode": 0,
                "data": {"hitCount": len(self.hits), "oppHits": page},
            },
        )

    async def fetch_opportunity(self, opportunity_id: str):
        self.detail_calls.append(opportunity_id)
        return APIResponse(200, {"errorcode": 0, "data": self.details[opportunity_id]})


async def main() -> None:
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    async with sessions() as session:
        source = OpportunityDiscoverySource(
            source_key="grants-gov",
            name="Grants.gov",
            api_base_url="https://api.grants.gov",
            terms_url="https://grants.gov/api/terms-conditions",
            docs_url="https://grants.gov/api/api-guide",
            enabled=True,
            terms_reviewed_at=utcnow(),
            terms_reviewed_by="qa-admin",
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        control = OpportunityDiscoveryControl(
            id=1,
            global_enabled=True,
            privacy_notice_confirmed=True,
            retention_policy_confirmed=True,
            audience_gate_confirmed=True,
            min_explicit_non_us_share=0.20,
            updated_at=utcnow(),
        )
        session.add_all([source, control])
        await session.flush()
        run = OpportunityDiscoveryRun(
            source_id=source.id,
            requested_by="qa-admin",
            status="queued",
            requested_at=utcnow(),
            cursor_before=0,
            requested_limit=20,
            parser_version="grantsgov-v1",
            counters={},
        )
        session.add(run)
        await session.commit()
        source_id = source.id
        run_id = run.id

    # Eligibility gates are explicit. 99 alone is not allowed; code 21 is
    # individual-eligible but does not count as explicit foreign eligibility.
    individuals = parse_grants_opportunity(
        make_hit("2001"),
        make_detail("2001", applicant_id="21", eligibility="No extra restriction stated."),
    )
    assert individuals.is_eligible_for_review and individuals.is_individual_eligible
    assert not individuals.is_explicit_non_us
    # SQLite does not enforce VARCHAR lengths; guard the PostgreSQL schema
    # explicitly because the parser's versioned SHA-256 is 77 characters.
    assert len(individuals.content_hash) == 77
    candidate_columns = OpportunityDiscoveryCandidate.__table__.c
    event_columns = OpportunityDiscoveryCandidateEvent.__table__.c
    assert len(individuals.content_hash) <= candidate_columns.content_hash.type.length
    assert len(individuals.content_hash) <= candidate_columns.approved_content_hash.type.length
    assert len(individuals.content_hash) <= event_columns.previous_hash.type.length
    assert len(individuals.content_hash) <= event_columns.new_hash.type.length

    unrestricted = parse_grants_opportunity(
        make_hit("2002"),
        make_detail("2002", applicant_id="99", eligibility=""),
    )
    assert not unrestricted.is_eligible_for_review

    explicit_foreign = parse_grants_opportunity(
        make_hit("2003"),
        make_detail("2003", applicant_id="25", eligibility="International applicants may apply."),
    )
    assert explicit_foreign.is_eligible_for_review and explicit_foreign.is_explicit_non_us

    all_countries = parse_grants_opportunity(
        make_hit("2008"),
        make_detail("2008", applicant_id="25", eligibility="Applicants from all countries may apply."),
    )
    assert all_countries.is_eligible_for_review and all_countries.is_explicit_non_us

    restricted_individuals = parse_grants_opportunity(
        make_hit("2004"),
        make_detail("2004", applicant_id="21", eligibility="U.S. citizens only."),
    )
    assert not restricted_individuals.is_eligible_for_review

    sensitive_eligibility = parse_grants_opportunity(
        make_hit("2005"),
        make_detail("2005", applicant_id="21", contact_in_eligibility=True),
    )
    assert not sensitive_eligibility.is_eligible_for_review
    assert sensitive_eligibility.eligibility_text is None

    missing_types_detail = make_detail("2006", eligibility="")
    missing_types_detail["synopsis"].pop("applicantTypes")
    unknown_types = parse_grants_opportunity(make_hit("2006"), missing_types_detail)
    assert not unknown_types.is_eligible_for_review and unknown_types.is_ambiguous

    try:
        parse_grants_opportunity(
            make_hit("2007", title="Call grants@example.gov about this award"),
            make_detail("2007", title="Call grants@example.gov about this award"),
        )
        raise AssertionError("contact-bearing title was accepted")
    except ValueError as exc:
        assert str(exc) == "invalid_opportunity_title"

    # Exercise the bounded HTTP client through a fully mocked transport. This
    # verifies the 20-row cap/status query and fail-closed API error-code check.
    captured_request: dict = {}
    original_transport = grants_gov_client_module._blocking_post_json

    def mock_transport(path, payload, **kwargs):
        captured_request.update(path=path, payload=payload, kwargs=kwargs)
        return APIResponse(200, {"errorcode": 0, "data": {}})

    original_sleep = grants_gov_client_module.asyncio.sleep
    grants_gov_client_module._blocking_post_json = mock_transport
    try:
        bounded_client = GrantsGovAPIClient("https://radar.example/privacy")
        await bounded_client.search(start_record_num=3, rows=999)
        assert captured_request["payload"]["rows"] == 20
        assert captured_request["payload"]["oppStatuses"] == "posted|closed|archived"
        assert captured_request["payload"]["startRecordNum"] == 3

        def missing_error_code_transport(path, payload, **kwargs):
            return APIResponse(200, {"data": {}})

        grants_gov_client_module._blocking_post_json = missing_error_code_transport
        try:
            await bounded_client.search(start_record_num=0, rows=1)
            raise AssertionError("API response without errorcode was accepted")
        except GrantsGovAPIError as exc:
            assert exc.code == "api_error"

        # 429 receives exactly one bounded retry. The retry delay is replaced
        # with a recorder so this test never waits or touches the network.
        retry_state = {"calls": 0}
        retry_delays: list[float] = []

        async def no_wait(seconds: float) -> None:
            retry_delays.append(seconds)

        def one_429_then_ok(path, payload, **kwargs):
            retry_state["calls"] += 1
            if retry_state["calls"] == 1:
                raise GrantsGovAPIError("http_error", status_code=429)
            return APIResponse(200, {"errorcode": 0, "data": {}})

        grants_gov_client_module.asyncio.sleep = no_wait
        grants_gov_client_module._blocking_post_json = one_429_then_ok
        retried_response = await bounded_client.search(start_record_num=0, rows=1)
        assert retried_response.status_code == 200
        assert retry_state["calls"] == 2
        assert retry_delays == [1.0]

        # A persistent 503 exhausts the fixed attempt budget; a non-retryable
        # 400 fails once without sleeping.
        failure_state = {"calls": 0}

        def always_503(path, payload, **kwargs):
            failure_state["calls"] += 1
            raise GrantsGovAPIError("http_error", status_code=503)

        grants_gov_client_module._blocking_post_json = always_503
        try:
            await bounded_client.search(start_record_num=0, rows=1)
            raise AssertionError("persistent 503 unexpectedly succeeded")
        except GrantsGovAPIError as exc:
            assert exc.status_code == 503
        assert failure_state["calls"] == grants_gov_client_module.MAX_ATTEMPTS == 2
        assert retry_delays == [1.0, 1.0]

        failure_state["calls"] = 0

        def always_400(path, payload, **kwargs):
            failure_state["calls"] += 1
            raise GrantsGovAPIError("http_error", status_code=400)

        grants_gov_client_module._blocking_post_json = always_400
        try:
            await bounded_client.search(start_record_num=0, rows=1)
            raise AssertionError("non-retryable 400 unexpectedly succeeded")
        except GrantsGovAPIError as exc:
            assert exc.status_code == 400
        assert failure_state["calls"] == 1
        assert retry_delays == [1.0, 1.0]

        # The endpoint allowlist rejects an arbitrary path before DNS/network
        # access, making this safe to exercise in an offline test.
        try:
            original_transport(
                "/not-an-allowlisted-endpoint",
                {},
                user_agent="test-agent",
                max_bytes=10,
            )
            raise AssertionError("non-allowlisted API endpoint was accepted")
        except GrantsGovAPIError as exc:
            assert exc.code == "endpoint_not_allowlisted"
    finally:
        grants_gov_client_module._blocking_post_json = original_transport
        grants_gov_client_module.asyncio.sleep = original_sleep

    # Mock API run: one explicit international candidate plus one 99-only
    # record. Contact fields and full synopsis text must not persist.
    hits = [make_hit("1001"), make_hit("1002", title="Unrestricted Test Grant")]
    fake = FakeGrantsGovAPI(
        hits,
        {
            "1001": make_detail("1001"),
            "1002": make_detail("1002", applicant_id="99", eligibility=""),
        },
    )
    await run_grants_gov_once(run_id, sessions, api_client=fake, runtime=RUNTIME)
    assert fake.search_calls == 1 and len(fake.detail_calls) == 2

    async with sessions() as session:
        candidates = (await session.execute(select(OpportunityDiscoveryCandidate))).scalars().all()
        assert len(candidates) == 1
        candidate = candidates[0]
        assert candidate.source_record_id == "1001"
        assert candidate.status == "pending"
        assert candidate.is_explicit_non_us is True
        assert candidate.deadline_timezone is None and candidate.deadline_utc is None
        serialized = repr(candidate.model_dump())
        assert "agency.person@example.gov" not in serialized
        assert "202-555-0134" not in serialized
        assert "Long raw description" not in serialized
        assert "synopsisAttachmentFolders" not in serialized

        run_row = await session.get(OpportunityDiscoveryRun, run_id)
        assert run_row.status == "completed"
        assert run_row.counters["unique_parseable"] == 2
        assert run_row.counters["explicit_non_us"] == 1
        assert run_row.counters["individual_eligible"] == 1
        assert run_row.counters["admitted"] == 1
        seen_count = (await session.execute(select(func.count(OpportunityDiscoverySeenKey.id)))).scalar_one()
        assert seen_count == 2

        # Mark the source candidate as publicly reviewed to exercise the change
        # path. This is test-only and no public listing is created by the worker.
        opportunity = Opportunity(
            name=candidate.title,
            slug="grants-discovery-qa",
            description="QA draft",
            official_url=candidate.source_url,
            status=OpportunityStatus.ACTIVE,
            verification_status="unverified",
            is_free=False,
        )
        session.add(opportunity)
        await session.flush()
        candidate.linked_opportunity_id = opportunity.id
        candidate.status = "listed"
        candidate.approved_content_hash = candidate.content_hash
        candidate.approved_destination_url = candidate.destination_url
        candidate.approved_destination_host = candidate.destination_host
        candidate.approved_effective_host = candidate.effective_host
        session.add(candidate)

        changed_run = OpportunityDiscoveryRun(
            source_id=source_id,
            requested_by="qa-admin",
            status="queued",
            requested_at=utcnow(),
            cursor_before=0,
            requested_limit=20,
            parser_version="grantsgov-v1",
            counters={},
        )
        session.add(changed_run)
        await session.commit()
        changed_run_id = changed_run.id

    # Same source ID, changed title/hash: the public outbound link must be
    # disabled by changing the candidate state to needs_re_review.
    changed_fake = FakeGrantsGovAPI(
        [make_hit("1001", title="International Study Grant — Revised")],
        {"1001": make_detail("1001", title="International Study Grant — Revised")},
    )
    await run_grants_gov_once(changed_run_id, sessions, api_client=changed_fake, runtime=RUNTIME)
    async with sessions() as session:
        candidate = (await session.execute(select(OpportunityDiscoveryCandidate))).scalars().first()
        assert candidate.status == "needs_re_review"
        assert candidate.approved_content_hash != candidate.content_hash
        assert candidate.title.endswith("Revised")
        changed_run = await session.get(OpportunityDiscoveryRun, changed_run_id)
        assert changed_run.status == "completed"
        assert changed_run.counters["changed"] == 1

    # A source closure also changes the content hash and keeps the public
    # outbound link disabled. New closed records count in the pre-filter
    # audience denominator but never become review candidates.
    async with sessions() as session:
        closed_run = OpportunityDiscoveryRun(
            source_id=source_id,
            requested_by="qa-admin",
            status="queued",
            requested_at=utcnow(),
            cursor_before=0,
            requested_limit=20,
            parser_version="grantsgov-v1",
            counters={},
        )
        session.add(closed_run)
        await session.commit()
        closed_run_id = closed_run.id
    closed_fake = FakeGrantsGovAPI(
        [
            make_hit("1001", title="International Study Grant — Revised", status="closed"),
            make_hit("6001", title="Closed explicit international grant", status="archived"),
        ],
        {
            "1001": make_detail("1001", title="International Study Grant — Revised"),
            "6001": make_detail("6001", title="Closed explicit international grant"),
        },
    )
    await run_grants_gov_once(closed_run_id, sessions, api_client=closed_fake, runtime=RUNTIME)
    async with sessions() as session:
        candidate = (await session.execute(select(OpportunityDiscoveryCandidate))).scalars().first()
        assert candidate.status == "needs_re_review"
        assert candidate.source_status == "closed"
        closed_run = await session.get(OpportunityDiscoveryRun, closed_run_id)
        assert closed_run.status == "completed"
        assert closed_run.counters["not_posted"] == 2
        assert closed_run.counters["changed"] == 1
        assert closed_run.counters["unique_parseable"] == 1
        assert closed_run.counters["explicit_non_us"] == 1
        assert (await session.execute(select(func.count(OpportunityDiscoveryCandidate.id)))).scalar_one() == 1
        assert (await session.execute(select(func.count(OpportunityDiscoverySeenKey.id)))).scalar_one() == 3

    # A source update on an unpublished draft enters a private review state,
    # not the publicly visible re-review state used for an already listed item.
    async with sessions() as session:
        private_opportunity = Opportunity(
            name="Private Draft Before Source Change",
            slug="private-draft-source-change-qa",
            description="QA-only draft.",
            official_url="https://www.grants.gov/search-results-detail/3001",
            status=OpportunityStatus.NEEDS_VERIFICATION,
            verification_status="unverified",
            is_free=False,
        )
        session.add(private_opportunity)
        await session.flush()
        private_candidate = OpportunityDiscoveryCandidate(
            source_id=source_id,
            source_record_id="3001",
            fingerprint=keyed_fingerprint("3001", TEST_KEY),
            content_hash="grantsgov-v1:" + "d" * 64,
            title="Private Draft Before Source Change",
            source_url="https://www.grants.gov/search-results-detail/3001",
            destination_url="https://www.grants.gov/search-results-detail/3001",
            destination_host="www.grants.gov",
            effective_host="www.grants.gov",
            eligibility_text="Applicants outside the United States may apply.",
            applicant_types=[{"id": "21", "description": "Individuals"}],
            is_explicit_non_us=True,
            is_individual_eligible=True,
            eligibility_route="explicit_non_us",
            source_status="posted",
            status="draft_created",
            linked_opportunity_id=private_opportunity.id,
            first_seen_at=utcnow(),
            last_checked_at=utcnow(),
        )
        private_run = OpportunityDiscoveryRun(
            source_id=source_id,
            requested_by="qa-admin",
            status="queued",
            requested_at=utcnow(),
            cursor_before=0,
            requested_limit=20,
            parser_version="grantsgov-v1",
            counters={},
        )
        session.add_all([private_candidate, private_run])
        await session.commit()
        private_candidate_id = private_candidate.id
        private_run_id = private_run.id
    private_fake = FakeGrantsGovAPI(
        [make_hit("3001", title="Private Draft Updated")],
        {"3001": make_detail("3001", title="Private Draft Updated")},
    )
    await run_grants_gov_once(private_run_id, sessions, api_client=private_fake, runtime=RUNTIME)
    async with sessions() as session:
        private_candidate = await session.get(OpportunityDiscoveryCandidate, private_candidate_id)
        assert private_candidate.status == "draft_needs_review"
        assert private_candidate.title == "Private Draft Updated"

    # Mid-run hard-stop: switch off the database kill switch after the first
    # detail response. The worker must recheck before requesting the next detail
    # and must not persist either candidate from the incomplete run.
    async with sessions() as session:
        control = await session.get(OpportunityDiscoveryControl, 1)
        control.global_enabled = True
        mid_kill_run = OpportunityDiscoveryRun(
            source_id=source_id,
            requested_by="qa-admin",
            status="queued",
            requested_at=utcnow(),
            cursor_before=0,
            requested_limit=20,
            parser_version="grantsgov-v1",
            counters={},
        )
        session.add_all([control, mid_kill_run])
        await session.commit()
        mid_kill_run_id = mid_kill_run.id

    class KillAfterFirstDetailFake(FakeGrantsGovAPI):
        async def fetch_opportunity(self, opportunity_id: str):
            response = await super().fetch_opportunity(opportunity_id)
            if len(self.detail_calls) == 1:
                async with sessions() as session:
                    control = await session.get(OpportunityDiscoveryControl, 1)
                    control.global_enabled = False
                    session.add(control)
                    await session.commit()
            return response

    mid_kill_fake = KillAfterFirstDetailFake(
        [make_hit("4001"), make_hit("4002")],
        {"4001": make_detail("4001"), "4002": make_detail("4002")},
    )
    await run_grants_gov_once(mid_kill_run_id, sessions, api_client=mid_kill_fake, runtime=RUNTIME)
    assert mid_kill_fake.detail_calls == ["4001"]
    async with sessions() as session:
        mid_kill_run = await session.get(OpportunityDiscoveryRun, mid_kill_run_id)
        assert mid_kill_run.status == "cancelled"
        assert mid_kill_run.error_code == "kill_switch_activated"
        persisted_ids = (
            await session.execute(
                select(OpportunityDiscoveryCandidate.source_record_id).where(
                    OpportunityDiscoveryCandidate.source_record_id.in_(("4001", "4002"))
                )
            )
        ).scalars().all()
        assert persisted_ids == []
        control = await session.get(OpportunityDiscoveryControl, 1)
        assert control.global_enabled is False

    # Queue boundary: fill to 19, verify a requested 20-row run is clamped to
    # the single remaining slot, then verify a full 20-item queue prevents the
    # next run from making any API request.
    async with sessions() as session:
        control = await session.get(OpportunityDiscoveryControl, 1)
        control.global_enabled = True
        active_before = int(
            (
                await session.execute(
                    select(func.count(OpportunityDiscoveryCandidate.id)).where(
                        OpportunityDiscoveryCandidate.source_id == source_id,
                        OpportunityDiscoveryCandidate.status.in_(ACTIVE_REVIEW_STATUSES),
                    )
                )
            ).scalar_one()
        )
        assert 0 <= active_before < MAX_PENDING
        placeholders_needed = MAX_PENDING - 1 - active_before
        now = utcnow()
        for index in range(placeholders_needed):
            record_id = f"cap-qa-{index}"
            session.add(
                OpportunityDiscoveryCandidate(
                    source_id=source_id,
                    source_record_id=record_id,
                    fingerprint=f"{index + 1:064x}",
                    content_hash="grantsgov-v1:" + "c" * 64,
                    title="Queue-cap QA placeholder",
                    source_url="https://www.grants.gov/",
                    destination_url="https://www.grants.gov/",
                    destination_host="www.grants.gov",
                    effective_host="www.grants.gov",
                    status="pending",
                    first_seen_at=now,
                    last_checked_at=now,
                )
            )
        cap_run = OpportunityDiscoveryRun(
            source_id=source_id,
            requested_by="qa-admin",
            status="queued",
            requested_at=utcnow(),
            cursor_before=0,
            requested_limit=20,
            parser_version="grantsgov-v1",
            counters={},
        )
        session.add_all([control, cap_run])
        await session.commit()
        cap_run_id = cap_run.id

    cap_fake = FakeGrantsGovAPI([make_hit("9201")], {"9201": make_detail("9201")})
    await run_grants_gov_once(cap_run_id, sessions, api_client=cap_fake, runtime=RUNTIME)
    assert cap_fake.search_calls == 1 and cap_fake.search_rows == [1]
    async with sessions() as session:
        cap_run = await session.get(OpportunityDiscoveryRun, cap_run_id)
        assert cap_run.status == "completed"
        assert cap_run.requested_limit == 20  # server-set request cap is immutable to the collector
        assert cap_run.counters["effective_limit"] == 1
        assert cap_run.counters["admitted"] == 1
        active_at_cap = int(
            (
                await session.execute(
                    select(func.count(OpportunityDiscoveryCandidate.id)).where(
                        OpportunityDiscoveryCandidate.source_id == source_id,
                        OpportunityDiscoveryCandidate.status.in_(ACTIVE_REVIEW_STATUSES),
                    )
                )
            ).scalar_one()
        )
        assert active_at_cap == MAX_PENDING
        capped_run = OpportunityDiscoveryRun(
            source_id=source_id,
            requested_by="qa-admin",
            status="queued",
            requested_at=utcnow(),
            cursor_before=0,
            requested_limit=20,
            parser_version="grantsgov-v1",
            counters={},
        )
        session.add(capped_run)
        await session.commit()
        capped_run_id = capped_run.id

    capped_fake = FakeGrantsGovAPI([make_hit("9301")], {"9301": make_detail("9301")})
    await run_grants_gov_once(capped_run_id, sessions, api_client=capped_fake, runtime=RUNTIME)
    assert capped_fake.search_calls == 0 and not capped_fake.detail_calls
    async with sessions() as session:
        capped_run = await session.get(OpportunityDiscoveryRun, capped_run_id)
        assert capped_run.status == "cancelled"
        assert capped_run.error_code == "review_queue_full"
        # Clear only this in-memory test fixture so later independent circuit
        # breaker cases can proceed; this is not production/QA data cleanup.
        candidates = (
            await session.execute(
                select(OpportunityDiscoveryCandidate).where(
                    OpportunityDiscoveryCandidate.source_id == source_id,
                    OpportunityDiscoveryCandidate.status.in_(ACTIVE_REVIEW_STATUSES),
                )
            )
        ).scalars().all()
        for candidate in candidates:
            candidate.status = "archived"
            session.add(candidate)
        await session.commit()

    # A misbehaving/mock search response cannot exceed the queue-derived run
    # limit; the worker circuit-breaks before issuing any detail calls.
    async with sessions() as session:
        overrun_run = OpportunityDiscoveryRun(
            source_id=source_id,
            requested_by="qa-admin",
            status="queued",
            requested_at=utcnow(),
            cursor_before=0,
            requested_limit=1,
            parser_version="grantsgov-v1",
            counters={},
        )
        session.add(overrun_run)
        await session.commit()
        overrun_run_id = overrun_run.id

    class OverrunFake(FakeGrantsGovAPI):
        async def search(self, *, start_record_num: int, rows: int):
            self.search_calls += 1
            return APIResponse(
                200,
                {
                    "errorcode": 0,
                    "data": {
                        "hitCount": 2,
                        "oppHits": [make_hit("9101"), make_hit("9102")],
                    },
                },
            )

    overrun_fake = OverrunFake([], {"9101": make_detail("9101"), "9102": make_detail("9102")})
    await run_grants_gov_once(overrun_run_id, sessions, api_client=overrun_fake, runtime=RUNTIME)
    assert overrun_fake.search_calls == 1 and not overrun_fake.detail_calls
    async with sessions() as session:
        overrun_run = await session.get(OpportunityDiscoveryRun, overrun_run_id)
        assert overrun_run.status == "failed"
        assert overrun_run.error_code == "api_row_cap_exceeded"

    # Database kill switch: the request stays queued, no API method is called,
    # and an admin can cancel it or retry after restoring the gate.
    async with sessions() as session:
        control = await session.get(OpportunityDiscoveryControl, 1)
        control.global_enabled = False
        run = OpportunityDiscoveryRun(
            source_id=source_id,
            requested_by="qa-admin",
            status="queued",
            requested_at=utcnow(),
            cursor_before=0,
            requested_limit=20,
            parser_version="grantsgov-v1",
            counters={},
        )
        session.add_all([control, run])
        await session.commit()
        killed_run_id = run.id
    killed_fake = FakeGrantsGovAPI([], {})
    await run_grants_gov_once(killed_run_id, sessions, api_client=killed_fake, runtime=RUNTIME)
    assert killed_fake.search_calls == 0 and not killed_fake.detail_calls
    async with sessions() as session:
        killed_run = await session.get(OpportunityDiscoveryRun, killed_run_id)
        assert killed_run.status == "queued"

    await engine.dispose()
    print("PASS: Grants.gov parser/worker tests used only mocked API responses; no live collection occurred.")


if __name__ == "__main__":
    asyncio.run(main())
