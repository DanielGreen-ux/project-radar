# Phase 6 Grants.gov Pilot — Operator Runbook

**Last reviewed:** 29 October 2026
**Status:** **PARKED** by the project owner's Nigeria-first scope decision on 29 October 2026. The Grants.gov queue-only implementation and offline/mock tests remain local and are retained as a reference; no live Grants.gov request, database migration, PostgreSQL grant, retention cleanup, push, merge, or deployment has occurred. This runbook is not the active Phase 6 procedure. Do not enable the source, run the worker, or apply retention unless a later dated decision reopens this pilot and every gate below is cleared.

> **Current Phase 6 path:** Nigeria-first manual curation of official public announcements, plus permission-first outreach for feeds/APIs. Do not scrape. See `Roadmap.md`. The FME permission request was sent on 28 October; no response is known. Do not resend unless asked. No other target body or request has been selected or sent.

## 1. Scope, decisions, and invariants

- **One adapter only if reactivated:** Grants.gov. Do not add an EU or USAJOBS adapter without a fresh dated decision. Nigerian permission/feed outreach is now a separate active workstream; no feed/API fetch or automated collection is authorized while permission is pending.
- **Queue-only admin flow:** an authenticated admin request only persists a queued request. It does not start a process, call a provider/host API, dispatch a job, or collect. The UI must state: **“Queued. Worker not connected. An operator must run it.”**
- **Manual isolated operator flow:** an operator runs the one-shot CLI for an approved, queued, unexpired request in an isolated environment. No scheduler, automatic retry of whole runs, host/provider dispatch, or job-host credentials in the web app.
- A request records requester, request time, state, server-set cap, and expiry. States are `queued`, `running`, `completed`, `failed`, `cancelled`, and `expired`. Only one queued/running request is allowed globally. Queued requests expire after about 24 hours. The worker atomically claims only a queued, unexpired request and exits without an API call if none is claimable. An admin may cancel a queued request. Queue, claim, finish, cancellation, and expiry are audited.
- **Hard limits:** at most **20 search rows per run** and **20 active review candidates**. The worker clamps the request to remaining review capacity; a full queue prevents a source call.
- Candidates remain private until a human approves publication. The collector never publishes a listing. A run is a signal, not proof of legitimacy or source quality.
- Preserve source eligibility wording. Pre-filter only explicit source eligibility for foreign/international applicants or individuals. Do not infer Nigerian eligibility. Applicant type `21` can indicate individuals; `25` and `99` alone do not establish international eligibility.
- Contact details, attachments, raw response bodies, and raw descriptions must not be persisted. No automatic evidence/snapshot storage is enabled.
- Keep this exact Grants.gov notice visible wherever the API data is presented: **“This product uses the Grants.gov API but is not endorsed or certified by the U.S. Department of Health and Human Services.”** Do not alter or falsely represent source content while attributing it to Grants.gov.

### Dated pilot policy decision — 28 October 2026

The project owner approved the following policy on **2026-10-28**. The approver's account/name is not stored in this repository; the authenticated admin identity must be recorded in the application when the terms and policy gates are operational.

1. **Explicit non-U.S. threshold:** calculate over **20 unique, parseable fetched records before eligibility filtering**. Show raw numerator, denominator, and percentage. Do not count individual-only eligibility as explicit non-U.S. eligibility.
2. **Below threshold:** pause for human review. Permit **one** additional capped run, only after a recorded review and on a different calendar day. If the rate remains below threshold after that additional run, record a final no-go. A threshold change requires a new dated decision and audit record.
3. **Worthwhile-to-list target:** the **50%** target is over human-reviewed candidates and permits discussion of expansion only; it never automatically enables collection or another adapter. Define a candidate as worthwhile before seeing results only when all apply: source-stated eligibility includes applicants outside the U.S.; the official Grants.gov destination URL is unchanged; the deadline is future or unknown; and the category fits Radar. Record reviewer and minutes.
4. **Stop immediately** for contact leakage, hostile/malformed content passing through the parser, kill-switch failure, or a terms problem. Do not relax the parser to force admission.
5. One batch is a signal, not proof. Any second adapter requires a fresh dated decision.

