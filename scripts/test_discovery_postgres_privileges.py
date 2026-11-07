"""Real PostgreSQL privilege-negative tests for a non-production database.

This script deliberately makes no row changes: reads use LIMIT 0, and writes
use WHERE FALSE. It is not an API test. Do not point it at production. It is
created for the pre-live validation step and is not run automatically by the
mock test suite.
"""
import asyncio
import os
import re
import sys
from urllib.parse import urlsplit

import asyncpg


DENIED_TABLE_READS = {
    "public.users": "SELECT id FROM public.users LIMIT 0",
    "public.account_tokens": "SELECT id FROM public.account_tokens LIMIT 0",
    "public.admin_users": "SELECT id FROM public.admin_users LIMIT 0",
    "public.submissions": "SELECT id FROM public.submissions LIMIT 0",
    "public.moderation_audit_events": "SELECT id FROM public.moderation_audit_events LIMIT 0",
}
DENIED_COLUMN_READS = {
    "requester identity": "SELECT requested_by FROM public.opportunity_discovery_runs LIMIT 0",
    "control updater identity": "SELECT updated_by FROM public.opportunity_discovery_control LIMIT 0",
    "source terms reviewer identity": "SELECT terms_reviewed_by FROM public.opportunity_discovery_sources LIMIT 0",
    "candidate reviewer identity": "SELECT reviewed_by FROM public.opportunity_discovery_candidates LIMIT 0",
}
DENIED_WRITES = {
    "public opportunity update": "UPDATE public.opportunities SET name = '__privilege_probe__' WHERE FALSE",
    "request cap update": "UPDATE public.opportunity_discovery_runs SET requested_limit = requested_limit WHERE FALSE",
    "requester update": "UPDATE public.opportunity_discovery_runs SET requested_by = requested_by WHERE FALSE",
    "request expiry update": "UPDATE public.opportunity_discovery_runs SET expires_at = expires_at WHERE FALSE",
}


def _required_env(name: str) -> str:
    value = (os.environ.get(name) or "").strip()
    if not value:
        raise RuntimeError(f"missing_{name.lower()}")
    return value


def _database_name(database_url: str) -> str:
    parsed = urlsplit(database_url)
    if parsed.scheme not in {"postgresql", "postgres", "postgresql+asyncpg"}:
        raise RuntimeError("postgresql_url_required")
    return parsed.path.strip("/").split("/", 1)[0]


def _asyncpg_dsn(database_url: str) -> str:
    if database_url.startswith("postgresql+asyncpg://"):
        return "postgresql://" + database_url.removeprefix("postgresql+asyncpg://")
    return database_url


async def _expect_denied(connection: asyncpg.Connection, label: str, query: str) -> None:
    try:
        await connection.execute(query)
    except asyncpg.InsufficientPrivilegeError:
        return
    except asyncpg.PostgresError as exc:
        # Missing relations/columns are not proof of a privilege boundary.
        raise AssertionError(f"{label}: expected SQLSTATE 42501, got {exc.sqlstate}") from None
    raise AssertionError(f"{label}: collector unexpectedly had access")


async def _assert_relations_exist(connection: asyncpg.Connection) -> None:
    names = list(DENIED_TABLE_READS) + ["public.opportunities"]
    for relation in names:
        exists = await connection.fetchval("SELECT to_regclass($1) IS NOT NULL", relation)
        if not exists:
            raise RuntimeError(f"nonproduction_schema_missing_{relation.split('.')[-1]}")


async def main() -> None:
    if (os.environ.get("DISCOVERY_PRIVILEGE_TEST_NONPROD_CONFIRM") or "") != "YES":
        raise RuntimeError("set_DISCOVERY_PRIVILEGE_TEST_NONPROD_CONFIRM_to_YES_after_verifying_this_is_nonproduction")

    admin_url = _required_env("DISCOVERY_PRIVILEGE_TEST_ADMIN_URL")
    collector_url = _required_env("DISCOVERY_PRIVILEGE_TEST_COLLECTOR_URL")
    expected_db = _required_env("DISCOVERY_PRIVILEGE_TEST_DATABASE_NAME")
    admin_db = _database_name(admin_url)
    collector_db = _database_name(collector_url)
    if admin_db != collector_db or admin_db != expected_db:
        raise RuntimeError("admin_collector_and_confirmed_database_names_do_not_match")
    if not re.search(r"(?:qa|test|staging|sandbox)", admin_db, re.I):
        raise RuntimeError("database_name_does_not_look_nonproduction")

    admin = collector = None
    try:
        admin = await asyncpg.connect(_asyncpg_dsn(admin_url), command_timeout=10)
        actual_db = await admin.fetchval("SELECT current_database()")
        if actual_db != expected_db:
            raise RuntimeError("connected_database_does_not_match_confirmed_name")
        await _assert_relations_exist(admin)

        collector = await asyncpg.connect(_asyncpg_dsn(collector_url), command_timeout=10)
        collector_db_actual = await collector.fetchval("SELECT current_database()")
        collector_user = await collector.fetchval("SELECT current_user")
        if collector_db_actual != expected_db or collector_user != "radar_discovery_collector":
            raise RuntimeError("collector_connection_identity_mismatch")

        # Necessary request/control reads and the one permitted status-column
        # update must be accepted without returning or changing any rows.
        await collector.execute(
            "SELECT id, source_id, status, requested_at, expires_at, requested_limit, "
            "audience_review_override FROM public.opportunity_discovery_runs LIMIT 0"
        )
        await collector.execute(
            "SELECT id, global_enabled, privacy_notice_confirmed, "
            "retention_policy_confirmed, audience_gate_confirmed, "
            "min_explicit_non_us_share FROM public.opportunity_discovery_control LIMIT 0"
        )
        await collector.execute(
            "UPDATE public.opportunity_discovery_runs SET status = status WHERE FALSE"
        )

        for relation, query in DENIED_TABLE_READS.items():
            await _expect_denied(collector, f"table read {relation}", query)
        for label, query in DENIED_COLUMN_READS.items():
            await _expect_denied(collector, label, query)
        for label, query in DENIED_WRITES.items():
            await _expect_denied(collector, label, query)
    finally:
        if collector is not None:
            await collector.close()
        if admin is not None:
            await admin.close()

    print("PASS: PostgreSQL collector access passed the non-production negative checks; no rows were changed.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        # Never print connection URLs, passwords, query parameters, or DB error text.
        print(f"FAIL: {type(exc).__name__}", file=sys.stderr)
        raise SystemExit(1)
