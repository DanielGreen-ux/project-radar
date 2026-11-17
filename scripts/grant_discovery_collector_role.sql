-- Least-privilege Grants.gov collector role.
-- Run only as a database security administrator with CREATEROLE and the needed
-- grant authority, after `alembic upgrade head`; start in the intended
-- non-production Radar database. Set the password separately via the
-- host/database secret manager; never put credentials in this file or chat.
--
-- The collector may read only the columns needed from its queued run request
-- and discovery control/source configuration. It updates only run-state/log
-- columns, scoped by run ID in the worker, and writes candidate/seen-key/event
-- data. It cannot create requests, change requester/cap/expiry fields, or read
-- user/admin/session/public-content tables.

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_roles WHERE rolname = 'radar_discovery_collector'
    ) THEN
        CREATE ROLE radar_discovery_collector
            LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
            NOREPLICATION NOBYPASSRLS;
    END IF;
END
$$;

-- Normalize an existing role too; CREATE ROLE's options do not change a
-- previously-created role. The application user must not be able to SET ROLE
-- into any broad role through an inherited membership.
ALTER ROLE radar_discovery_collector
    LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS;
ALTER ROLE radar_discovery_collector SET search_path = pg_catalog, public;

DO $$
DECLARE
    granted_role record;
BEGIN
    FOR granted_role IN
        SELECT parent_role.rolname
        FROM pg_auth_members AS membership
        JOIN pg_roles AS parent_role ON parent_role.oid = membership.roleid
        JOIN pg_roles AS member_role ON member_role.oid = membership.member
        WHERE member_role.rolname = 'radar_discovery_collector'
    LOOP
        EXECUTE format(
            'REVOKE %I FROM radar_discovery_collector',
            granted_role.rolname
        );
    END LOOP;
END
$$;

DO $$
BEGIN
    EXECUTE format(
        'GRANT CONNECT ON DATABASE %I TO radar_discovery_collector',
        current_database()
    );
END
$$;

GRANT USAGE ON SCHEMA public TO radar_discovery_collector;
REVOKE CREATE ON SCHEMA public FROM radar_discovery_collector;

-- Remove direct table/sequence grants previously assigned to this role in the
-- application schema, then grant only the explicit allowlist below.
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM radar_discovery_collector;
REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM radar_discovery_collector;
REVOKE ALL PRIVILEGES ON ALL FUNCTIONS IN SCHEMA public FROM radar_discovery_collector;

-- Clear prior column-only grants too; table-level REVOKE alone is not a
-- sufficient audit for PostgreSQL's separate column ACLs.
DO $$
DECLARE
    granted_column record;
BEGIN
    FOR granted_column IN
        SELECT namespace.nspname, relation.relname, attribute.attname
        FROM pg_class AS relation
        JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
        JOIN pg_attribute AS attribute ON attribute.attrelid = relation.oid
        WHERE namespace.nspname = 'public'
          AND relation.relkind IN ('r', 'p', 'v', 'f')
          AND attribute.attnum > 0
          AND NOT attribute.attisdropped
    LOOP
        EXECUTE format(
            'REVOKE ALL PRIVILEGES (%I) ON TABLE %I.%I FROM radar_discovery_collector',
            granted_column.attname,
            granted_column.nspname,
            granted_column.relname
        );
    END LOOP;
END
$$;

-- Read-only minimal configuration; grant column SELECT only. This prevents
-- reading admin usernames stored in `updated_by`, `terms_reviewed_by`, and
-- `circuit_reset_by` while allowing the worker to read its gates.
GRANT SELECT (
    id, global_enabled, privacy_notice_confirmed, retention_policy_confirmed,
    audience_gate_confirmed, min_explicit_non_us_share
) ON TABLE public.opportunity_discovery_control TO radar_discovery_collector;
GRANT SELECT (
    id, enabled, terms_reviewed_at
) ON TABLE public.opportunity_discovery_sources TO radar_discovery_collector;