### Terms-review status and approver

- The official Grants.gov API terms and guide were re-opened and reviewed on **2026-10-29**. The terms allow searching, displaying, analyzing, retrieving, and viewing grant data; require the exact attribution above; prohibit modifying or falsely representing content while attributing it to Grants.gov; allow HHS to limit/monitor access and change terms; disclaim warranties; and include compliance, indemnification, and federal-law dispute provisions. The terms also refer to HHS privacy, FOIA, and vulnerability-disclosure policies. The API guide currently documents `search2` and `fetchOpportunity` as unauthenticated endpoints; no API endpoint was called as part of this review.
- The linked Grants.gov privacy page points to the HHS privacy policy. The HHS vulnerability disclosure policy concerns security research, not ordinary API calls; no testing of Grants.gov systems was performed. This is a project-level terms review, not legal advice or acceptance on behalf of the project owner.
- **Operational terms confirmation is still pending:** no authenticated admin has recorded a current terms-review confirmation/username/date in the discovery control database. On **2026-10-29**, the project owner chose to keep acceptance pending legal review, especially for indemnification. The earlier review note that the planned use appears compatible is not formal acceptance. The project owner/admin must decide whether to accept the compliance/indemnity provisions and the pipeline’s transparent formatting/sanitization of source fields, then record the human admin username and timestamp in the admin UI. Re-open the official terms immediately before the first live run; do not treat research as operational approval.
- **Retention policy decision:** the project owner approved the proposed schedule in conversation on **2026-10-29**: pending candidates archived/scrubbed after 30 days; rejected/archived keyed markers and machine audit retained up to 12 months; terminal run logs retained 60 days; no raw payloads or reviewer snapshots. This is a policy approval only; no retention action or database write occurred. The authenticated application confirmation remains pending.
- **Privacy-page verification found a gap:** Radar’s existing Privacy page does not yet describe public-source opportunity discovery, the pilot’s human review, source attribution/contact-field minimization, or the approved discovery retention schedule. The project owner selected a draft-only response. Proposed copy is in `PHASE6_PRIVACY_DISCLOSURE_DRAFT.md` and has not been applied to the existing page. Do not check the privacy/retention confirmations until the copy is reviewed, applied, rendered, and the operational confirmation is recorded. This is a focused addition, not a request to rebuild the Trust pages.
- The exact notice is present on the public Grants.gov opportunity detail page and on Grants.gov opportunity cards in the public list. The current terms URL is `https://grants.gov/api/terms-conditions`; API guide: `https://grants.gov/api/api-guide`; Grants.gov privacy page: `https://www.grants.gov/privacy-policy`; HHS privacy notice: `https://www.hhs.gov/privacy/privacy-policy/index.html`.

## 2. Architecture and one-shot worker

- The web app provides a CSRF-protected, queue-only admin action. It performs no background dispatch and contains no provider/job-host credential. The visible message must remain clear that an operator must run the worker.
- `app/services/discovery/worker_cli.py` is the one-shot entry point. It reads only `OPPORTUNITY_DISCOVERY_ENABLED`, `DISCOVERY_DATABASE_URL`, `DISCOVERY_FINGERPRINT_KEY`, and `DISCOVERY_CONTACT_URL`; it rejects known web-app secrets and does not load the web app `.env` or main `DATABASE_URL`.
- The CLI accepts one run ID. The worker atomically claims only that run if it is queued and unexpired, rechecks all gates, performs one capped run, records status/audit information, and exits. It does not poll or schedule work.
- Run the CLI only from an isolated operator-controlled environment with the collector credential and minimum required configuration. Do not execute it from the web process or a general application environment. Never put credentials in this runbook, Git, logs, or chat.
- A below-threshold extra run requires a human admin to authorize the one-time override in the queue form and provide a review note. The admin audit trail records the actor, timestamp, reason, and note. The override is available only on a different UTC calendar day after the low sample; the worker can read the flag but cannot create or change requests. Once the override has started, another override is blocked.

