# Phase 6 — Web3.Career-Shaped Synthetic Local Preview QA

**Date:** 29 October 2026 (user local date)  
**Status:** Passed; preview is running on port `8000` for interactive review.  
**Scope:** Exercise the Web3.Career-shaped normalizer through the existing private intake service and real admin Fetch Review queue, using invented fixture data only.

## Isolation and gates

- Process inspection found Uvicorn already listening on `0.0.0.0:8000` with `APP_ENV=development`, both synthetic queue flags enabled for that process, and `--lifespan off`. It was not duplicated or restarted.
- Its disposable SQLite file at `/tmp/radar_web3career_demo.sqlite3` was empty and had no schema, which explained why the login form could not authenticate. I repaired it in place by creating the current SQLModel schema and adding a fresh temporary admin. No Alembic migrations were run by this preview; PostgreSQL migration QA is separate.
- The preview database is not the configured project DB. The project directory has no `.env` or `project_radar.db`; historical QA files were not used or changed. The disposable DB now contains one temporary admin, one synthetic-only source marker, four fake candidates, four linked private drafts, and their intake audit events.
- The current login was verified over the local app: login returned the expected redirect, the authenticated review queue loaded, and the fixture route staged successfully. The queue shows **5 fixture records → 4 distinct candidates**.
- No Web3.Career API token was requested or used; no Web3.Career endpoint, job page, or application URL was fetched. Fixture URLs use reserved `example.com`, `example.net`, and `.example` hosts and appear as plain text, not clickable links.

## Test flow and results

1. Open `/radar-console/login` and sign in with the latest temporary `local-fixture-admin` credentials provided in the chat.
2. Open `/radar-console/fetch-review`; the queue is already populated through the CSRF-protected synthetic fixture route.
3. The route passed five invented API-shaped records through `normalize_payload` and `stage_fetched_candidate`, then returned to the real review queue.
4. The duplicate record collapsed through the normal source-record identity policy: **5 fixture records → 4 distinct private candidates and 4 linked Opportunity drafts**.
5. Database check: `0` Active opportunities, `4` `NEEDS_VERIFICATION`, and all four remain `UNVERIFIED`. Synthetic records have no approve/reject/publish controls; direct approval is blocked with HTTP 403.

The preview displays source-stated and missing fields, remote/global and restricted locations, Nigeria mentions, `18+`, USD/NGN/ETH/USDC examples, differing date/timezone formats, and the reserved source/application URLs. It also confirms email/phone redaction, script-content removal and escaped entity text, Unicode, explicit truncation markers, deduplication, and transient preliminary cues for wallet/signing language, punycode, and employer/application-host mismatch. Those cues are private review hints—not fraud findings—and are not stored in or copied to public listing text.

## Automated checks

- `scripts/test_web3career_adapter.py`: **18 passing** synthetic contract tests, including empty/malformed JSON, the 20-record cap, hostile URL schemes/credentials, exact apply-link preservation, privacy cleanup, truncation, location conservatism, and preliminary review cues.
- `scripts/test_web3career_local_demo.py`: **2 passing** in-memory ASGI flow and route-registration tests. The route is absent when the explicit development flag is off and in `APP_ENV=production`, even if the flag is set.
- Five existing offline suites passed: generic intake integration, manual-curation provenance, mocked Grants.gov discovery, discovery visibility, and discovery security static checks. Compilation and CRLF-aware `git diff --check` passed.

## Interactive preview

Open the **Radar synthetic review preview** and visit `/radar-console/login`, then sign in with the latest temporary credentials in the chat. The app and disposable SQLite DB remain running for inspection. The project database is not connected; stop the preview after review to discard the test database.

## SQLite migration follow-up

A local Windows run later exposed a portability issue when startup attempted the existing migration `f6a20261028`: SQLite rejected its PostgreSQL-only `CREATE OR REPLACE FUNCTION` audit trigger DDL (`near "OR": syntax error`). SQLite/Alembic reported non-transactional DDL. A disposable reproduction confirmed that the migration can leave six empty `opportunity_discovery_*` tables and indexes in place while `alembic_version` remains `c3e4a91f7b62`; therefore, simply fixing the migration and retrying against that same DB can fail with "table already exists." No fixture staging occurred in that failed startup.

The migration now installs the SECURITY DEFINER worker audit function/trigger only on PostgreSQL. On local SQLite, admin-side audit remains in the web app; the discovery worker is not used. Verified in a fresh disposable SQLite database that the full Alembic chain completes through `b1c7a4e9d503`, including default-off discovery controls/source and the generic intake tables. Also verified a safe clone-and-clean helper that leaves its source DB untouched and only removes those six empty partial tables from a copy after strict revision/table/emptiness checks. The downloadable hotfix and helper should be used on a local **preview copy**, not against production; never retry the failed startup against the original SQLite file until the partial state is handled.