-- The worker reads only one request's non-identity fields. It cannot read the
-- requester, insert a run, or alter who requested it, its expiry, source, or
-- server-set cap. UPDATE is column-scoped; every worker mutation includes the
-- claimed request's ID (and a running/queued state predicate).
GRANT SELECT (
    id, source_id, status, requested_at, expires_at, started_at, finished_at,
    cursor_before, cursor_after, requested_limit, audience_review_override,
    parser_version, http_status, error_code, failure_streak, counters
) ON TABLE public.opportunity_discovery_runs TO radar_discovery_collector;
GRANT UPDATE (
    status, started_at, finished_at, cursor_after, parser_version, http_status,
    error_code, failure_streak, counters
) ON TABLE public.opportunity_discovery_runs TO radar_discovery_collector;

-- Row-level security further limits the collector to the single active manual
-- request. The web queue enforces one active request globally, and the current
-- pilot has one source. Terminal history is never visible or mutable to this
-- role. Table owners/main-app admins retain normal access.
ALTER TABLE public.opportunity_discovery_runs ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS radar_discovery_collector_select_active_run
    ON public.opportunity_discovery_runs;
CREATE POLICY radar_discovery_collector_select_active_run
    ON public.opportunity_discovery_runs
    FOR SELECT TO radar_discovery_collector
    USING (status IN ('queued', 'running'));
DROP POLICY IF EXISTS radar_discovery_collector_update_active_run
    ON public.opportunity_discovery_runs;
CREATE POLICY radar_discovery_collector_update_active_run
    ON public.opportunity_discovery_runs
    FOR UPDATE TO radar_discovery_collector
    USING (status IN ('queued', 'running'))
    WITH CHECK (status IN ('running', 'completed', 'failed', 'cancelled', 'expired'));

-- Candidate SELECT is also column-scoped. In particular, `reviewed_by` is
-- excluded so the collector cannot read reviewer/admin usernames.
GRANT SELECT, INSERT, UPDATE ON TABLE public.opportunity_discovery_seen_keys
TO radar_discovery_collector;
GRANT SELECT (
    id, source_id, fingerprint, status, content_hash, source_status
) ON TABLE public.opportunity_discovery_candidates TO radar_discovery_collector;
GRANT INSERT, UPDATE ON TABLE public.opportunity_discovery_candidates
TO radar_discovery_collector;

-- Machine events are append-only for the collector.
GRANT INSERT ON TABLE public.opportunity_discovery_candidate_events
TO radar_discovery_collector;

-- Integer primary-key sequences used by collector INSERTs (the collector
-- never inserts a run request).
GRANT USAGE, SELECT ON SEQUENCE
    public.opportunity_discovery_candidates_id_seq,
    public.opportunity_discovery_seen_keys_id_seq,
    public.opportunity_discovery_candidate_events_id_seq
TO radar_discovery_collector;

-- POST-APPLY VERIFICATION — run as a database security administrator and inspect every result.
-- The first query must return zero rows: no effective privilege beyond the
-- allowlist, including privileges inherited from PUBLIC or role membership.
WITH allowed(table_name, privilege_type) AS (
    VALUES
        ('opportunity_discovery_candidates', 'INSERT'),
        ('opportunity_discovery_candidates', 'UPDATE'),
        ('opportunity_discovery_seen_keys', 'SELECT'),
        ('opportunity_discovery_seen_keys', 'INSERT'),
        ('opportunity_discovery_seen_keys', 'UPDATE'),
        ('opportunity_discovery_candidate_events', 'INSERT')
), privileges(privilege_type) AS (
    VALUES ('SELECT'), ('INSERT'), ('UPDATE'), ('DELETE'),
           ('TRUNCATE'), ('REFERENCES'), ('TRIGGER')
)
SELECT namespace.nspname, relation.relname, privileges.privilege_type
FROM pg_class AS relation
JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
CROSS JOIN privileges
WHERE namespace.nspname = 'public'
  AND relation.relkind IN ('r', 'p', 'v', 'm', 'f')
  AND has_table_privilege(
      'radar_discovery_collector', relation.oid, privileges.privilege_type
  )
  AND NOT EXISTS (
      SELECT 1 FROM allowed
      WHERE allowed.table_name = relation.relname
        AND allowed.privilege_type = privileges.privilege_type
  )
ORDER BY namespace.nspname, relation.relname, privileges.privilege_type;

