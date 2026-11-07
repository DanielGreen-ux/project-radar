"""Offline static checks for the Grants.gov collector's privilege boundaries."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
SQL_PATH = ROOT / "scripts" / "grant_discovery_collector_role.sql"
CLIENT_PATH = ROOT / "app" / "services" / "discovery" / "grants_gov_client.py"
WORKER_PATH = ROOT / "app" / "services" / "discovery" / "worker.py"
ROUTE_PATH = ROOT / "app" / "routes" / "admin_discovery.py"
WORKER_CLI_PATH = ROOT / "app" / "services" / "discovery" / "worker_cli.py"
TEMPLATE_PATH = ROOT / "app" / "templates" / "admin" / "opportunity_discovery.html"
MIGRATION_PATH = ROOT / "alembic" / "versions" / "f6a20261028_grants_gov_discovery_pilot.py"

TABLE_ALLOWLIST = {
    "opportunity_discovery_candidates": {"INSERT", "UPDATE"},
    "opportunity_discovery_seen_keys": {"SELECT", "INSERT", "UPDATE"},
    "opportunity_discovery_candidate_events": {"INSERT"},
}
COLUMN_ALLOWLIST = {
    "opportunity_discovery_control": {
        "SELECT": {
            "id", "global_enabled", "privacy_notice_confirmed",
            "retention_policy_confirmed", "audience_gate_confirmed",
            "min_explicit_non_us_share",
        },
    },
    "opportunity_discovery_sources": {
        "SELECT": {"id", "enabled", "terms_reviewed_at"},
    },
    "opportunity_discovery_runs": {
        "SELECT": {
            "id", "source_id", "status", "requested_at", "expires_at",
            "started_at", "finished_at", "cursor_before", "cursor_after",
            "requested_limit", "audience_review_override", "parser_version",
            "http_status", "error_code", "failure_streak", "counters",
        },
        "UPDATE": {
            "status", "started_at", "finished_at", "cursor_after",
            "parser_version", "http_status", "error_code", "failure_streak",
            "counters",
        },
    },
    "opportunity_discovery_candidates": {
        "SELECT": {
            "id", "source_id", "fingerprint", "status", "content_hash", "source_status",
        },
    },
}
SEQUENCE_ALLOWLIST = {
    "opportunity_discovery_candidates_id_seq",
    "opportunity_discovery_seen_keys_id_seq",
    "opportunity_discovery_candidate_events_id_seq",
}


def main() -> None:
    sql = SQL_PATH.read_text(encoding="utf-8")
    uncommented = re.sub(r"--[^\n]*", "", sql)
    grant_statements = re.findall(r"\bGRANT\b[^;]*;", uncommented, flags=re.I | re.S)

    table_grants: dict[str, set[str]] = {}
    column_grants: dict[str, dict[str, set[str]]] = {}
    sequence_grants: dict[str, set[str]] = {}
    schema_grants: list[tuple[str, str]] = []
    dynamic_connect_seen = False

    for statement in grant_statements:
        if re.search(
            r"GRANT\s+CONNECT\s+ON\s+DATABASE\s+%I\s+TO\s+radar_discovery_collector",
            statement,
            flags=re.I,
        ):
            dynamic_connect_seen = True
            continue
        column_match = re.fullmatch(
            r"\s*GRANT\s+(.+?)\s*\((.*?)\)\s+ON\s+TABLE\s+"
            r"public\.([a-z_]+)\s+TO\s+radar_discovery_collector\s*;\s*",
            statement,
            flags=re.I | re.S,
        )
        if column_match:
            privilege_text, columns_text, table_name = column_match.groups()
            privileges = {part.strip().upper() for part in privilege_text.split(",")}
            assert len(privileges) == 1, f"Unexpected mixed column privilege: {statement}"
            privilege = next(iter(privileges))
            assert table_name in COLUMN_ALLOWLIST, f"Unexpected column-grant table: {table_name}"
            assert privilege in COLUMN_ALLOWLIST[table_name], (
                f"Unexpected privilege on {table_name}: {privilege}"
            )
            table_privileges = column_grants.setdefault(table_name, {})
            assert privilege not in table_privileges, f"Duplicate column grant: {table_name}/{privilege}"
            table_privileges[privilege] = {
                part.strip() for part in columns_text.split(",") if part.strip()
            }
            continue

        match = re.fullmatch(
            r"\s*GRANT\s+(.+?)\s+ON\s+(SCHEMA|TABLE|SEQUENCE)\s+(.+?)\s+"
            r"TO\s+radar_discovery_collector\s*;\s*",
            statement,
            flags=re.I | re.S,
        )
        assert match, f"Unexpected GRANT statement: {statement.strip()}"
        privilege_text, object_type, object_text = match.groups()
        privileges = {part.strip().upper() for part in privilege_text.split(",")}
        object_names = [part.strip() for part in object_text.split(",")]
        assert object_names and all(object_names), f"Bad object list: {statement}"

        if object_type.upper() == "SCHEMA":
            assert privileges == {"USAGE"}
            assert object_names == ["public"]
            schema_grants.extend((name, next(iter(privileges))) for name in object_names)
        elif object_type.upper() == "TABLE":
            for qualified_name in object_names:
                schema_name, separator, table_name = qualified_name.partition(".")
                assert separator and schema_name == "public", (
                    f"Collector table grant is not schema-qualified: {qualified_name}"
                )
                assert table_name in TABLE_ALLOWLIST, f"Unexpected collector table grant: {table_name}"
                assert table_name not in table_grants, f"Duplicate table grant: {table_name}"
                table_grants[table_name] = privileges
        elif object_type.upper() == "SEQUENCE":
            for qualified_name in object_names:
                schema_name, separator, sequence_name = qualified_name.partition(".")
                assert separator and schema_name == "public", (
                    f"Collector sequence grant is not schema-qualified: {qualified_name}"
                )
                assert sequence_name in SEQUENCE_ALLOWLIST, (
                    f"Unexpected collector sequence grant: {sequence_name}"
                )
                assert sequence_name not in sequence_grants, (
                    f"Duplicate sequence grant: {sequence_name}"
                )
                sequence_grants[sequence_name] = privileges

    assert dynamic_connect_seen, "Missing explicit CONNECT grant on the current database"
    assert schema_grants == [("public", "USAGE")]
    assert table_grants == TABLE_ALLOWLIST, f"Table grant mismatch: {table_grants}"
    assert column_grants == COLUMN_ALLOWLIST, f"Column grant mismatch: {column_grants}"
    assert "reviewed_by" not in column_grants["opportunity_discovery_candidates"]["SELECT"]
    assert "requested_by" not in column_grants["opportunity_discovery_runs"]["SELECT"]
    assert "requested_by" not in column_grants["opportunity_discovery_runs"]["UPDATE"]
    assert "requested_limit" not in column_grants["opportunity_discovery_runs"]["UPDATE"]
    assert "audience_review_override" not in column_grants["opportunity_discovery_runs"]["UPDATE"]
    assert "expires_at" not in column_grants["opportunity_discovery_runs"]["UPDATE"]
    assert sequence_grants == {name: {"USAGE", "SELECT"} for name in SEQUENCE_ALLOWLIST}
    assert not re.search(r"\bGRANT\b[^;]*\bTO\s+PUBLIC\b", uncommented, re.I | re.S)

    for required in (
        "LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE",
        "NOREPLICATION NOBYPASSRLS",
        "REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM radar_discovery_collector",
        "REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM radar_discovery_collector",
        "REVOKE ALL PRIVILEGES ON ALL FUNCTIONS IN SCHEMA public FROM radar_discovery_collector",
        "REVOKE ALL PRIVILEGES (%I) ON TABLE %I.%I FROM radar_discovery_collector",
        "REVOKE CREATE ON SCHEMA public FROM radar_discovery_collector",
        "has_table_privilege(",
        "has_column_privilege(",
        "allowed_columns(table_name, column_name, privilege_type)",
        "allowed_columns.column_name = attribute.attname",
        "expected_columns(table_name, column_name, privilege_type)",
        "has_sequence_privilege(",
        "has_function_privilege(",
        "has_database_privilege(",
        "has_schema_privilege(",
        "pg_default_acl",
        "aclexplode(default_acl.defaclacl)",
        "proc_row.prosecdef",
        "member_role.rolname = 'radar_discovery_collector'",
        "owner_role.rolname = 'radar_discovery_collector'",
    ):
        assert required in uncommented, f"Missing static privilege safeguard: {required}"

    client = CLIENT_PATH.read_text(encoding="utf-8")
    for required in (
        'API_HOST = "api.grants.gov"',
        'SEARCH_PATH = "/v1/api/search2"',
        'DETAIL_PATH = "/v1/api/fetchOpportunity"',
        "MAX_ATTEMPTS = 2",
        "_public_ip_addresses(API_HOST)",
        "peer != expected",
        "server_hostname=self._tls_hostname",
        "response.read(max_bytes + 1)",
        "if 300 <= status < 400",
        "exc.status_code == 429",
        "500 <= exc.status_code <= 599",
    ):
        assert required in client, f"Missing network safeguard: {required}"

    worker = WORKER_PATH.read_text(encoding="utf-8")
    assert "async def run_grants_gov_background" not in worker
    assert "create_async_engine" not in worker
    assert "from app.config" not in worker
    assert 'OpportunityDiscoveryRun.status == "queued"' in worker
    assert "OpportunityDiscoveryRun.expires_at > claimed_at" in worker
    assert 'OpportunityDiscoveryRun.status == "running"' in worker
    assert "OpportunityDiscoveryRun.requested_by" not in worker
    assert "OpportunityDiscoveryRun.requested_limit =" not in worker
    candidate_query = worker.split("select(OpportunityDiscoveryCandidate)", 1)[1].split(".where(", 1)[0]
    for selected_column in ("id", "source_id", "fingerprint", "status", "content_hash", "source_status"):
        assert f"OpportunityDiscoveryCandidate.{selected_column}" in candidate_query
    assert "reviewed_by" not in candidate_query
    assert len(re.findall(r"candidate\.reviewed_by\s*=", worker)) == 2
    assert "raiseload=True" in worker
    assert "attribute_names=[\"enabled\", \"terms_reviewed_at\"]" in worker

    route = ROUTE_PATH.read_text(encoding="utf-8")
    assert "BackgroundTasks" not in route
    assert "run_grants_gov_background" not in route
    assert "run_grants_gov_once" not in route
    assert "async def queue_discovery_run_request" in route
    assert "requested_by=admin.username" in route
    assert "expires_at=requested_at + timedelta(hours=24)" in route
    assert 'if run.status != "queued"' in route
    assert 'OpportunityDiscoveryRun.status == "completed"' in route

    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    assert "Queued. Worker not connected. An operator must run it." in template
    assert "Queue manual run request" in template
    assert "Run Grants.gov pilot" not in template

    migration = MIGRATION_PATH.read_text(encoding="utf-8")
    assert "requested_by" in migration and "expires_at" in migration
    assert "audit_opportunity_discovery_run_status" in migration
    assert "SECURITY DEFINER" in migration
    assert "REVOKE ALL ON FUNCTION public.audit_opportunity_discovery_run_status() FROM PUBLIC" in migration

    worker_cli = WORKER_CLI_PATH.read_text(encoding="utf-8")
    assert "from app.config import" not in worker_cli
    assert "env_file=" not in worker_cli
    assert "load_worker_config" in worker_cli
    assert "DATABASE_URL" in worker_cli  # only the fail-closed forbidden-name list
    assert "run_grants_gov_once(run_id, sessions, runtime=runtime)" in worker_cli
    assert "session.get(OpportunityDiscoveryRun" not in worker_cli
    assert "Atomically claim one queued, unexpired" in worker_cli
    assert "asyncio.run(run_one_shot(args.run_id, config))" in worker_cli
    assert "create_async_engine(\n        config.database_url" in worker_cli

    print(
        "PASS: static collector column allowlist, queue-only admin boundary, atomic claim, "
        "audit trigger, network boundaries, and isolated CLI wiring verified; no database was contacted."
    )


if __name__ == "__main__":
    main()