## 3. Pre-live gates — all must pass

Do not perform live collection until each item is reviewed and deliberately approved:

1. **Terms and attribution:** keep the terms gate off while legal review is pending. If the project owner later accepts, re-open current official terms/docs, confirm permitted retrieval/display/retention, verify the attribution notice, and record the authenticated reviewer and date in the admin control. No operational record or acceptance is present.
2. **Privacy and retention:** the project owner approved the 30/12/60-day proposal on 2026-10-29; no cleanup has run, and approval is not proof of enforcement. Review and apply the focused disclosure draft to the existing Privacy page, confirm the rendered copy and cutover/backup plan, then record the authenticated admin gate. A non-destructive, SELECT-only test now checks retention boundaries and preview eligibility on in-memory SQLite; it does not execute cleanup. The 30-day rule covers exact `status == "pending"` from `first_seen_at`; 12-month candidate/seen-key age uses `first_seen_at`; machine events use `created_at`; terminal runs use `finished_at` and rows missing it are reported but not purged. The preview now counts machine events and candidate rows that will be purged after the 30-day pending-scrub step. Shared `ModerationAuditEvent` rows are not purged by this action and remain under separate shared-audit retention. The test does not verify PostgreSQL execution or actual deletion. Retention execution remains off; never clean QA data/accounts before an authorized deployment cutover, backup, and validation.
3. **Threshold and audience review:** ensure the recorded threshold is 20%, sample size is 20 unique parseable fetched records before filtering, and the below-threshold review/one-extra-run rule above is implemented and understood. Any threshold change needs a fresh dated decision and audit.
4. **Worthwhile metric:** use the predeclared four-part criteria above; calculate the 50% share only over human-reviewed candidates and treat it as discussion-only. Record reviewer and review minutes.
5. **Hash-column review:** model and migration hash fields currently use `String(80)` to fit the versioned 77-character hash. Revisit `TEXT`/longer hashes before the non-production migration if the design changes.
6. **Non-production migration:** first confirm a local/non-production PostgreSQL database and backup/restore plan. Apply and validate the migration there only after explicit approval. No migration has been applied.
7. **Collector role and RLS:** after the non-production migration, a database security administrator may review and apply `scripts/grant_discovery_collector_role.sql` in that non-production database only after explicit confirmation. The SQL has not been executed. Intended privileges are:
   - Column-scoped `SELECT` on only kill-switch/policy fields of discovery control, enable/terms fields of the source row, and the minimum run columns including `audience_review_override`;
   - No read of requester/reviewer/admin usernames or request identity fields; no ability to insert requests or alter the requester, cap, expiry, source, or override;
   - RLS on runs limits the collector to its own active request; only run-state columns can be updated;
   - Required discovery-table writes are limited to run state, candidates, seen keys, and append-only machine events; sequences are limited to collector insert needs;
   - No collector access to users, admins, sessions, reports, submissions, public content, or unrelated schemas; no `DELETE`, `TRUNCATE`, or event read/update.
   Inspect every post-apply verification result. Unexpected inherited roles, ownership, table/column/sequence privileges, executable `SECURITY DEFINER` functions, default ACLs, or `CREATE` in `public` are stop conditions.