-- RLS must be enabled, and the following expected-policy check must return
-- zero rows. Inspect the policy listing immediately after it; there must be
-- exactly these two collector policies with no broader PUBLIC policy.
WITH expected(policyname, cmd) AS (
    VALUES
        ('radar_discovery_collector_select_active_run', 'SELECT'),
        ('radar_discovery_collector_update_active_run', 'UPDATE')
)
SELECT expected.policyname, expected.cmd
FROM expected
LEFT JOIN pg_policies AS policy
  ON policy.schemaname = 'public'
 AND policy.tablename = 'opportunity_discovery_runs'
 AND policy.policyname = expected.policyname
WHERE policy.policyname IS NULL
   OR policy.cmd <> expected.cmd
   OR policy.roles <> ARRAY['radar_discovery_collector']::name[];

SELECT namespace.nspname, relation.relname, relation.relrowsecurity,
       relation.relforcerowsecurity
FROM pg_class AS relation
JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
WHERE namespace.nspname = 'public'
  AND relation.relname = 'opportunity_discovery_runs';

SELECT schemaname, tablename, policyname, permissive, roles, cmd, qual, with_check
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename = 'opportunity_discovery_runs'
ORDER BY policyname;

-- Any table privilege in another non-system application schema is unexpected
-- and must return zero rows; only the explicit public-schema allowlist is used.
SELECT namespace.nspname, relation.relname, privileges.privilege_type
FROM pg_class AS relation
JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
CROSS JOIN (
    VALUES ('SELECT'), ('INSERT'), ('UPDATE'), ('DELETE'),
           ('TRUNCATE'), ('REFERENCES'), ('TRIGGER')
) AS privileges(privilege_type)
WHERE namespace.nspname <> 'public'
  AND namespace.nspname <> 'information_schema'
  AND namespace.nspname !~ '^pg_'
  AND relation.relkind IN ('r', 'p', 'v', 'm', 'f')
  AND has_table_privilege(
      'radar_discovery_collector', relation.oid, privileges.privilege_type
  )
ORDER BY namespace.nspname, relation.relname, privileges.privilege_type;

-- Column-level SELECT/UPDATE is restricted to an exact allowlist so
-- requester/reviewer/admin usernames and request caps cannot be read/changed.
-- Table-wide discovery writes are checked separately; any other column
-- privilege is a failure.
WITH table_wide_allowlist(table_name, privilege_type) AS (
    VALUES
        ('opportunity_discovery_candidates', 'INSERT'),
        ('opportunity_discovery_candidates', 'UPDATE'),
        ('opportunity_discovery_seen_keys', 'SELECT'),
        ('opportunity_discovery_seen_keys', 'INSERT'),
        ('opportunity_discovery_seen_keys', 'UPDATE'),
        ('opportunity_discovery_candidate_events', 'INSERT')
), allowed_columns(table_name, column_name, privilege_type) AS (
    VALUES
        ('opportunity_discovery_control', 'id', 'SELECT'),
        ('opportunity_discovery_control', 'global_enabled', 'SELECT'),
        ('opportunity_discovery_control', 'privacy_notice_confirmed', 'SELECT'),
        ('opportunity_discovery_control', 'retention_policy_confirmed', 'SELECT'),
        ('opportunity_discovery_control', 'audience_gate_confirmed', 'SELECT'),
        ('opportunity_discovery_control', 'min_explicit_non_us_share', 'SELECT'),
        ('opportunity_discovery_sources', 'id', 'SELECT'),
        ('opportunity_discovery_sources', 'enabled', 'SELECT'),
        ('opportunity_discovery_sources', 'terms_reviewed_at', 'SELECT'),
        ('opportunity_discovery_runs', 'id', 'SELECT'),
        ('opportunity_discovery_runs', 'source_id', 'SELECT'),
        ('opportunity_discovery_runs', 'status', 'SELECT'),
        ('opportunity_discovery_runs', 'requested_at', 'SELECT'),
        ('opportunity_discovery_runs', 'expires_at', 'SELECT'),
        ('opportunity_discovery_runs', 'started_at', 'SELECT'),
        ('opportunity_discovery_runs', 'finished_at', 'SELECT'),
        ('opportunity_discovery_runs', 'cursor_before', 'SELECT'),
        ('opportunity_discovery_runs', 'cursor_after', 'SELECT'),
        ('opportunity_discovery_runs', 'requested_limit', 'SELECT'),
        ('opportunity_discovery_runs', 'audience_review_override', 'SELECT'),
        ('opportunity_discovery_runs', 'parser_version', 'SELECT'),
        ('opportunity_discovery_runs', 'http_status', 'SELECT'),
        ('opportunity_discovery_runs', 'error_code', 'SELECT'),
        ('opportunity_discovery_runs', 'failure_streak', 'SELECT'),
        ('opportunity_discovery_runs', 'counters', 'SELECT'),
        ('opportunity_discovery_runs', 'status', 'UPDATE'),
        ('opportunity_discovery_runs', 'started_at', 'UPDATE'),
        ('opportunity_discovery_runs', 'finished_at', 'UPDATE'),
        ('opportunity_discovery_runs', 'cursor_after', 'UPDATE'),
        ('opportunity_discovery_runs', 'parser_version', 'UPDATE'),
        ('opportunity_discovery_runs', 'http_status', 'UPDATE'),
        ('opportunity_discovery_runs', 'error_code', 'UPDATE'),
        ('opportunity_discovery_runs', 'failure_streak', 'UPDATE'),
        ('opportunity_discovery_runs', 'counters', 'UPDATE'),
        ('opportunity_discovery_candidates', 'id', 'SELECT'),
        ('opportunity_discovery_candidates', 'source_id', 'SELECT'),
        ('opportunity_discovery_candidates', 'fingerprint', 'SELECT'),
        ('opportunity_discovery_candidates', 'status', 'SELECT'),
        ('opportunity_discovery_candidates', 'content_hash', 'SELECT'),
        ('opportunity_discovery_candidates', 'source_status', 'SELECT')
), privileges(privilege_type) AS (
    VALUES ('SELECT'), ('INSERT'), ('UPDATE'), ('REFERENCES')
)
SELECT namespace.nspname, relation.relname, attribute.attname,
       privileges.privilege_type
