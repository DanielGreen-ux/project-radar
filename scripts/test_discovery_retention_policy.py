"""Non-destructive retention boundary tests using read-only SELECTs.

This test never calls the cleanup route and never executes UPDATE/DELETE.
"""
import asyncio
from datetime import timedelta
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel

from app.models.opportunity_discovery import (
    OpportunityDiscoveryCandidate,
    OpportunityDiscoveryCandidateEvent,
    OpportunityDiscoveryRun,
    OpportunityDiscoverySeenKey,
    OpportunityDiscoverySource,
)
from app.models.types import utcnow
from app.services.discovery.retention import (
    archived_candidate_12m_filters,
    candidate_12m_purge_preview_filters,
    machine_event_12m_filters,
    pending_candidate_30d_filters,
    seen_key_12m_filters,
    terminal_run_60d_filters,
    terminal_run_missing_finish_filters,
)


def make_candidate(source_id: int, now, index: int, status: str, age_days: int):
    return OpportunityDiscoveryCandidate(
        source_id=source_id,
        fingerprint=f"{index:064x}",
        content_hash="grantsgov-v1:" + (f"{index:064x}"),
        title=f"Retention fixture {index}",
        source_url=f"https://www.grants.gov/search-results-detail/{index}",
        destination_url=f"https://www.grants.gov/search-results-detail/{index}",
        destination_host="www.grants.gov",
        effective_host="www.grants.gov",
        status=status,
        first_seen_at=now - timedelta(days=age_days),
        # Deliberately recent: the approved candidate/key clock is first-seen.
        last_checked_at=now,
    )


async def count(session: AsyncSession, statement) -> int:
    return int((await session.execute(statement)).scalar_one())


def assert_preview_and_apply_share_policy_filters() -> None:
    route_source = (Path(__file__).resolve().parents[1] / "app/routes/admin_discovery.py").read_text(encoding="utf-8")
    expected_uses = {
        "pending_candidate_30d_filters(source.id, now)": 2,
        "candidate_12m_purge_preview_filters(source.id, now)": 1,
        "archived_candidate_12m_filters(source.id, now)": 1,
        "seen_key_12m_filters(source.id, now)": 2,
        "machine_event_12m_filters(now)": 2,
        "terminal_run_60d_filters(source.id, now)": 2,
    }
    for marker, expected in expected_uses.items():
        assert route_source.count(marker) == expected, (marker, route_source.count(marker))
    assert "OpportunityDiscoveryRun.requested_at < now - timedelta(days=60)" not in route_source


