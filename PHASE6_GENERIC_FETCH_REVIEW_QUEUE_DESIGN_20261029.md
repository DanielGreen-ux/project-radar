# Phase 6 — Generic Fetch-to-Review Queue

**Date:** 29 October 2026  
**Decision:** Fetched candidates must remain private until an administrator explicitly approves them for public listing. If no administrator is available, they wait. No time-based auto-publication.  
**Status:** Local-only implementation prepared under the 29 October follow-up authorization: source-permission and candidate models, a default-off staging service, authenticated admin review flow, shared public visibility gates, offline integration tests, and a migration file. The full Alembic chain and a synthetic route-level queue test passed on disposable local PostgreSQL 17 QA clusters; both temporary databases and clusters were removed. The generic revision also passed an isolated SQLite smoke test. None touched the project's configured or any persistent database. No real generic intake source is configured in the project; one synthetic permission row was enabled only in the route-level QA database and deleted with it. The existing Grants.gov discovery source remained disabled. There is no source adapter, fetcher, scanner, scheduler, live-source access, push, merge, or deployment.

## Product intent (owner clarification, 29 October 2026)

Phase 6's primary objective is an automated, source-aware discovery tool that reduces admin burden by finding Nigeria-relevant opportunities and online updates, especially for youth, teens, and the internet ecosystem (including Web3/crypto, jobs, and related categories). For selected permitted sources, the intended flow is fetch/normalize/deduplicate → create a private candidate and linked unlisted draft → admin review/edit → explicit publication approval. Admin approval means eligible to publish; it does not certify that an opportunity is real, valid, or guaranteed. Keep verification status separate and retain `Unverified` unless independently verified. This document covers only the private intake/review foundation: it does not include a live scanner, source adapter, or scheduler, and live-source access remains separately gated.

## 1. Intended flow

```text
Written-permission source + separately authorized source adapter
    → fetch and normalize
    → create a private candidate AND a prefilled, linked, unlisted Opportunity draft
    → administrator reviews/edits the draft against the current official source
    → explicit approve/list OR reject/duplicate/mark stale/expired
    → only an approved item becomes visible as a Radar Opportunity
```

This meets the owner's goal of automatic record creation without automatic publication: a future authorized adapter can populate the candidate and a linked private Opportunity draft so the admin does not retype the fetched data. If essential fields fail validation, the candidate remains queued without a linked draft until an admin supplies the minimum draft fields. It must not make either item public automatically. Review approval is a publication decision, not a claim that Radar guarantees legitimacy. Keep `Opportunity.status` (open/closed/workflow state) separate from `verification_status`; approval leaves the opportunity `Unverified`.

The implemented staging service is not a fetcher. It accepts only normalized fields, stores no raw response body, has no HTTP client, and refuses work unless both the global flag and the matching enabled source-permission record allow it.

## 2. No one-hour auto-publish

- An unattended queue item stays private and pending, regardless of how long it has waited.
- No scheduler, reminder, or time-based publication transition is implemented.
- If the source closes or a candidate is marked stale/expired, it stays or becomes hidden. Never publish it to compensate for an admin being offline.
- Before approval, the admin must freshly check the permitted official source. A stored fetch result is not proof that the offer remains open.

## 3. Public-visibility boundary

- The existing discovery implementation is a **Grants.gov-specific** pilot. Its `OpportunityDiscoveryCandidate` fields and source checks remain tailored to Grants.gov. It is parked and must stay off unless separately reactivated.
- A normal `Opportunity` with `status=needs_verification` is **not private** by itself. Generic candidates therefore have a separate linked candidate row and a shared SQL visibility predicate.
- The shared predicate is used by public opportunity listing, counts/search/category filtering, detail and report pages, homepage counts/featured records, community report/pulse pages, public feedback choices, report submission/flag/vote checks, duplicate-listing checks, and checker provenance matching. A hidden linked draft cannot be fetched by slug or selected by ID on these routes. No sitemap endpoint exists in the current app; when one is added, it must use the shared visibility gate. Detail/preview metadata is available only after the gated detail lookup succeeds.
- A changed source candidate never overwrites the linked Opportunity. A previously approved public listing may remain visible with its previously approved destination while ordinary content changes are under review. If the source is marked closed, a durable withdrawal hold hides it; a later fetch that says open does not restore visibility until an admin explicitly reapproves it.

## 4. Candidate and source-permission records

The local implementation has two records:

- **Source permission configuration:** stable source key/name, disabled-by-default per-source state, written-permission reference, terms-review date and reviewer, an explicit normalized-field allowlist, and bounded future run/item limits. No real source rows are seeded in the project, and no route or adapter enables one in this change. A single synthetic enabled row was used only in the disposable PostgreSQL route-level QA database.
- **Candidate:** source identity and permission snapshot; official source and destination URLs; first-seen/last-checked timestamps; raw source-stated status plus normalized open/closed/unknown state; a durable source-closure withdrawal timestamp; normalized source text; eligibility text and conservative geography class; exact deadline text and timezone only if supplied; category proposal; stable source ID/fingerprint and content hash; review state and reason; and optional linked Opportunity ID.

Do not persist full raw API payloads, attachments, contact fields, or arbitrary HTML unless a separately approved source policy explicitly permits it. The staging service accepts only allowlisted fields. Source text is rendered through autoescaped templates; outbound candidate URLs must be public HTTPS links without credentials and cannot point to local/private IPs or common local hostnames. The service does no DNS or HTTP resolution and is not an SSRF-safe fetcher.

Candidate states are `queued`, `draft_created`, `draft_needs_review`, `needs_re_review`, `listed`, `rejected`, `duplicate`, `stale`, and `expired`. `needs_re_review` does not silently replace a public listing. Terminal admin decisions require a reason; duplicate decisions also identify a target candidate.