FROM pg_class AS relation
JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
JOIN pg_attribute AS attribute ON attribute.attrelid = relation.oid
CROSS JOIN privileges
WHERE namespace.nspname = 'public'
  AND relation.relkind IN ('r', 'p', 'v', 'm', 'f')
  AND attribute.attnum > 0
  AND NOT attribute.attisdropped
  AND has_column_privilege(
      'radar_discovery_collector', relation.oid, attribute.attnum,
      privileges.privilege_type
  )
  AND NOT EXISTS (
      SELECT 1 FROM table_wide_allowlist
      WHERE table_wide_allowlist.table_name = relation.relname
        AND table_wide_allowlist.privilege_type = privileges.privilege_type
  )
  AND NOT EXISTS (
      SELECT 1 FROM allowed_columns
      WHERE allowed_columns.table_name = relation.relname
        AND allowed_columns.column_name = attribute.attname
        AND allowed_columns.privilege_type = privileges.privilege_type
  )
ORDER BY namespace.nspname, relation.relname, attribute.attname,
         privileges.privilege_type;

-- Any column-level access in another non-system application schema is also
-- unexpected and must return zero rows.
SELECT namespace.nspname, relation.relname, attribute.attname,
       privileges.privilege_type
FROM pg_class AS relation
JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
JOIN pg_attribute AS attribute ON attribute.attrelid = relation.oid
CROSS JOIN (
    VALUES ('SELECT'), ('INSERT'), ('UPDATE'), ('REFERENCES')
) AS privileges(privilege_type)
WHERE namespace.nspname <> 'public'
  AND namespace.nspname <> 'information_schema'
  AND namespace.nspname !~ '^pg_'
  AND relation.relkind IN ('r', 'p', 'v', 'm', 'f')
  AND attribute.attnum > 0
  AND NOT attribute.attisdropped
  AND has_column_privilege(
      'radar_discovery_collector', relation.oid, attribute.attnum,
      privileges.privilege_type
  )
ORDER BY namespace.nspname, relation.relname, attribute.attname,
         privileges.privilege_type;

-- This query must also return zero rows: all expected privileges are present.
WITH expected(table_name, privilege_type) AS (
    VALUES
        ('opportunity_discovery_candidates', 'INSERT'),
        ('opportunity_discovery_candidates', 'UPDATE'),
        ('opportunity_discovery_seen_keys', 'SELECT'),
        ('opportunity_discovery_seen_keys', 'INSERT'),
        ('opportunity_discovery_seen_keys', 'UPDATE'),
        ('opportunity_discovery_candidate_events', 'INSERT')
)
SELECT expected.table_name, expected.privilege_type
FROM expected
LEFT JOIN pg_class AS relation
  ON relation.relname = expected.table_name
 AND relation.relnamespace = (
     SELECT oid FROM pg_namespace WHERE nspname = 'public'
 )
