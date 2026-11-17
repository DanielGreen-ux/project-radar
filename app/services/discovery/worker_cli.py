"""One-shot process entrypoint for an isolated Grants.gov collector job.

The process reads only discovery-specific environment variables. It never
loads the web application's Settings or `.env`, and refuses known main-app
secrets if the dispatcher accidentally passes them through.
"""
from dataclasses import dataclass
import argparse
import asyncio
import ipaddress
import os
import sys
from typing import Mapping, Sequence
from urllib.parse import urlsplit

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.services.discovery.worker import WorkerRuntime, run_grants_gov_once


REQUIRED_ENV = (
    "OPPORTUNITY_DISCOVERY_ENABLED",
    "DISCOVERY_DATABASE_URL",
    "DISCOVERY_FINGERPRINT_KEY",
    "DISCOVERY_CONTACT_URL",
)
FORBIDDEN_ENV = (
    "DATABASE_URL",
    "SECRET_KEY",
    "SMTP_USERNAME",
    "SMTP_PASSWORD",
)


class WorkerConfigError(ValueError):
    """Configuration error containing only a safe, non-secret code."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class WorkerConfig:
    database_url: str
    fingerprint_key: str
    contact_url: str


def load_worker_config(environ: Mapping[str, str] | None = None) -> WorkerConfig:
    """Validate a minimal environment without reading a dotenv or app config."""
    env = os.environ if environ is None else environ

    if any((env.get(name) or "").strip() for name in FORBIDDEN_ENV):
        raise WorkerConfigError("main_application_secret_present")

    missing = [name for name in REQUIRED_ENV if not (env.get(name) or "").strip()]
    if missing:
        # Names are safe to report; values and URLs are never echoed.
        raise WorkerConfigError("discovery_worker_configuration_missing")

    if (env["OPPORTUNITY_DISCOVERY_ENABLED"] or "").strip().lower() != "true":
        raise WorkerConfigError("environment_kill_switch_off")

    database_url = env["DISCOVERY_DATABASE_URL"].strip()
    try:
        database = urlsplit(database_url)
        _database_port = database.port
    except ValueError as exc:
        raise WorkerConfigError("collector_database_url_invalid") from exc
    if (
        database.scheme != "postgresql+asyncpg"
        or not database.hostname
        or database.username != "radar_discovery_collector"
        or not database.path.strip("/")
    ):
        raise WorkerConfigError("collector_database_must_be_async_postgresql")

    fingerprint_key = env["DISCOVERY_FINGERPRINT_KEY"].strip()
    if len(fingerprint_key) < 32:
        raise WorkerConfigError("fingerprint_key_missing_or_short")

    contact_url = env["DISCOVERY_CONTACT_URL"].strip()
    try:
        contact = urlsplit(contact_url)
        _contact_port = contact.port
    except ValueError as exc:
        raise WorkerConfigError("contact_url_invalid") from exc
    if (
        contact.scheme.lower() != "https"
        or not contact.hostname
        or contact.username
        or contact.password
        or contact.query
        or contact.fragment
        or contact.hostname.lower() in {"localhost", "127.0.0.1", "::1"}
    ):
        raise WorkerConfigError("contact_url_must_be_public_https")
    try:
        contact_ip = ipaddress.ip_address(contact.hostname)
    except ValueError:
        contact_ip = None
    if contact_ip is not None and not contact_ip.is_global:
        raise WorkerConfigError("contact_url_must_be_public_https")

    return WorkerConfig(
        database_url=database_url,
        fingerprint_key=fingerprint_key,
        contact_url=contact_url,
    )


async def run_one_shot(run_id: int, config: WorkerConfig) -> tuple[int, str]:
    """Execute exactly one queued run, dispose the pool, and return safe status."""
    runtime = WorkerRuntime(
        opportunity_discovery_enabled=True,
        discovery_database_url=config.database_url,
        discovery_fingerprint_key=config.fingerprint_key,
        discovery_contact_url=config.contact_url,
    )
    engine = create_async_engine(
        config.database_url,
        echo=False,
        future=True,
        pool_size=1,
        max_overflow=0,
        pool_pre_ping=True,
    )
    sessions = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    try:
        status = await run_grants_gov_once(run_id, sessions, runtime=runtime)
        status = status or "not_claimable"
        if status in {"completed", "expired", "blocked", "not_claimable"}:
            return 0, status
        return 2, status
    finally:
        await engine.dispose()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="radar-grants-gov-worker",
        description="Atomically claim one queued, unexpired discovery request, then exit.",
    )
    parser.add_argument("--run-id", required=True, type=int, help="queued run ID")
    return parser


def main(argv: Sequence[str] | None = None, *, environ: Mapping[str, str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.run_id < 1:
        print("ERROR: run_id_must_be_positive", file=sys.stderr)
        return 2
    try:
        config = load_worker_config(environ)
    except WorkerConfigError as exc:
        print(f"ERROR: {exc.code}", file=sys.stderr)
        return 2

    try:
        exit_code, status = asyncio.run(run_one_shot(args.run_id, config))
    except Exception as exc:
        # Never print exception text, which may contain a DB URL or response data.
        print(f"ERROR: worker_failed ({type(exc).__name__})", file=sys.stderr)
        return 3

    if status == "not_claimable":
        print(f"Discovery request {args.run_id}: no queued, unexpired request was claimable; no API request was sent.")
    elif status == "blocked":
        print(f"Discovery request {args.run_id}: worker gates are off; it remains queued and no API request was sent.")
    else:
        print(f"Discovery request {args.run_id}: {status}")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
