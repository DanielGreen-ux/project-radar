"""Fetch one page of Web3.Career listings and stage them for human review.

    python -m scripts.web3career_stage --dry-run         # fetch + normalize only
    python -m scripts.web3career_stage --limit 5         # stage for review

What this does: fetches, normalizes, and writes rows into the generic intake
queue. What it does NOT do: publish anything. Every record lands as a queued
candidate for an admin to approve at /radar-console/fetch-review.

Requirements, all reported by name if missing:
    WEB3CAREER_API_TOKEN            the API token (never printed)
    DATABASE_URL                    the application database
    GENERIC_INTAKE_QUEUE_ENABLED    must be true, or staging is refused by design

The token is read from the environment only. This script contains no network
code of its own - it calls the client, which validates limits and retries.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402
from app.services.discovery.web3career_client import (  # noqa: E402
    API_MAX_LIMIT,
    Web3CareerClient,
    Web3CareerClientError,
    Web3CareerConfigurationError,
)
from app.services.discovery.web3career_staging import (  # noqa: E402
    MAX_ITEMS_PER_RUN,
    SOURCE_KEY,
    run_web3career_staging,
)


def describe_database() -> str:
    """Host and database name only, so the target is visible and no secret is printed."""
    from sqlalchemy.engine import make_url

    try:
        url = make_url(settings.database_url)
    except Exception:
        return "(unparsed DATABASE_URL)"
    return f"{url.host or 'local'}/{url.database or '(none)'}"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Stage one page of Web3.Career listings for human review."
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=5,
        help=f"records to request, 1..{API_MAX_LIMIT} and at most {MAX_ITEMS_PER_RUN}",
    )
    parser.add_argument(
        "--item-limit",
        type=int,
        help="stage at most this many of the fetched records (default: the source row's limit)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="fetch and normalize only; nothing is written to the database",
    )
    parser.add_argument("--tag", help="lowercase tag slug, e.g. solidity")
    parser.add_argument("--country", help="lowercase country slug, e.g. united-states")
    parser.add_argument("--remote", action="store_true", help="remote listings only")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if not settings.generic_intake_queue_enabled:
        print(
            "GENERIC_INTAKE_QUEUE_ENABLED is false. Staging is refused by design; the queue has its "
            "own kill switch and this script does not override it.",
            file=sys.stderr,
        )
        return 2

    if not args.dry_run and "sqlite" not in settings.database_url and "postgres" not in settings.database_url:
        print("DATABASE_URL does not look like a database URL.", file=sys.stderr)
        return 2

    if not args.dry_run:
        print(f"database: {describe_database()}")
    client = Web3CareerClient()
    try:
        report = asyncio.run(
            run_web3career_staging(
                client=client,
                limit=args.limit,
                item_limit=args.item_limit,
                dry_run=args.dry_run,
                tag=args.tag,
                country=args.country,
                remote=True if args.remote else None,
            )
        )
    except Web3CareerConfigurationError as exc:
        print(f"Configuration problem: {exc}", file=sys.stderr)
        return 2
    except Web3CareerClientError as exc:
        print(f"Fetch failed: {exc}", file=sys.stderr)
        return 1

    for line in report.lines():
        print(line)

    if report.dry_run:
        print("\nDry run: nothing was written. Drop --dry-run to stage these for review.")
    elif report.staged or report.refreshed:
        print(f"\nReview at /radar-console/fetch-review (source {SOURCE_KEY}).")
        print("Nothing is public until an admin approves it there.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