WHERE relation.oid IS NULL
   OR NOT has_table_privilege(
       'radar_discovery_collector', relation.oid, expected.privilege_type
   );

-- This expected-column query must return zero rows. It also catches missing
-- discovery columns if the migration/schema differs from the reviewed plan.
WITH expected_columns(table_name, column_name, privilege_type) AS (
    VALUES
        ('opportunity_discovery_control', 'id', 'SELECT'),
        ('opportunity_discovery_control', 'global_enabled', 'SELECT'),
        ('opportunity_discovery_control', 'privacy_notice_confirmed', 'SELECT'),
        ('opportunity_discovery_control', 'retention_policy_confirmed', 'SELECT'),
        ('opportunity_discovery_control', 'audience_gate_confirmed', 'SELECT'),
        ('opportunity_discovery_control', 'min_explicit_non_us_share', 'SELECT'),
        ('opportunity_discovery_sources', 'id', 'SELECT'),
        ('opportunity_discovery_sources', 'enabled', 'SELECT'),
        ('opportunity_discovery_sources', 'terms_reviewed_at', 'SELECT'),
        ('opportunity_discovery_runs', 'id', 'SELECT'),
        ('opportunity_discovery_runs', 'source_id', 'SELECT'),
        ('opportunity_discovery_runs', 'status', 'SELECT'),
        ('opportunity_discovery_runs', 'requested_at', 'SELECT'),
        ('opportunity_discovery_runs', 'expires_at', 'SELECT'),
        ('opportunity_discovery_runs', 'started_at', 'SELECT'),
        ('opportunity_discovery_runs', 'finished_at', 'SELECT'),
        ('opportunity_discovery_runs', 'cursor_before', 'SELECT'),
        ('opportunity_discovery_runs', 'cursor_after', 'SELECT'),
        ('opportunity_discovery_runs', 'requested_limit', 'SELECT'),
        ('opportunity_discovery_runs', 'audience_review_override', 'SELECT'),
        ('opportunity_discovery_runs', 'parser_version', 'SELECT'),
        ('opportunity_discovery_runs', 'http_status', 'SELECT'),
        ('opportunity_discovery_runs', 'error_code', 'SELECT'),
        ('opportunity_discovery_runs', 'failure_streak', 'SELECT'),
        ('opportunity_discovery_runs', 'counters', 'SELECT'),
        ('opportunity_discovery_runs', 'status', 'UPDATE'),
        ('opportunity_discovery_runs', 'started_at', 'UPDATE'),
        ('opportunity_discovery_runs', 'finished_at', 'UPDATE'),
        ('opportunity_discovery_runs', 'cursor_after', 'UPDATE'),
        ('opportunity_discovery_runs', 'parser_version', 'UPDATE'),
        ('opportunity_discovery_runs', 'http_status', 'UPDATE'),
        ('opportunity_discovery_runs', 'error_code', 'UPDATE'),
        ('opportunity_discovery_runs', 'failure_streak', 'UPDATE'),
        ('opportunity_discovery_runs', 'counters', 'UPDATE'),
        ('opportunity_discovery_candidates', 'id', 'SELECT'),
        ('opportunity_discovery_candidates', 'source_id', 'SELECT'),
        ('opportunity_discovery_candidates', 'fingerprint', 'SELECT'),
        ('opportunity_discovery_candidates', 'status', 'SELECT'),
        ('opportunity_discovery_candidates', 'content_hash', 'SELECT'),
        ('opportunity_discovery_candidates', 'source_status', 'SELECT')
)
SELECT expected_columns.table_name, expected_columns.column_name,
       expected_columns.privilege_type
FROM expected_columns
LEFT JOIN pg_class AS relation
  ON relation.relname = expected_columns.table_name
 AND relation.relnamespace = (
     SELECT oid FROM pg_namespace WHERE nspname = 'public'
 )
LEFT JOIN pg_attribute AS attribute
  ON attribute.attrelid = relation.oid
 AND attribute.attname = expected_columns.column_name
 AND NOT attribute.attisdropped
