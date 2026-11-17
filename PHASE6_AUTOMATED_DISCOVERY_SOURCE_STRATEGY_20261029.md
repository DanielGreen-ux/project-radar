# Phase 6 — Automated Discovery Source Strategy

**Status:** Local planning artifact; no source is enabled and no automated fetch has run.  
**Owner intent:** Automate opportunity and online-update discovery to reduce admins' manual search burden, with a Nigeria-first focus on youth, teens, and the internet ecosystem—especially Web3/crypto, online updates, jobs, and related opportunities. Admin review is a publication-eligibility decision, not proof of truth, legitimacy, or guaranteed outcomes.

## 1. Product flow

```text
Select an eligible source and permitted access method
    → bounded source-specific fetch
    → normalize, categorize conservatively, and deduplicate
    → create private candidate + linked unlisted Opportunity draft
    → admin reviews source, content, currency, category, and draft
    → explicit approve/list OR reject/duplicate/mark stale/expired
```

A fetched record must never publish by itself or by elapsed time. Approval means Radar is willing to publish the item as an opportunity; it does not mean Radar has independently proved that the offer, publisher, or claims are valid. Keep the existing `Unverified` status and no-guarantee wording unless a separate verification process establishes more.

## 2. Source families and provisional priority

These are discovery lanes to evaluate, not approved scanners or permission grants.

| Priority | Source family | Why it matters to Radar | Preferred access path | Initial gate |
|---|---|---|---|---|
| 1 | Web3/crypto ecosystems: grants, hackathons, bounties, accelerators, testnets, developer programs, and official project updates | Closest to Radar's original internet/Web3 focus; opportunities can be time-sensitive and geographically nuanced | Official API, RSS/feed, or a documented publisher-approved endpoint | Identify the publisher and exact endpoint; record written permission/terms, allowed fields, and any Nigeria eligibility rules before adapter work or retrieval |
| 2 | Nigerian youth and startup programs: public agencies, state programs, development partners, incubators, and accelerators | High local relevance across youth, teens, founders, and job seekers | Official program feed/API or publisher-approved public-page method | Confirm the current call and eligibility; do not infer national eligibility from a Nigeria-based publisher |
| 3 | Online and technology jobs: employer career pages, internships, remote roles, and apprenticeships | Directly relevant to youth and people entering the internet economy | Employer/board API or feed with an allowed access method | Preserve employer/source identity, location, role, deadline, and application destination; exclude stale or suspicious third-party reposts unless specifically approved |
| 4 | Youth learning and career development: courses, bootcamps, scholarships, and training | Provides non-cash opportunities alongside jobs and funding | Official learning/program feed or permitted publisher endpoint | Capture cost, audience, duration, credential, enrollment status, and geographic restrictions without promising outcomes |
| 5 | Official online updates and announcements | Helps surface material changes to programs already tracked | Publisher RSS/API, email feed supplied with permission, or a specific approved endpoint | Scope each source narrowly; avoid scraping social networks, closed communities, or user accounts without specific authorization |

### Provisional examples already encountered