## 5. Source permission and operational gates

- Manual public-page checks remain governed by the existing Phase 6 scope; this code does not perform them.
- Any automated fetch, API/feed adapter, or reuse still requires written source permission and a fresh source-specific decision. Silence is not permission.
- The global `GENERIC_INTAKE_QUEUE_ENABLED` flag defaults to false. A matching per-source permission record must also be enabled, with a non-empty permission reference, terms-review date/actor, and an allowlist containing required normalized fields. No source configuration or adapter is shipped enabled.
- Per-source item/run limits are stored for future adapter enforcement; there is no worker in this change. Any adapter must enforce them before fetching and add its own network egress/DNS protections and operational audit.
- The follow-up authorization covers local code, offline tests, and disposable PostgreSQL QA migration/application checks. It does **not** authorize applying the migration or writing to the project's configured/production database, live fetches, scraping/API access, enabling a real source, activating the parked Grants.gov pilot, push/merge, or deployment.

## 6. Offline acceptance tests

Offline integration coverage uses synthetic values and a per-process in-memory SQLite database; the policy reference test uses only the Python standard library. A separate app-level smoke test used one disposable local PostgreSQL database and synthetic data, then deleted the database and cluster. No public source or configured/persistent project database was contacted.

1. A synthetic candidate and linked `needs_verification` draft are hidden from public list, search, category/count surfaces, detail, report subpages, homepage, community/report archive, feedback selection, and direct feedback IDs until approval.
2. A source must pass both global and per-source permission gates; the allowlist is enforced.
3. No passage of time—including one hour—changes an unapproved candidate to public.
4. The admin review route requires authentication, CSRF, an explicit current-source check, an explicit linked-draft confirmation, a check date, a category, and a current non-closed source state.
5. Explicit approval is audited and exposes the listing; it sets `Opportunity.status=active` but keeps `verification_status=unverified` and stamps official source provenance.
6. Legacy admin status/edit routes cannot activate an unapproved generic draft. Rejection, duplicate, stale, and expired decisions remain private and are audited with reasons.
7. Duplicate source IDs/fingerprints do not create repeated candidates. Changed content returns to review and does not overwrite the linked public Opportunity. Source permission changes refresh the candidate snapshot and require review; a source closed/reopened cycle remains withdrawn until explicit admin approval.
8. Hostile title/description/eligibility/source-name text is escaped. Malformed, credential-bearing, non-HTTPS, local/private-IP URLs are rejected.
9. Missing title/description remains queued without an Opportunity; an admin can create a private linked draft, which is still gated.
10. Admin-offline behavior is queue-and-wait; there is no timer, scheduler, or host/provider process that publishes a record.

## 7. Local checks run on 29 October 2026

- `scripts/test_generic_intake_review_queue.py` — **PASS**; in-memory app integration coverage for permission/allowlist gates and snapshot refresh, private public-route visibility, auth/CSRF, explicit approval/audit snapshots, no timed publishing, `Unverified` status, source-change and closed/reopened withdrawal handling, HTML escaping, URL validation, reasoned outcomes, and incomplete-draft creation.
- `scripts/test_generic_fetch_review_policy_fixture.py` — **PASS**; retained as a standard-library reference-model contract for private-by-default, no timed publication, admin/source/provenance gates, and `Unverified` after listing. It is not the app integration test.
- `scripts/test_discovery_visibility.py` — **PASS**, in-memory; validates the existing Grants.gov-specific queue and remains source-specific.
- `scripts/test_discovery_security_static.py` — **PASS**; static checks for the existing collector allowlist, queue-only admin boundary, atomic claim, audit trigger, network boundaries, and isolated CLI wiring. No database was contacted.
- `scripts/test_manual_curation_provenance.py` — **PASS**, using in-memory SQLite and a mocked favicon helper.
- `.venv/bin/alembic heads` — **PASS**; new local head is `b1c7a4e9d503`, with parent `f6a20261028`. This reads migration metadata only; it does **not** apply the migration.
- Isolated generic-revision smoke test — **PASS**, SQLite. A temporary DB under `/tmp` was prepared with minimal `categories` and `opportunities` parent tables, stamped at `f6a20261028`, then only `b1c7a4e9d503` was applied. Table/column/FK metadata and the absence of generic intake-source rows were checked; the temporary DB was removed.
- Full Alembic-chain migration test — **PASS**, disposable local PostgreSQL 17. From an empty temporary cluster/database, `.venv/bin/alembic upgrade head` applied every revision through `b1c7a4e9d503`. Verified the current head, `source_closed_at` as `timestamp with time zone`, four candidate foreign keys, three candidate checks, zero generic intake-source rows at migration completion, the existing Grants.gov discovery source still disabled, and discovery control still false. The temporary server, cluster, and database were stopped and removed. No app/project/production database was used.
- Full-chain PostgreSQL synthetic app-level queue test — **PASS**, on a separate fresh temporary PostgreSQL 17 cluster/database. After applying the full Alembic chain, a synthetic candidate created a linked private draft; public detail returned 404 and the public listing excluded it; the admin review page redirected without authentication and rendered with the synthetic admin override; the legacy status route could not bypass review (409); explicit approval made the listing public, kept `verification_status=unverified`, and wrote the expected audit actor. No live source was contacted. The synthetic source row, database, temporary server, cluster, and harness were removed.

The migration file is `alembic/versions/b1c7a4e9d503_add_generic_opportunity_intake_queue.py`. It has not been applied to the project's configured or any persistent database. The queue flag remains off by default; no real generic source is configured in the project. The only enabled source row existed in the deleted synthetic QA database. There is no live-source integration, scanner activation, project/production database write, push, merge, or deployment.