8. **Real privilege-negative tests:** `scripts/test_discovery_postgres_privileges.py` must be run only against a confirmed non-production PostgreSQL database and only after explicit confirmation. It must demonstrate that the collector cannot read user/session/admin data or write public content and can access only the approved discovery data. This script has **not** been run; no confirmed non-production PostgreSQL database is available in this workspace.
9. **Configuration:** keep all collection switches off until gates pass. Production must use a separate PostgreSQL collector login (not the main app login), persistent dedicated fingerprint key of at least 32 characters, and stable public HTTPS contact URL. Do not reuse `SECRET_KEY`.
10. **API handling:** before any first live request, confirm API status/rate behavior and run sequentially at low concurrency. Observe normal rate limiting; do not provoke it. Save a scrubbed fixture only if permitted by current terms. No live request is authorized by offline tests or this runbook.
11. **First live run authorization:** the project owner must explicitly authorize a real run after the above gates. That authorization has not been given.

## 4. Offline validation (PowerShell 5.1)

Run commands separately from the repository root. These checks are offline/mock-only; they do not contact Grants.gov or PostgreSQL.

```powershell
.\.venv\Scripts\python.exe -m compileall -q app alembic scripts
```

```powershell
.\.venv\Scripts\python.exe .\scripts\test_grants_gov_discovery.py
```

```powershell
.\.venv\Scripts\python.exe .\scripts\test_discovery_queue_claim.py
```

```powershell
.\.venv\Scripts\python.exe .\scripts\test_discovery_visibility.py
```

```powershell
.\.venv\Scripts\python.exe .\scripts\test_discovery_worker_process.py
```

```powershell
.\.venv\Scripts\python.exe .\scripts\test_discovery_security_static.py
```

```powershell
.\.venv\Scripts\python.exe .\scripts\test_discovery_retention_policy.py
```

```powershell
git -c core.whitespace=cr-at-eol diff --check
```

As of 29 October 2026, compileall and all six offline mock/static scripts pass, including the SELECT-only retention boundary/preview test. The retention test inserts fixtures into ephemeral in-memory SQLite, then uses SELECT-only checks; it performs no cleanup or DELETE and does not verify PostgreSQL behavior. The scripts also cover queue-only behavior, one-time below-threshold authorization, different-UTC-day restriction, audit note, one-use enforcement, and worker gate behavior. The `cr-at-eol` setting tells Git to treat the repository's CRLF line endings as line endings; the default `git diff --check` reports those CR characters as whitespace. Static SQL inspection is not a substitute for executing and inspecting the grants in confirmed non-production PostgreSQL.

## 5. Operator procedure (future, after every gate is cleared)

**Do not run this procedure now:** no live API/DB operation is authorized and the collector database/migration/grants are not operational.

1. Verify the admin dashboard shows the current terms reviewer/date, policy confirmations, both kill switches, isolated DB status, fingerprint key, and public contact URL. Verify there is no active run and review capacity is available.
2. An admin queues a request. Confirm the UI says “Queued. Worker not connected. An operator must run it.” The admin request must not start collection.
3. The operator verifies the request ID, `queued` state, requestor, cap, expiry, and current approval/audit event.
4. From the isolated operator environment, set only the four discovery environment variables from the approved secret/configuration store and execute `python -m app.services.discovery.worker_cli --run-id <queued-run-id>`. Do not pass web-app secrets or `DATABASE_URL`. The CLI makes a real API call only if every gate passes and the request is claimable.
5. Monitor the run state and minimized counters. Search/detail calls are sequential. Search and detail responses are bounded; redirects and non-allowlisted endpoints are rejected; TLS hostname verification and vetted-IP pinning are used.
6. Review candidates in the private admin queue: source listing, preserved eligibility wording, deadline/timezone, unchanged official destination, source status, duplicates, and attribution. Approve/reject each candidate with a human decision and reason. Never assume legitimacy because the listing appears on Grants.gov.
7. Verify any separately approved public listing shows source/found/last-checked information and the required notice. Do not publish through a direct database edit.

## 6. Stop / kill switch