WHERE relation.oid IS NULL
   OR attribute.attnum IS NULL
   OR NOT has_column_privilege(
       'radar_discovery_collector', relation.oid, attribute.attnum,
       expected_columns.privilege_type
   );

-- The following sequence privilege query must return zero rows: the collector
-- gets USAGE/SELECT only on the three discovery sequences it needs.
WITH allowed(sequence_name, privilege_type) AS (
    VALUES
        ('opportunity_discovery_candidates_id_seq', 'USAGE'),
        ('opportunity_discovery_candidates_id_seq', 'SELECT'),
        ('opportunity_discovery_seen_keys_id_seq', 'USAGE'),
        ('opportunity_discovery_seen_keys_id_seq', 'SELECT'),
        ('opportunity_discovery_candidate_events_id_seq', 'USAGE'),
        ('opportunity_discovery_candidate_events_id_seq', 'SELECT')
), privileges(privilege_type) AS (
    VALUES ('USAGE'), ('SELECT'), ('UPDATE')
)
SELECT namespace.nspname, seq_relation.relname, privileges.privilege_type
FROM pg_class AS seq_relation
JOIN pg_namespace AS namespace ON namespace.oid = seq_relation.relnamespace
CROSS JOIN privileges
WHERE namespace.nspname = 'public'
  AND seq_relation.relkind = 'S'
  AND has_sequence_privilege(
      'radar_discovery_collector', seq_relation.oid, privileges.privilege_type
  )
  AND NOT EXISTS (
      SELECT 1 FROM allowed
      WHERE allowed.sequence_name = seq_relation.relname
        AND allowed.privilege_type = privileges.privilege_type
  )
ORDER BY namespace.nspname, seq_relation.relname, privileges.privilege_type;

-- Any sequence privilege in another non-system application schema is
-- unexpected and must return zero rows.
SELECT namespace.nspname, seq_relation.relname, privileges.privilege_type
FROM pg_class AS seq_relation
JOIN pg_namespace AS namespace ON namespace.oid = seq_relation.relnamespace
CROSS JOIN (VALUES ('USAGE'), ('SELECT'), ('UPDATE')) AS privileges(privilege_type)
WHERE namespace.nspname <> 'public'
  AND namespace.nspname <> 'information_schema'
  AND namespace.nspname !~ '^pg_'
  AND seq_relation.relkind = 'S'
  AND has_sequence_privilege(
      'radar_discovery_collector', seq_relation.oid, privileges.privilege_type
  )
ORDER BY namespace.nspname, seq_relation.relname, privileges.privilege_type;

-- This expected-sequence query must return zero rows: every required sequence
-- exists and has the minimum USAGE/SELECT privileges.
WITH expected(sequence_name, privilege_type) AS (
    VALUES
        ('opportunity_discovery_candidates_id_seq', 'USAGE'),
        ('opportunity_discovery_candidates_id_seq', 'SELECT'),
        ('opportunity_discovery_seen_keys_id_seq', 'USAGE'),
        ('opportunity_discovery_seen_keys_id_seq', 'SELECT'),
        ('opportunity_discovery_candidate_events_id_seq', 'USAGE'),
        ('opportunity_discovery_candidate_events_id_seq', 'SELECT')
)
SELECT expected.sequence_name, expected.privilege_type
FROM expected
LEFT JOIN pg_class AS seq_relation
  ON seq_relation.relname = expected.sequence_name
 AND seq_relation.relnamespace = (
     SELECT oid FROM pg_namespace WHERE nspname = 'public'
 )
WHERE seq_relation.oid IS NULL
   OR NOT has_sequence_privilege(
       'radar_discovery_collector', seq_relation.oid, expected.privilege_type
   );

-- Verify no SECURITY DEFINER function in an application schema is executable
-- by this role (including access inherited from PUBLIC). This must return zero
-- rows; inspect/revoke any such exposure before enabling collection.
SELECT namespace.nspname, proc_row.oid::regprocedure AS function_signature
FROM pg_proc AS proc_row
JOIN pg_namespace AS namespace ON namespace.oid = proc_row.pronamespace
WHERE namespace.nspname <> 'information_schema'
  AND namespace.nspname !~ '^pg_'
  AND proc_row.prosecdef
  AND has_function_privilege(
      'radar_discovery_collector', proc_row.oid, 'EXECUTE'
  )
