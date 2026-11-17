"""Offline queue lifecycle tests: atomic claim, duplicate start, expiry, and no-op.

Uses a temporary SQLite file and mocked API responses; it never contacts
Grants.gov or PostgreSQL and does not touch any QA/production database.
"""
import asyncio
from datetime import timedelta
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel

from app.models.opportunity_discovery import (
    OpportunityDiscoveryControl,
    OpportunityDiscoveryRun,
    OpportunityDiscoverySeenKey,
    OpportunityDiscoverySource,
)
from app.models.types import utcnow
from app.services.discovery.grants_gov_client import APIResponse
from app.services.discovery.worker import WorkerRuntime, run_grants_gov_once


TEST_KEY = "queue-claim-test-key-longer-than-thirty-two-characters"
RUNTIME = WorkerRuntime(
    opportunity_discovery_enabled=True,
    discovery_database_url="sqlite+aiosqlite:///isolated-queue-qa.db",
    discovery_fingerprint_key=TEST_KEY,
    discovery_contact_url="https://radar.example/privacy",
)


class EmptyMockAPI:
    def __init__(self) -> None:
        self.search_calls = 0
        self.detail_calls = 0

    async def search(self, *, start_record_num: int, rows: int):
        self.search_calls += 1
        assert 1 <= rows <= 20
        # Widen the overlap so two worker processes race for the same row.
        await asyncio.sleep(0.05)
        return APIResponse(200, {"errorcode": 0, "data": {"hitCount": 0, "oppHits": []}})

    async def fetch_opportunity(self, opportunity_id: str):
        self.detail_calls += 1
        raise AssertionError("empty feed must not request detail")


async def main() -> None:
    with tempfile.TemporaryDirectory(prefix="radar-discovery-queue-") as temp_dir:
        database_path = Path(temp_dir) / "queue-test.db"
        database_url = f"sqlite+aiosqlite:///{database_path}"
        engine = create_async_engine(
            database_url,
            connect_args={"timeout": 10},
            pool_size=5,
            max_overflow=0,
        )
        async with engine.begin() as connection:
            await connection.exec_driver_sql("PRAGMA journal_mode=WAL")
            await connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            await connection.run_sync(SQLModel.metadata.create_all)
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
                updated_by="qa-admin",
            )
            session.add_all([source, control])
            await session.flush()
            request = OpportunityDiscoveryRun(
                source_id=source.id,
                status="queued",
                requested_at=utcnow(),
                requested_by="qa-admin",
                expires_at=utcnow() + timedelta(hours=24),
                cursor_before=0,
                requested_limit=20,
                parser_version="grantsgov-v1",
                failure_streak=0,
                counters={},
            )
            session.add(request)
            await session.commit()
            run_id = request.id

        api = EmptyMockAPI()
        results = await asyncio.gather(
            run_grants_gov_once(run_id, sessions, api_client=api, runtime=RUNTIME),
            run_grants_gov_once(run_id, sessions, api_client=api, runtime=RUNTIME),
        )
        async with sessions() as session:
            completed = await session.get(OpportunityDiscoveryRun, run_id)
            assert completed is not None and completed.status == "completed"
            assert completed.started_at is not None and completed.finished_at is not None
            assert completed.counters["effective_limit"] == 20
        assert api.search_calls == 1, f"duplicate start caused {api.search_calls} API calls: {results}"
        assert api.detail_calls == 0

        # A non-authorized request stops before any API call once the cumulative
        # 20-record audience rate is below threshold. An explicitly authorized
        # one-time review request may proceed through the same worker gate.
        async with sessions() as session:
            session.add_all(
                [
                    OpportunityDiscoverySeenKey(
                        source_id=1,
                        fingerprint=f"{index:064x}",
                        is_explicit_non_us=index < 3,
                    )
                    for index in range(20)
                ]
            )
            blocked_by_audience = OpportunityDiscoveryRun(
                source_id=1,
                status="queued",
                requested_at=utcnow(),
                requested_by="qa-admin",
                expires_at=utcnow() + timedelta(hours=24),
                cursor_before=0,
                requested_limit=20,
                parser_version="grantsgov-v1",
                failure_streak=0,
                counters={},
                audience_review_override=False,
            )
            session.add(blocked_by_audience)
            await session.commit()
            blocked_id = blocked_by_audience.id

        blocked_result = await run_grants_gov_once(
            blocked_id, sessions, api_client=api, runtime=RUNTIME
        )
        async with sessions() as session:
            blocked = await session.get(OpportunityDiscoveryRun, blocked_id)
            assert blocked is not None and blocked.status == "cancelled"
            assert blocked.error_code == "audience_gate_below_threshold"
        assert blocked_result == "cancelled"
        assert api.search_calls == 1, "below-threshold request must stop before API call"

        async with sessions() as session:
            authorized = OpportunityDiscoveryRun(
                source_id=1,
                status="queued",
                requested_at=utcnow(),
                requested_by="qa-admin",
                expires_at=utcnow() + timedelta(hours=24),
                cursor_before=0,
                requested_limit=20,
                parser_version="grantsgov-v1",
                failure_streak=0,
                counters={},
                audience_review_override=True,
            )
            session.add(authorized)
            await session.commit()
            authorized_id = authorized.id

        authorized_result = await run_grants_gov_once(
            authorized_id, sessions, api_client=api, runtime=RUNTIME
        )
        async with sessions() as session:
            authorized = await session.get(OpportunityDiscoveryRun, authorized_id)
            assert authorized is not None and authorized.status == "completed"
            assert authorized.started_at is not None
            assert authorized.audience_review_override is True
        assert authorized_result == "completed"
        assert api.search_calls == 2

        async with sessions() as session:
            expired_request = OpportunityDiscoveryRun(
                source_id=1,
                status="queued",
                requested_at=utcnow() - timedelta(hours=25),
                requested_by="qa-admin",
                expires_at=utcnow() - timedelta(minutes=1),
                cursor_before=0,
                requested_limit=20,
                parser_version="grantsgov-v1",
                failure_streak=0,
                counters={},
            )
            not_queued = OpportunityDiscoveryRun(
                source_id=1,
                status="cancelled",
                requested_at=utcnow(),
                requested_by="qa-admin",
                expires_at=utcnow() + timedelta(hours=24),
                cursor_before=0,
                requested_limit=20,
                parser_version="grantsgov-v1",
                failure_streak=0,
                counters={},
            )
            session.add_all([expired_request, not_queued])
            await session.commit()
            expired_id = expired_request.id
            cancelled_id = not_queued.id

        expired_result = await run_grants_gov_once(
            expired_id, sessions, api_client=api, runtime=RUNTIME
        )
        no_claim_result = await run_grants_gov_once(
            cancelled_id, sessions, api_client=api, runtime=RUNTIME
        )
        async with sessions() as session:
            expired = await session.get(OpportunityDiscoveryRun, expired_id)
            cancelled = await session.get(OpportunityDiscoveryRun, cancelled_id)
            assert expired is not None and expired.status == "expired"
            assert cancelled is not None and cancelled.status == "cancelled"
        assert expired_result == "expired"
        assert no_claim_result is None
        assert api.search_calls == 2, "expired/non-queued requests must not reach the API client"

        await engine.dispose()

    print("PASS: atomic/expiry claims, below-threshold worker gate, one-time authorized override, and no unauthorized API calls.")


if __name__ == "__main__":
    asyncio.run(main())