- For an immediate operational stop, turn the database global collector switch off in the admin discovery controls. Disable the source if the source itself is the concern. The environment flag is a separate startup gate.
- The current HTTP request cannot be interrupted mid-response; the next switch check must prevent another detail request or persistence after the off state is observed. Connect/TLS and response-read timeouts are bounded separately (5 seconds and 12 seconds); OS DNS resolution may not be bounded by those socket timeouts.
- Confirm the active run reaches `cancelled`, no new candidate is committed, and no further API call is issued. If the process is terminated or a run remains `running`, do not manually reset it or start another run until the operator reconciles the state and checks logs.
- Stop immediately for contact leakage, hostile/malformed content passing through, kill-switch failure, or a terms problem. Preserve logs/audit data and QA records; do not use retention/deletion as a stop procedure.

## 7. Retry, circuit-breaker, queue, and threshold behavior

- HTTP `429` and `5xx` receive at most **one retry**: two total attempts with a one-second delay. Other HTTP statuses, API error codes, schema drift, unsafe responses, or parser failures are not retried as a live run.
- A repeated source/schema failure opens the circuit and requires human investigation/reset. Do not automatically reset or re-enable after a parser incident.
- A run requests no more than 20 rows and clamps to free review capacity. A full queue prevents another API call.
- `pending`, `needs_re_review`, and `draft_needs_review` consume active queue capacity. A full queue is a review-capacity signal—not a reason to increase caps.
- At fewer than 20 unique parseable records, the explicit non-U.S. percentage is not yet a policy sample. Once at least 20 exist, compute the share over all unique parseable fetched records before eligibility filtering. Below the confirmed threshold, pause. After recorded human review, the UI may allow one additional capped request on a different UTC calendar day, with an admin authorization note. If the rate remains below threshold after that run, record final no-go. A threshold change requires a new dated decision.

## 8. Privacy and incident handling

- Full API responses are held transiently in bounded memory for parsing. The parser returns only allowlisted facts and source-supported text; contact fields, synopsis/attachments, and raw payloads are excluded from persistence. Logs must not include response bodies or exception messages containing source data.
- If contact data, raw payload, unsafe destination, unexpected access to user/admin data, or an unapproved listing is found: turn off the database switch, preserve logs/audit data, do not delete QA data, record the run ID and observable facts, and escalate for security/privacy review. Do not restart until the cause and affected data are assessed.
- If the parser rejects a contact-bearing title/date/status/eligibility field, keep it rejected/unknown rather than relaxing the parser to force admission.
- Do not use retention or bulk deletion to remediate an incident before backup, validation, and explicit authorization.

## 9. Current implementation and validation status

- Queue-only admin requests, global one-active-request constraint, request expiry/cancellation, atomic worker claim, audit trail, explicit audience metric, worthwhile-to-list metric, worker isolation, and collector SQL/RLS design are implemented in the local branch.
- The below-threshold extra-run path now includes an explicit admin checkbox and review note, dated-sample check, one-use enforcement after worker claim, audit reason/snapshot, worker gate, and collector read-only access to the flag. Offline tests cover the admin route, day restriction, required review note, audit attribution, one-use enforcement, and worker bypass behavior when explicitly flagged.
- The retention schedule is approved as policy. A non-destructive SELECT-only SQLite test now verifies the preview/apply eligibility filters: exact pending status at 30 days, 12-month candidate/key/event anchors, terminal-run age from `finished_at`, missing-finish exclusion, and preview counts. It deliberately performs no cleanup or DELETE. Actual cleanup behavior remains unverified against PostgreSQL, the migration is unapplied, and shared human audit rows remain outside the discovery cleanup.
- The schema migration is unapplied. The SQL role/grant script is unexecuted. The PostgreSQL privilege-negative script is unrun. No real API or DB operation, retention, push, merge, or deployment has occurred. `.env` remains preserved and untracked; no remote is configured.
- Railway access/deployment and password recovery remain paused/deferred. This pilot does not change those decisions.