| Example | Fit | Current evidence | Automation status / next check |
|---|---|---|---|
| [Solana Foundation grants/funding page](https://solana.org/grants-funding) | Web3/public-goods funding | Official page describes milestone-based grants, convertible grants, RFPs, and rolling review | Strong candidate for source evaluation; no permission/access-method review recorded; not enabled. [1](https://solana.org/grants-funding) |
| [Ethereum Foundation Ecosystem Support Program](https://esp.ethereum.foundation/applicants) | Web3 open-source infrastructure, research, and builder support | Official applicant page describes its mission and process; its Open Rounds page currently says there are no active rounds, while Wishlist/RFP opportunities are separate | Candidate for update monitoring, not a currently open general round; no permission/access-method review recorded; not enabled. [1](https://esp.ethereum.foundation/applicants) [2](https://esp.ethereum.foundation/applicants/open-rounds) |
| [Base funding information](https://docs.base.org/get-started/get-funded) | Web3 startup investment and accelerator opportunities | Official docs describe the Base Ecosystem Fund as pre-seed/seed investment and Base Batches as an accelerator with investment; do not label these as grants | Candidate only if Radar includes investment/accelerators; country/terms/access review still required; not enabled. [1](https://docs.base.org/get-started/get-funded) |
| [Web3.Career Jobs API](https://web3.career/web3-jobs-api) | Web3/crypto jobs | API landing page advertises free API access; docs specify a token, JSON/RSS endpoints, tag/country/remote filters, up to 100 results per request, and rate limiting. Docs require the exact `apply_url` with follow attribution and no URL modification. It is a third-party aggregator, not the employer/publisher. [1](https://web3.career/web3-jobs-api) | Owner selected this as the first Web3 source candidate. No API account/token or live request was made. Integration is blocked until the follow-link requirement is supported in Radar's detail template (`rel="nofollow"` is currently present) and the source-specific live-fetch authorization is separately given. [API docs](https://docs.bondex.app/api-reference) |
| NIMASA-BEAP | Nigerian youth maritime/innovation program | Official announcement and user-supplied screenshot; published age range and dates are recorded in `PHASE6_SOURCE_RECHECK_BATCH_20261029.md` | Eligibility discrepancy remains; no source-specific permission or adapter; not enabled |
| NiYA “What comes next” | Nigerian youth learning/career-development course | User-supplied screenshot shows free enrollment and course details | Useful manual reference; no automated-access permission or adapter; not enabled |
| EFCC recruitment portal | Nigerian jobs/recruitment | Portal currently displays four cadres; exact closing date still needs confirmation | Time-sensitive manual hold; no automated-access permission or adapter; not enabled |
| Anzisha / Young Africa Innovates | Youth entrepreneurship programs with age, venture-stage, and geographic limits | Previously researched; eligibility varies by program/cohort | Recheck each cohort; no permission or adapter; not enabled |

Examples above are not an exhaustive source list, endorsements, or permission records. A public page or user-provided screenshot does not by itself authorize automated collection.

## 3. First-connector decision and Web3.Career review

A source should not win merely because it is relevant. Rank candidates by (1) explicit permission/acceptable terms for the exact access method, (2) fit for Nigerian users and source-stated eligibility, (3) machine-readable structure and change detection, (4) freshness and stable identifiers, and (5) cost and operational limits. The owner selected Web3.Career as the first Web3 source candidate for local review and synthetic adapter design.

### API facts reviewed

- The provider's landing page advertises free API access and directs applicants to API documentation. [1](https://web3.career/web3-jobs-api)
- The API uses `GET https://web3.career/api/v1` for JSON and `/api/v1.xml` for RSS; an API token is required as a query parameter. The docs describe tag, country, and remote-status filters, a 1–100 result limit, and HTTP 429 rate-limit responses. Pagination/cursor behavior was not established in the docs reviewed. Because the token is in the query string, a future client must redact it from logs. [API overview and reference](https://docs.bondex.app/api-reference) · [filtering guide](https://docs.bondex.app/api-reference/web3-career-jobs-api/api-filtering-guide)
- The documented response may be a mixed-type root array containing a nested jobs array; job descriptions can contain HTML and fields may be absent. The exact job-object field schema was not verifiable in the docs fetched. The synthetic normalizer therefore uses provisional candidate field names, rejects ambiguous/missing canonical source and application links, and strips markup; those mappings must be confirmed from provider documentation or a separately authorized sample before live use. [API best practices](https://docs.bondex.app/api-reference/web3-career-jobs-api/api-best-practices)
- The API documentation's mandatory attribution requires linking with the exact `apply_url`, preserving it unchanged, and using a followed link (`rel="follow"` or no `rel`); `nofollow`, `ugc`, and `sponsored` are prohibited. The current Radar detail template adds `rel="nofollow"` to the generic apply link, so a live Web3.Career source cannot be enabled until a source-specific follow-link presentation is implemented and tested. [API overview and attribution rules](https://docs.bondex.app/api-reference)
- Since the token is carried in the query string, a future client must keep it secret and redact token-bearing URLs from logs. No API account or token has been created or supplied. The API landing form requests a website for use; no production domain is selected, so the registration/use-case path needs confirmation before live integration.

### Local synthetic adapter and queue test

- Added `app/services/discovery/web3career_adapter.py`, a pure normalizer for synthetic API-shaped JSON. It has no HTTP client/token, fails closed on malformed/ambiguous JSON, caps a batch at 20 records, redacts email/phone from text, strips executable script/style content, and visibly marks descriptions truncated at the staging limit. Exact API job fields remain provisional.
- Added `app/services/discovery/web3career_fixture.py` with five invented records (four distinct IDs), reserved example-domain URLs, and no real listings or provider data. The fixtures cover unknown/missing fields, remote/global and country-restricted locations, explicit Nigeria, age 18+, USD/NGN/ETH/USDC pay, varied dates/timezones, contact-data redaction, HTML/entities, Unicode, duplicate identity, wallet/signing language, employer/apply-host mismatch, and a punycode host.
- The real admin Fetch Review queue computes transient human-review cues for wallet/signing language, punycode, and employer/apply-host mismatch. Cues are not fraud findings, are not persisted or copied into public descriptions, and do not change verification state. Synthetic records have no clickable links and no approve/reject/publish controls.
- `app/routes/dev_fixtures.py` stages the fixture through `normalize_payload` and the existing `stage_fetched_candidate` service, returning to the real admin queue. The route is registered only when `APP_ENV=development` and `WEB3CAREER_SYNTHETIC_DEMO_ENABLED=true`; it also requires the queue flag, authenticated admin, and CSRF. Both flags default off. A production-registration test asserts the route is absent even if the demo flag is set.
- **18 adapter contract tests and 2 in-memory ASGI/local-flow tests pass.** The latter verify five fake input records collapse to four private candidates/drafts, output escaping/redaction and review cues, zero publicly visible opportunities, and a server-side block on publishing a synthetic candidate. Unit tests cover over-cap input, empty/malformed feeds, hostile URL schemes/credentials, explicit truncation, and unknown eligibility.
- The adapter does not infer Nigeria eligibility from `remote=true`, location labels, or a Nigeria mention; it records source-stated text and leaves the scope `unknown` unless a separate policy is later verified. A human must recheck application availability before any public listing.

### Decision

Web3.Career remains a promising structured jobs source, subject to the API documentation's attribution requirement and a follow-link template change. The local synthetic route does not authorize or perform an API call; no token has been requested. Live retrieval, source activation outside a disposable test database, project-database writes, publication, push, and deployment remain out of scope.

## 4. Source register required before a connector can run

For each source, record and review:

- Stable source key, publisher name, official homepage, and exact permitted endpoint(s).
- Opportunity/update categories and a clear Nigeria/youth relevance rationale.
- Written permission reference or documented terms that explicitly permit the chosen automated method; reviewer and review date; any expiration or renewal condition.
- Allowed access method (API, RSS, approved feed, or explicitly permitted page retrieval), authentication scope if any, request limits, and allowed domains.
- Allowed normalized fields and prohibited fields; no raw response bodies, attachments, contact details, or credentials in candidate records.
- Expected refresh cadence, maximum runs/items, source-specific stop conditions, and a human owner for re-review.
- Source reliability and known limitations; do not treat source presence as proof of legitimacy.

Every source starts disabled. Global kill switch and per-source authorization are both required. A terms/permission review is source- and method-specific; approval to use one feed does not authorize a different endpoint, page crawl, or social platform.

## 5. Scanner implementation sequence

1. **Source review:** Web3.Career is selected as the first source candidate. Confirm account/API terms, source attribution, a suitable registered website/use case, and a separate live-fetch decision before making any API request.
2. **Runner and run ledger:** add a bounded, auditable one-run execution path that validates the source permission *before* invoking an adapter; records run outcome and limits; and has no scheduler or auto-publication.
3. **First adapter:** the pure Web3.Career normalizer and synthetic tests are implemented. A live HTTP client remains pending; it must protect the API token, avoid logging token-bearing URLs, validate filters, respect rate limits, cap calls/results, and never modify `apply_url`. Do not build a generic arbitrary-URL crawler.
4. **Attribution compliance:** change and test the Web3.Career job-detail apply link so it is a `follow` link with the exact unmodified `apply_url`. This is a blocker before enabling the source.
5. **Live staging integration:** after separate authorization and the link/schema gates, a future live runner may pass only normalized `FetchedOpportunityInput` fields to the existing intake policy. The local synthetic harness already exercises that service with fake data only; real source changes still return to private review and never silently overwrite a public listing.
6. **Operator review:** verify candidates in the existing admin Fetch Review queue. Explicit admin approval controls public listing; it does not upgrade `verification_status`.
7. **Controlled expansion:** add sources one at a time after separate terms/permission and connector reviews. Only consider scheduling after run limits, monitoring, failure handling, and a kill switch are validated.

## 6. Safety and operating boundaries

- No live scan or HTTP connector is running; there is no runner, worker, scheduler, or enabled real source. The only route that stages records is a synthetic fixture endpoint, conditionally registered in development and disabled by default.
- The generic candidate/review migration passed disposable PostgreSQL QA but remains unapplied to the project's configured database. Local ASGI tests use in-memory SQLite; the interactive preview is running against a separate disposable PostgreSQL 17 database under `/tmp`, not a historical QA artifact or the configured project DB. See `PHASE6_WEB3CAREER_SYNTHETIC_LOCAL_PREVIEW_QA_20261029.md`.
- Both `GENERIC_INTAKE_QUEUE_ENABLED` and `WEB3CAREER_SYNTHETIC_DEMO_ENABLED` default false. The user authorized synthetic local testing in a disposable database—not Web3.Career API retrieval, project-DB writes, source activation for real listings, public approval, push, or deployment.
- Before a real Web3.Career integration, verify the exact job schema, confirm API account/token and permitted website use with the provider, obtain a fresh source-specific live-fetch go-ahead, implement the required followed `apply_url` link behavior, and complete the run ledger/limits. Until then, use synthetic fixtures and offline tests only.
