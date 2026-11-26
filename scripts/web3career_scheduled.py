"""What the Railway cron service runs: fetch if a schedule says so.

    python -m scripts.web3career_scheduled

Exit codes
    0  nothing was due, or a due fetch ran and was recorded
    1  a due fetch was claimed and failed - the run row says how

Nothing else happens. There is no loop: the process checks once, tries once,
records once, exits. Recovery is the next cron tick, not a retry inside this
process, because a retry loop inside a scheduled job is how an API allowance
disappears.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy.ext.asyncio import async_sessionmaker, AsyncSession  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import engine  # noqa: E402
from app.services.discovery.web3career_client import (  # noqa: E402
    Web3CareerAuthError,
    Web3CareerClientError,
    Web3CareerConfigurationError,
    Web3CareerTransportError,
)
from app.services.discovery.web3career_staging import (  # noqa: E402
    SOURCE_KEY,
    run_web3career_staging,
)
from app.services.fetch_schedule import (  # noqa: E402
    RUN_AUTH_REJECTED,
    RUN_CONFIGURATION,
    RUN_FAILED,
    RUN_NO_NEW_ITEMS,
    RUN_OK,
    RUN_TRANSPORT,
    TRIGGER_SCHEDULED,
    advance_schedule,
    claim_due_schedule,
    record_run,
)


async def main() -> int:
    if not settings.generic_intake_queue_enabled:
        print("generic intake queue is disabled; nothing to do")
        return 0

    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        schedule = await claim_due_schedule(session)
        if schedule is None:
            print("no schedule is due")
            return 0

        amount = schedule.amount
        try:
            report = await run_web3career_staging(limit=amount)
        except Web3CareerAuthError:
            record_run(
                session,
                source_key=SOURCE_KEY,
                trigger=TRIGGER_SCHEDULED,
                status=RUN_AUTH_REJECTED,
                summary="Web3.Career rejected the token (HTTP 401/403).",
                requested=amount,
                schedule_id=schedule.id,
            )
            schedule.last_status = RUN_AUTH_REJECTED
            schedule.last_summary = "token rejected"
            advance_schedule(schedule)
            await session.commit()
            print("auth rejected")
            return 1
        except Web3CareerConfigurationError as exc:
            # The message is built by the client and carries no token.
            record_run(
                session,
                source_key=SOURCE_KEY,
                trigger=TRIGGER_SCHEDULED,
                status=RUN_CONFIGURATION,
                summary=str(exc)[:500],
                requested=amount,
                schedule_id=schedule.id,
            )
            schedule.last_status = RUN_CONFIGURATION
            schedule.last_summary = str(exc)[:200]
            advance_schedule(schedule)
            await session.commit()
            print("configuration error")
            return 1
        except Web3CareerTransportError:
            record_run(
                session,
                source_key=SOURCE_KEY,
                trigger=TRIGGER_SCHEDULED,
                status=RUN_TRANSPORT,
                summary="The request failed at the network layer or timed out.",
                requested=amount,
                schedule_id=schedule.id,
            )
            schedule.last_status = RUN_TRANSPORT
            schedule.last_summary = "transport failure"
            advance_schedule(schedule)
            await session.commit()
            print("transport failure")
            return 1
        except Web3CareerClientError as exc:
            record_run(
                session,
                source_key=SOURCE_KEY,
                trigger=TRIGGER_SCHEDULED,
                status=RUN_FAILED,
                summary=type(exc).__name__,
                requested=amount,
                schedule_id=schedule.id,
            )
            schedule.last_status = RUN_FAILED
            schedule.last_summary = type(exc).__name__
            advance_schedule(schedule)
            await session.commit()
            print("failed")
            return 1

        status = RUN_OK if (report.staged or report.refreshed) else RUN_NO_NEW_ITEMS
        summary = (
            f"Fetched {report.fetched}: {report.staged} new, "
            f"{report.refreshed} already known, {report.rejected} rejected."
        )
        record_run(
            session,
            source_key=SOURCE_KEY,
            trigger=TRIGGER_SCHEDULED,
            status=status,
            summary=summary,
            requested=amount,
            fetched=report.fetched,
            staged=report.staged,
            refreshed=report.refreshed,
            rejected=report.rejected,
            schedule_id=schedule.id,
        )
        schedule.last_status = status
        schedule.last_summary = summary
        advance_schedule(schedule)
        await session.commit()
        print(summary)
        return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