ORDER BY namespace.nspname, function_signature;

-- Verify the role has no inherited application role memberships and owns no
-- application database/schema/relation/function. Both queries must return zero.
SELECT parent_role.rolname AS inherited_role
FROM pg_auth_members AS membership
JOIN pg_roles AS parent_role ON parent_role.oid = membership.roleid
JOIN pg_roles AS member_role ON member_role.oid = membership.member
WHERE member_role.rolname = 'radar_discovery_collector';

SELECT 'database' AS object_type, db_row.datname AS object_name
FROM pg_database AS db_row
JOIN pg_roles AS owner_role ON owner_role.oid = db_row.datdba
WHERE owner_role.rolname = 'radar_discovery_collector'
UNION ALL
SELECT 'schema', namespace.nspname
FROM pg_namespace AS namespace
JOIN pg_roles AS owner_role ON owner_role.oid = namespace.nspowner
WHERE namespace.nspname <> 'information_schema'
  AND namespace.nspname !~ '^pg_'
  AND owner_role.rolname = 'radar_discovery_collector'
UNION ALL
SELECT 'relation', namespace.nspname || '.' || relation.relname
FROM pg_class AS relation
JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
JOIN pg_roles AS owner_role ON owner_role.oid = relation.relowner
WHERE namespace.nspname <> 'information_schema'
  AND namespace.nspname !~ '^pg_'
  AND owner_role.rolname = 'radar_discovery_collector'
UNION ALL
SELECT 'function', namespace.nspname || '.' || proc_row.oid::regprocedure::text
FROM pg_proc AS proc_row
JOIN pg_namespace AS namespace ON namespace.oid = proc_row.pronamespace
JOIN pg_roles AS owner_role ON owner_role.oid = proc_row.proowner
WHERE namespace.nspname <> 'information_schema'
  AND namespace.nspname !~ '^pg_'
  AND owner_role.rolname = 'radar_discovery_collector';

-- Review custom default ACLs that could grant the collector or PUBLIC access
-- to future application tables, sequences, or functions. This must return zero
-- rows unless each result has been explicitly reviewed and neutralized.
SELECT owner_role.rolname AS object_owner,
       COALESCE(namespace.nspname, '<all schemas>') AS schema_name,
       default_acl.defaclobjtype AS object_type,
       CASE
           WHEN acl.grantee = 0 THEN 'PUBLIC'
           ELSE grantee_role.rolname
       END AS granted_to,
       acl.privilege_type
FROM pg_default_acl AS default_acl
JOIN pg_roles AS owner_role ON owner_role.oid = default_acl.defaclrole
LEFT JOIN pg_namespace AS namespace ON namespace.oid = default_acl.defaclnamespace
CROSS JOIN LATERAL aclexplode(default_acl.defaclacl) AS acl
LEFT JOIN pg_roles AS grantee_role ON grantee_role.oid = acl.grantee
WHERE default_acl.defaclobjtype IN ('r', 'S', 'f')
  AND (acl.grantee = 0 OR acl.grantee = (
      SELECT oid FROM pg_roles WHERE rolname = 'radar_discovery_collector'
  ))
  AND (
      namespace.oid IS NULL
      OR (
          namespace.nspname <> 'information_schema'
          AND namespace.nspname !~ '^pg_'
      )
  )
ORDER BY owner_role.rolname, schema_name, object_type, granted_to,
         acl.privilege_type;

-- Role attributes should show LOGIN=true and SUPERUSER/CREATEDB/CREATEROLE/
-- REPLICATION/BYPASSRLS/INHERIT=false. Check the row manually.
SELECT rolname, rolcanlogin, rolsuper, rolcreatedb, rolcreaterole,
       rolreplication, rolbypassrls, rolinherit
FROM pg_roles
WHERE rolname = 'radar_discovery_collector';

-- `GRANT CONNECT` is the only database-level access needed. Confirm the role
-- cannot create objects in the shared public schema.
SELECT has_database_privilege(
           'radar_discovery_collector', current_database(), 'CONNECT'
       ) AS can_connect,
       has_schema_privilege(
           'radar_discovery_collector', 'public', 'USAGE'
       ) AS can_use_schema,
       has_schema_privilege(
           'radar_discovery_collector', 'public', 'CREATE'
       ) AS can_create_in_schema;