async def main() -> None:
    assert_preview_and_apply_share_policy_filters()
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    sessions = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with engine.begin() as connection:
        await connection.run_sync(SQLModel.metadata.create_all)

    now = utcnow()
    async with sessions() as session:
        source = OpportunityDiscoverySource(
            source_key="grants-gov",
            name="Grants.gov",
            api_base_url="https://api.grants.gov",
            terms_url="https://grants.gov/api/terms-conditions",
            docs_url="https://grants.gov/api/api-guide",
            enabled=False,
            created_at=now,
            updated_at=now,
        )
        session.add(source)
        await session.flush()
        source_id = source.id

        session.add_all(
            [
                make_candidate(source_id, now, 1, "pending", 31),
                make_candidate(source_id, now, 2, "pending", 366),
                make_candidate(source_id, now, 3, "pending", 29),
                make_candidate(source_id, now, 4, "needs_re_review", 90),
                make_candidate(source_id, now, 5, "rejected", 366),
                make_candidate(source_id, now, 6, "archived", 366),
                make_candidate(source_id, now, 7, "listed", 500),
            ]
        )
        session.add_all(
            [
                OpportunityDiscoverySeenKey(
                    source_id=source_id,
                    fingerprint=f"{index + 100:064x}",
                    first_seen_at=now - timedelta(days=age),
                    last_seen_at=now,
                )
                for index, age in enumerate((366, 29))
            ]
        )
        session.add_all(
            [
                OpportunityDiscoveryCandidateEvent(
                    event_type="run_completed",
                    created_at=now - timedelta(days=366),
                ),
                OpportunityDiscoveryCandidateEvent(
                    event_type="run_completed",
                    created_at=now - timedelta(days=364),
                ),
            ]
        )
        session.add_all(
            [
                # Old request, recent terminal finish: must not be purged yet.
                OpportunityDiscoveryRun(
                    source_id=source_id,
                    status="completed",
                    requested_at=now - timedelta(days=100),
                    requested_by="qa-operator",
                    expires_at=now - timedelta(days=99),
                    finished_at=now - timedelta(days=30),
                    requested_limit=20,
                ),
                # Recent request, old terminal finish: must be eligible.
                OpportunityDiscoveryRun(
                    source_id=source_id,
                    status="completed",
                    requested_at=now - timedelta(days=30),
                    requested_by="qa-operator",
                    expires_at=now - timedelta(days=29),
                    finished_at=now - timedelta(days=61),
                    requested_limit=20,
                ),
                # Legacy terminal row without a finish time: report, do not purge.
                OpportunityDiscoveryRun(
                    source_id=source_id,
                    status="failed",
                    requested_at=now - timedelta(days=400),
                    requested_by="qa-operator",
                    expires_at=now - timedelta(days=399),
                    finished_at=None,
                    requested_limit=20,
                ),
                # Even an old active row is not eligible for terminal cleanup.
                OpportunityDiscoveryRun(
                    source_id=source_id,
                    status="running",
                    requested_at=now - timedelta(days=400),
                    requested_by="qa-operator",
                    expires_at=now - timedelta(days=399),
                    finished_at=None,
                    requested_limit=20,
                ),
            ]
        )
        await session.commit()

    # Preview-only checks: every query below is SELECT. No cleanup function or
    # mutation statement is imported or called.
    async with sessions() as session:
        pending_count = await count(
            session,
            select(func.count(OpportunityDiscoveryCandidate.id)).where(
                *pending_candidate_30d_filters(source_id, now)
            ),
        )
        archived_count = await count(
            session,
            select(func.count(OpportunityDiscoveryCandidate.id)).where(
                *archived_candidate_12m_filters(source_id, now)
            ),
        )
        purge_preview_count = await count(
            session,
            select(func.count(OpportunityDiscoveryCandidate.id)).where(
                *candidate_12m_purge_preview_filters(source_id, now)
            ),
        )
        seen_count = await count(
            session,
            select(func.count(OpportunityDiscoverySeenKey.id)).where(
                *seen_key_12m_filters(source_id, now)
            ),
        )
        event_count = await count(
            session,
            select(func.count(OpportunityDiscoveryCandidateEvent.id)).where(
                *machine_event_12m_filters(now)
            ),
        )
        terminal_run_count = await count(
            session,
            select(func.count(OpportunityDiscoveryRun.id)).where(
                *terminal_run_60d_filters(source_id, now)
            ),
        )
        missing_finish_count = await count(
            session,
            select(func.count(OpportunityDiscoveryRun.id)).where(
                *terminal_run_missing_finish_filters(source_id)
            ),
        )
        assert pending_count == 2, pending_count
        assert archived_count == 2, archived_count
        # Includes old pending rows that will be scrubbed first, then purged.
        assert purge_preview_count == 3, purge_preview_count
        assert seen_count == 1, seen_count
        assert event_count == 1, event_count
        assert terminal_run_count == 1, terminal_run_count
        assert missing_finish_count == 1, missing_finish_count

        # Counts are unchanged after the preview, proving no rows were removed.
        remaining_candidates = await count(
            session, select(func.count(OpportunityDiscoveryCandidate.id))
        )
        remaining_runs = await count(session, select(func.count(OpportunityDiscoveryRun.id)))
        remaining_events = await count(
            session, select(func.count(OpportunityDiscoveryCandidateEvent.id))
        )
        assert remaining_candidates == 7
        assert remaining_runs == 4
        assert remaining_events == 2

    await engine.dispose()
    print("PASS: retention boundaries/anchors match the preview using SELECT-only checks; no cleanup or DELETE ran.")


if __name__ == "__main__":
    asyncio.run(main())
