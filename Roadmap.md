# Project Radar — Product Roadmap
**Discover. Check. Research. Decide.**

Last updated: **27 October 2026** · updated after isolated QA implementation of the Phase 5 tool-suggestion review queue

---

## Where we are right now

Phase 2 account implementation is complete, and local acceptance has confirmed the repaired
migration, Admin Submissions, verification and email-change flows, and an account-linked
contribution from an unverified user. There is still **no production deployment**. I have not
yet received confirmation of password recovery on the user's local installation; isolated QA
passed that flow.

The **minimum public contribution slice of Phase 3 is already implemented**: one form for
feedback, corrections/disputes and opportunity suggestions; an admin inbox; and a manual,
unpublished draft handoff. Phase 2 account integration is verified locally. Phase 3 extensions
are deliberately on hold until launch; the manual submission/review MVP is sufficient for
opportunity contributions, and real visitors should inform further work. Phase 4's operational
platform-correction request workflow is a separate pre-launch requirement. The first
post-launch addition is an admin-triggered URL Checker on a submission, with the safeguards and
acceptance criteria recorded in Phase 3 below.

Email deliverability is the outstanding launch decision. Local Gmail SMTP delivered messages,
but Gmail placed them in Spam. The preferred account-enabled launch needs an authenticated Radar
sender domain, a stable HTTPS `PUBLIC_BASE_URL`, and inbox-placement tests at Gmail and Outlook
(including spam folders). The Gmail app password and Dev Tunnel URL are temporary QA settings,
not production configuration. A reversible public-only fallback is now implemented as
`ACCOUNTS_ENABLED=false`: it blocks account routes and account-required contributions while
leaving public pages, the Checker and admin access available. It does not delete account or
submission data. Account-enabled production still requires authenticated SMTP and passing
inbox-placement tests.

### Shipped and verified

- PostgreSQL support and Alembic migrations, including production startup guards.
- `.env.example` is present again; production requires a real `SECRET_KEY` and PostgreSQL.
- Reversible public-only launch mode (`ACCOUNTS_ENABLED=false`): account routes and all
  account-required contribution writes are blocked; public pages, Checker and admin remain up.
  Existing user/account-token/submission records are not modified. Isolated QA confirms the
  prior account remains available after re-enabling the flag.
- Community-report moderation audit trail: initial submission and each status transition are
  appended atomically with actor, reason, UTC timestamp and text snapshot. Rejection/removal
  require reasons; `removed` is distinct from `rejected`. Old decisions are not backfilled.
  History is read-only in the admin queue and verified in isolated QA.
- Anonymous platform correction/dispute intake: requests attach to a listing and optionally a
  specific community report, work with `ACCOUNTS_ENABLED=false`, and enter the admin queue without
  production email. Receipt and reasoned status decisions use the shared audit stream. Requests
  are unverified and do not automatically edit listings or hide reports.
- Terms, Privacy and corrections/disputes pages, plus footer Trust navigation.
- Public submissions and the admin inbox. CSRF, honeypot, salted-IP rate limiting,
  duplicate checks, notes, manual status changes and an unread-count badge are in place.
- An opportunity suggestion can be turned into a linked `needs_verification` / `unverified`
  draft. It is not published automatically.
- Tailwind is compiled locally to `app/static/css/app.css`; there is no runtime Tailwind CDN.
- Desktop and mobile navigation agree on Checker → Tools; the admin console also has a mobile
  navigation row and an unread-submission badge.

### Interim work while Railway sign-ups are paused

As of 23 October 2026, Railway's status page says new sign-ups are temporarily paused
([status](https://status.railway.com/incident/QH8L8B3E)). This blocks account creation, not
Radar development. Do not keep retrying the signup flow; check the status page before trying
again.

While waiting:

- Run the remaining manual API and SSRF checks only against an isolated QA environment; retain
  all test databases and records.
- Review which curated opportunities, if any, should be copied to the production database.
  Keep the local SQLite file and all test/demo data unchanged until the go-live decision.
- Phase 2 local acceptance is largely complete; keep all test databases and records. Do not
  remove test data before the go-live decision. Keep Railway as the deployment target unless
  that decision is revisited.

When sign-ups reopen, use a fresh Railway PostgreSQL database and Railway-generated domain for
staging first. Validate the app, database, proxy IP header and performance before attaching a
custom domain or deciding what content to import.

### Remaining before/at deployment

1. **Target host: Railway.** Use an always-on service (Serverless/sleep off); choose a domain
   and configure HTTPS. The `/health` probe and Railway-specific `X-Real-IP` handling are
   prepared; verify the edge header on staging before relying on it for IP-based limits.
2. Provision production PostgreSQL and secrets, run `alembic upgrade head`, and set up backups,
   monitoring and a restore check. Confirm the deployed revision is at Alembic head.
3. **Settle the email launch path.** Preferred: select a transactional SMTP provider; authenticate
   Radar's sending domain with the required SPF/DKIM records and an appropriate DMARC policy;
   configure `SMTP_*`, `EMAIL_FROM`, and a stable HTTPS `PUBLIC_BASE_URL`; then test verification,
   recovery and email-change flows at Gmail and Outlook, checking inbox *and* spam placement and
   completing links on desktop and phone. Do not use the temporary Gmail app password or Dev
   Tunnel URL in production. If deliverability is not ready, set `ACCOUNTS_ENABLED=false` for
   public-only mode; this is implemented and isolated-QA tested. It disables account access and
   contribution writes without altering user/submission records, and still requires PostgreSQL,
   Alembic at head and a strong `SECRET_KEY`.
4. Verify hardened admin access and mobile admin navigation on staging; confirm the Terms,
   Privacy and corrections/disputes pages. The operational platform-correction request form and
   admin review flow are implemented as a pre-launch feature; verify anonymous submission and
   reasoned audit decisions on staging. Static correction information alone is not enough.
   Include the selected mail-provider disclosure if account email will be enabled.
5. Repeat the SSRF test against the deployed environment and verify Railway's trusted proxy
   header on staging.
6. **At deployment cutover only:** back up first, then remove agreed test/demo accounts and
   records from the production dataset. Do not delete local SQLite databases or QA/test records
   before deployment.

The per-process rate limiters are sufficient for a single worker. Add Redis before running
multiple workers or scaling horizontally. Phase 2 account work is locally accepted apart from
explicit confirmation of password recovery on the user's installation. Production email,
Railway setup and the launch-mode decision remain open.

---

# Phase 1 — Foundation Refinement
**Status: Core work substantially complete; remaining polish is defect-driven.**

Goal: Make the existing platform reliable before expanding it.

## Test all existing pages and navigation
**Status: ✅ Done.** Every page crawled at 390px and 1280px against seeded data.
Fixed across the cycle: a broken mobile opportunity list, a community layout that overflowed
181px past the viewport, a `404.html` that was never rendered, and — the biggest gap — **mobile
had no navigation at all**. A fixed bottom bar now carries Home, Opportunities, Checker, Tools
and Community on phones (`0902109`).

Latest sweep: public pages and admin screens at 390px and 1280px, with no horizontal overflow.
The 390px audit also found and fixed a malformed admin delete form, added mobile admin navigation,
and brought the admin inbox, opportunity list and create form controls to 44px touch targets.

## Refine mobile and tablet responsiveness, including the toolbox tool picker on phones
**Status: Homepage, list and toolbox done.** The tool picker is reachable from the bottom nav and
all seven tool screens were rebuilt at 44px tap targets. Remaining: nothing known on phones;
tablet widths have only been spot-checked at 768px.

## Improve loading, error, empty, and no-results states
**Status: Partly done.** The 404 page now renders for unknown routes and unknown records.
The opportunities list has a working no-results state and pagination.

**Correction to an earlier entry in this document:** the checker *does* have a loading state —
`#checker-loading` is toggled around the request in `static/js/checker.js:293` and hidden again
in a `finally` block, with `#checker-error` handling the failure path. That line was written from
a stale reading and is now retracted.

**Still open:** no error boundary. One malformed admin delete-confirmation form was fixed during the latest mobile pass; audit any other destructive confirmations before launch.

## Ensure opportunity links and community report links lead to the correct destinations
**Status: Verified correct.** Detail, report, and source links all resolve.

## Verify that Community Pulse uses real, eligible activity
**Status: ✅ Verified genuine.** `app/routes/community.py:100-112` builds the feed from real
ORM queries over approved reports and published opportunities, sorted by actual timestamp.
It only *looked* synthetic because the database held seed rows. No code change needed.

## Ensure demonstration or seed data is not mistaken for genuine community activity
**Status: Go-live checklist only.** Keep the seed listings during development and validation;
remove or clearly label them only during the deployment cutover, after the live system has
been checked. Do not delete test data ahead of deployment.

## Clearly distinguish automated technical checks, community claims, and administrative review
**Status: ✅ Done.** The detail page separates "Automated" from "Official" sources, labels
community reports "Unverified", and the checker carries three explicit disclaimers.

## Continue publishing product updates through the official Radar X account
**Status: Ongoing.** The Community page embeds the X card.

## Finish the URL Checker decisions already made

- **Weighted signals; informational rows excluded from the tier** — ✅ implemented
  (`Signal.weight`, severity tiers, `build_assessment`).
- **No "minor signal" / "nothing alarming" wording; top tier avoids "commonly associated with fraud"** — ✅ implemented.
- **HTTP fallback on TLS/connect failure inside one overall time limit; missing HTTPS as its own indicator** — ✅ implemented.
- **"Could not complete all checks" vs "Site could not be reached"** — ✅ implemented.
- **Generic message for blocked addresses; rule kept in server logs only** — ✅ implemented.
- **Certificate issue and expiry dates; inconsistency note when issued before domain creation** — ✅ implemented.
- **Clear "too many checks, try again in a minute" on rate limit** — ✅ implemented
  (429 with exactly that wording, 5 requests per 60 seconds).

> **⚠️ Bug fixed this cycle:** `NetworkInfo.https_available` defaulted to `False` while the
> success path only assigned it when `None`. Every successful check therefore reported a
> "No HTTPS" indicator — including sites serving HTTPS. `example.com` and `github.com` were
> both mislabelled. Fixed in `ada897a`.

> **⚠️ Deployment blocker fixed this cycle:** `requirements.txt` contained two environment
> variables (`ADMIN_URL_PREFIX`, `SESSION_LIFETIME_HOURS`) that made
> `pip install -r requirements.txt` fail on any clean machine. Also pinned `bcrypt==4.0.1` —
> passlib 1.7.4 crashes on bcrypt 5.x, which broke admin login on fresh installs.

## Send URLs pasted into the homepage search box to the Checker
**Status: ✅ Done.** `static/js/homepage-search.js` routes URL-shaped input to `/checker?url=`.

## Finish the opportunity detail page fixes

- **Date every verification status so "Last checked" never contradicts the verification card** — ✅ Done
  (`d0f1231`). Each row now carries a date or says "date not recorded" rather than implying
  freshness. Doing this honestly required a new `verified_at` field and a fix for a deeper
  problem: nothing in the codebase had ever written `last_checked_at`, so "Automated analysis ·
  not yet run" showed even when an `analysis_runs` row existed.
- **Show each source's type, what it supports, and when last checked; link indicators to sources** — Partly
  (types, human labels, and Added/Checked dates per source now shown; risk indicators are still
  not linked to the sources that support them).
- **One report card everywhere: neutral type tag + "Unverified community experience"** — ✅ Done.
- **"Not listed yet" for empty tabs; remove duplicated Quick Facts** — ✅ Done (Quick Facts no longer duplicates the hero block, and gained a Verified date row).
- **Full reports page uses the same neutral tags and "unverified" label** — ✅ Done.
- **Clean up Quick Facts (no duplication)** — ✅ Done.
- **Neutral avatar colours and per-source detail labels on the Sources tab** — ✅ Done (Official source / Automated check / Admin entry / Community report, plus per-source dates).

> **Fixed this cycle:** the Overview tab repeated the description that already appears in the
> page header, so the tab opened with a duplicate paragraph instead of content.

## Test the toolbox edge cases
**Status: ✅ Done** (`a32815a`). 53 browser checks across the seven tools.

- Base64 decode accepts URL-safe, unpadded and line-wrapped input; binary output is shown as
  hex with a note instead of silent mojibake. **Retraction:** the non-Latin round trip was
  already correct — `café ☕ 日本語` encoded and decoded fine before the change. The real defect
  was URL-safe input, which is what JWTs and certificate bodies actually contain.
- URL encoding keeps a full URL's structure instead of percent-encoding `://`; decoding is
  tolerant of broken sequences and reports them.
- Timestamps in milliseconds are detected — 13 digits used to convert to the year 57425.
- Regex matching moved into a Web Worker with a 2 s timeout. `(a+)+$` against 40 characters
  previously froze the tab hard enough that navigation timed out.
- Found while testing: every tool left its previous output on screen after a failed input, so
  the result no longer corresponded to the input. All tools now clear it.
- The "runs in your browser" claim still holds: no tool makes a network call, and the regex
  worker is same-origin.

## Phase 1 accessibility pass
**Status: ✅ Done** (`8e7c481`).

- 7 form controls given `for`/`id` pairs — the list filters (`status`, `risk_level`, `sort`),
  the tools category filter, the detail report-type select, and three admin form selects.
  A correction to the earlier entry: those list selects *did* have visible labels, they simply
  were not programmatically associated with their controls.
- Tap targets: 50 elements under 44px became 0 across the public pages; the toolbox's seven
  screens were a separate gap (3 to 9 each) and are now also 0.
- All timestamps moved from `utcnow()` to `datetime.now(timezone.utc)`; the certificate-expiry
  path in `network.py` now attaches UTC before subtracting.
- Measurement note: a 13px checkbox inside a 44px `<label>` row is a 44px target, so the audit
  measures the label. A naive query over inputs reports false positives there.
- Category pills were moved to `-700` shades earlier after measuring contrast — the `-500/90`
  shades failed WCAG AA against white text (cyan was 2.43:1).
- **Still open:** body copy at 13px and meta text at 10px. 15px/12px would read better on
  phones. Deliberately deferred: it is a typography decision, not a defect.

**Outcome: A stable, credible startup product.**

---

# Phase 1B — Deployment and Launch Readiness
**Status: Code-side readiness largely complete; no production deployment yet. The account-enabled versus public-only launch path remains to be settled.**

Goal: Put Radar online safely.

| Item | Status |
|---|---|
| PostgreSQL and Alembic | **✅ Code-side complete; local migration recovery verified.** Production refuses SQLite and refuses to start without an Alembic revision. Isolated migration QA preserved legacy rows; the user's local database now reports `f42a91d8b6c0 (head)`, and Admin Submissions loads. Railway PostgreSQL provisioning and production migration/restore checks remain open. |
| Secrets and `.env.example` | **✅ Template present.** `.env` is ignored; `.env.example` documents development and production settings. Rotate `SECRET_KEY` before launch; rotation invalidates existing signed sessions/CSRF tokens, which is expected. |
| Proxy headers | **Prepared for Railway; staging verification required.** Production client-IP extraction uses Railway's `X-Real-IP` and ignores arbitrary `X-Forwarded-For`; verify the edge header on the deployed staging domain before launch. |
| Rate limits | **✅ Local, with a scaling caveat.** Checker, login, reports and submissions are limited in memory per process. This is acceptable for a single worker; use Redis before multiple workers or horizontal scaling. |
| Harden admin console | **✅ Done.** Signed HttpOnly sessions, production Secure cookies, CSRF, login throttling, noindex/noarchive/no-referrer, and no public Admin link. The submissions inbox adds manual review statuses, notes and an unread badge in the desktop/mobile admin navigation. |
| Pre-launch data cleanup | **Go-live cutover only.** Keep seed/test data and accounts through development and staging. After a backup and launch checks, remove agreed test/demo accounts and records from the production dataset; do not delete local SQLite or QA/test records before deployment. |
| Trust pages and correction response | **Operational correction intake implemented; staging verification remains.** Verify Terms, Privacy and contact details on staging. The public form stores anonymous correction/dispute requests and the admin queue records reasoned decisions in the shared audit stream; it does not depend on production email. Disclose the selected email provider in Privacy before enabling account email. |
| Production email / account activation | **Email setup open; public-only fallback ✅ implemented and QA'd.** For account-enabled launch, authenticate a Radar sending domain (provider-required SPF/DKIM plus appropriate DMARC), configure SMTP and stable HTTPS `PUBLIC_BASE_URL`, and test inbox placement/action links at Gmail and Outlook. Otherwise set `ACCOUNTS_ENABLED=false`; account data is retained, while public pages, Checker and admin remain available and account-required writes are blocked. |
| Production assets | **✅ Compiled locally.** `npm ci` then `npm run build:css` creates the committed `app/static/css/app.css`; public and admin templates load it locally. |
| Railway deployment prep | **✅ Prepared; not deployed.** `/health` endpoint added; dashboard settings are documented in `DEPLOYMENT.md` (start command, pre-deploy migration, and sleep-off guidance). |
| HTTPS, domain, logs, monitoring, backups | **Open — Railway setup required.** Use a Railway-generated domain for staging; choose/attach the production domain, confirm HTTPS, and set up logs/alerts, database backups and a restore test. |
| SSRF test in production | **Open until deployed.** The local checks passed; rerun against the deployed environment. |
> **Already achieved ahead of plan:** `/docs`, `/redoc` and `/openapi.json` are now disabled in
> production (they published the full API schema to anonymous visitors). The app also refuses
> to start in production with a missing or placeholder `SECRET_KEY` instead of silently signing
> sessions with a publicly known value.

**Outcome: A launch-ready codebase, pending provider setup and production checks.**

---

# Phase 2 — User Accounts and Authentication
**Status: ✅ Implemented; isolated QA passed; local acceptance largely complete; not deployed.**

**Decisions recorded:** an account is required for general public feedback, community reports,
and opportunity/tool suggestions. Phase 4 correction/dispute requests are a deliberate exception:
they are public and anonymous, including when `ACCOUNTS_ENABLED=false`. Unverified accounts may
contribute where accounts are required; email confirmation is used for password recovery and email
changes. Password changes require the current password. Ordinary accounts and admin accounts use
separate models and sessions.

### Implemented

- Separate `users` and one-time `account_tokens` tables with an Alembic migration. Existing
  submissions, reports and suggestions are preserved; their new nullable account links remain
  empty until new account-linked contributions are made.
- Registration, login/logout, profile display-name settings, password changes, email changes,
  recovery links, browser-bound CSRF protection, and separate HttpOnly user-session cookies.
- Account-required gates on general feedback, community-report and tool-suggestion endpoints.
  New account-backed records link to the signed-in user; community reports use the profile
  pseudonym (or “Anonymous”). Correction/dispute intake is handled separately in Phase 4.
- Per-account contribution limits in addition to per-IP limits; a separate admin Users page can
  disable or reactivate accounts and revoke their sessions.
- Terms/Privacy updates and sign-in/sign-up links with mobile-friendly navigation.

The account email is not automatically copied into contribution contact fields; those remain
optional so users do not disclose it merely by contributing. Email confirmation is not required
to contribute. The current production host is still unset; deploy only after Railway access returns
and staging checks pass.

**QA performed on isolated SQLite databases:** clean Alembic upgrade; upgrade with a legacy report
row preserved; guest rejection on account-required contribution endpoints; account registration/login; unverified account contributions;
record linking for feedback, reports and tool suggestions; password recovery and email change;
admin user disable/session revocation; browser-bound CSRF rejected a token copied from another
browser; and Jinja rendering. The send-verification route also passed its per-account throttle
check. The existing `project_radar.db` and pre-existing QA databases were not modified or cleaned
up; new isolated QA databases were created and retained.

**Local acceptance update:** the user's SQLite database reached `f42a91d8b6c0 (head)`; Admin
Submissions loads; verification email was delivered and confirmed, email change succeeded, and an
unverified account contribution appeared linked in the admin inbox. Admin disable/reactivate was
also previously confirmed. Gmail placed the test email in Spam. **Password-recovery local test is
not yet confirmed** (the isolated QA flow passed).

**Open before production:** configure a transactional SMTP provider with an authenticated sender
domain, SPF/DKIM and an appropriate DMARC policy; configure production `SMTP_*`, `EMAIL_FROM`, and
stable HTTPS `PUBLIC_BASE_URL`; send verification, recovery and email-change messages to Gmail and
Outlook, check inbox and spam placement, and complete the links on desktop and phone. Name the
selected provider in the Privacy page before enabling account email. The Gmail app password and
Dev Tunnel address are QA-only. Recovery and email-change links are one-use and expire after 45
minutes.

**Outcome: Users can participate in Radar through their own accounts.**

---

# Phase 3 — Opportunity Submission and Review
**Status: Manual MVP shipped; follow-on development held until after launch.**

Allow people to suggest opportunities while keeping publication under Radar's control.

Phase 2's account-linked contribution flow is now locally verified: an unverified account's new
opportunity suggestion appeared under that account in Admin Submissions, while the older
pre-account entry remained unlinked. The manual MVP is already built and is sufficient for launch;
real visitor feedback should inform further work. The selected post-launch sequence is:

**First post-launch addition — admin-triggered URL Checker:** give an administrator an explicit
way to run the existing Checker against a submitted opportunity while reviewing it. Use a CSRF-
protected, rate-limited POST; reuse the existing protections against internal/private addresses;
save the result and timestamp to the submission under an `Automated analysis` source. A run must
never change the submission/listing status or publish anything. This feature is deliberately
after launch; it does not block the manual MVP or public launch.

**Later follow-ons, in order:** (1) admin email alerts only after production email deliverability
is proven; until then, a pending-submissions count on the admin dashboard is the interim option
(the dashboard currently has no submissions metric, though the inbox already shows a new/unread
badge); (2) evidence attachments last, after defining storage limits, file-type and malware
checks, redaction for personal information in screenshots, and a retention policy. Automatic
URL-Checker runs, automated accept/reject decisions, risk screening and automatic publication
remain out of scope.

**Public submission:** One form at `/feedback` handles general feedback, corrections/disputes,
and opportunity suggestions. Suggestions include a proposed name and official URL; contact
email is optional. Honeypot, CSRF, rate limits, duplicate-body checks and duplicate-listing
checks are in place. Correction requests are anonymous; general feedback and opportunity suggestions remain account-required. Nothing is published automatically.

**Human review:** Suggestions land in the admin inbox with status, contact details and an
admin note. An administrator can create a linked listing draft from a suggestion; it starts
as `needs_verification` and `unverified`, and the inbox item records the linked draft. A
separate, deliberate admin review is required before changing the listing to a published
status. Disputes and feedback are handled in the same inbox.

**Not in the manual MVP:** notifications, evidence attachments, automatic URL-Checker runs,
risk screening, automated accept/reject decisions, and automatic publication. The Phase 2 account
layer is implemented and locally accepted, but not deployed; Phase 3 opportunity suggestions and
general feedback remain account-required. The Phase 4 correction/dispute path is public and
anonymous. Once deployed, the manual review and unpublished-draft rules remain unchanged.

**Outcome:** Radar can receive contributions without sacrificing editorial control. The
first manual slice is shipped; automation is not a launch requirement.

---

# Phase 4 — Community Reporting and Moderation Improvements
**Status: Report intake, the shared audit trail, anonymous correction intake, account-gated flagging, category/filter improvements, and helpful votes are implemented and isolated-QA tested. Helpful votes remain default-off and unexposed; pre-launch staging verification remains, and evidence attachments are still deferred.**

Build on reports attached to opportunities and the aggregated reports on the Community page.
The operational correction path uses the existing `/feedback?kind=dispute` form and admin inbox.

**Agreed sequence:**

1. **Moderation audit trail — implemented.** Record the initial `none → pending` submission and
every moderation status transition with a subject type/ID (report ID for reports), previous/new
state, reason, actor, UTC time, and a text snapshot. Write the event in the same transaction as the
status change; the same shared event table now records correction-request receipt and decisions.
The history is read-only in the admin interface. Rejection and removal require a reason; approval
may have one. `removed` is distinct from `rejected`. Existing decisions are not backfilled with
invented history; the audit trail begins with this migration.
2. **Platform correction/dispute request path — implemented; pre-launch verification remains.**
The public form is available anonymously, including when `ACCOUNTS_ENABLED=false`, and stores
requests in the admin inbox without relying on production email. A report-specific request is
linked to both the report and its opportunity; a general correction is linked to the selected
opportunity. The shared `platform_correction_request` audit stream records initial receipt and
every later status transition (`received`, `under review`, `corrected`, `declined`); each later
transition requires a reason. Identity and claims are unverified. A request never automatically
edits a listing or hides a report. Pre-feature requests are not backfilled with invented events;
evidence uploads remain deferred to the final Phase 4 slice.
3. **Public report flagging — implemented behind the account-enabled gate; isolated QA passed.**
Only signed-in accounts can flag an approved report. Each account may flag a given report once;
flags are CSRF-protected, rate-limited, categorized, and recorded in the shared audit stream.
Admins review and close flags with a required reason. A flag never changes report status or
visibility; only a separate reasoned admin moderation action can do that. With
`ACCOUNTS_ENABLED=false`, flag controls are hidden and the endpoint is blocked; anonymous
correction requests remain the review-request path. Accounts are currently paused, so public
flagging remains unavailable until accounts are re-enabled and staging is verified.
4. **Report categories and filters - implemented; isolated QA passed.** Shared labels now
cover report submission, the public community preview and paginated archive, opportunity
report pages, and the admin queue. Public and admin filters expose all seven categories;
stored `ReportType` values are unchanged. Community experiences are explicitly marked
unverified and distinguished from independently verified Radar findings.
5. **Helpful votes — implemented behind `COMMUNITY_VOTES_ENABLED=false`; isolated QA only.**
   The separate feature flag also requires `ACCOUNTS_ENABLED=true`, so accounts remain disabled
   and votes remain hidden/not deployed. One positive vote per account/report is enforced by a
   composite database key; adding/removing is idempotent. Only active, email-verified accounts
   at least 24 hours old may add a vote to another currently approved report. Per-account
   (30/hour) and per-IP (60/hour) add limits use in-memory counters; multi-worker launch requires
   shared rate-limit storage. Public report cards show only the eligible aggregate at three votes
   or more; no voter identities, vote sorting, Pulse/opportunity score, moderation effect, or risk
   influence. Admin suppression excludes an account's votes without deleting their vote rows,
   with a reasoned audit trail; account deletion cascades vote rows.
6. **Evidence attachments — last.** Only after storage limits, file-type and malware checks,
personal-information redaction, and retention rules are decided.

Automated screening, if later added, should be conservative and human-reviewed. It must record
each decision and must not automatically change an opportunity's risk indicators or publish a
verdict. Risk indicators remain independently reviewed and must be linked to their supporting
reports/sources before any aggregation is shown.

**Outcome: A more useful and trustworthy community reporting system without allowing flags or
unverified claims to determine platform risk automatically.**

---

# Phase 4B — URL Checker and Risk Analysis Enhancements
**Status: Cache already built; rest is future.**

| Item | Status |
|---|---|
| Cache results ~10 minutes, label saved results with original check time, never cache failures or timeouts | **Partly.** The cache is built and wired (`services/analyzer/cache.py`, 600s TTL, failures bypass it). **Still open: results served from cache are not labelled as such** — the UI shows when the check ran, not that the answer is up to 10 minutes old. |
| Cross-check domain age against RDAP; show "domain age may be unreliable" on disagreement | Open |
| Run the Checker on each listing's link and save as an "Automated analysis" source with a date | **Partly — genuinely wired now** (`d0f1231`). A checker run whose hostname matches a listing's official URL attaches to that opportunity, refreshes `last_checked_at`, and dates the automated Source row. **Limits:** it fires when someone checks the URL, not automatically at publish, and the match takes the first listing with that host, so two listings on one domain only ever refresh one of them. |
| Re-check published listings periodically so "Last checked" stays meaningful; flag closed or changed links | **Open.** The date now exists and is honest, but nothing refreshes it on a schedule — so an untouched listing will simply age. |
| Show a redirect to a different domain as a risk indicator with its evidence | Open |
| Publish a "How Radar assesses risk" page listing the rules and tiers | Open |
| Optional: saved check history for administrators | Open |
| Optional: AI-assisted analysis, always labelled "Automated analysis", never a verdict | Open |

**Outcome: Risk indicators that are better evidenced and kept up to date.**

---

# Phase 5 — Toolbox Expansion
**Status: The first tool-suggestion review slice is implemented in the Phase 5 patch and isolated-QA tested; Windows application and validation are pending. Additional toolbox tools remain demand-driven.**

**Suggested Tool review MVP:** the public modal, validation, account gate, submission rate limits,
and persistent `tool_suggestions` rows were already in place. The admin review queue is now
implemented with filters for `pending`, `under_review`, `planned`, `in_dev`, `added`, and
`declined`; a latest editable internal note (up to 2,000 characters); and the latest reviewer and
update time. The queue is private to administrators, the note is never exposed to contributors,
and status changes do not send email or build/publish a tool automatically. The note is not an
append-only history; the Phase 4 shared audit log remains focused on its defined report, flag,
correction, and vote-suppression subjects.

**Future toolbox improvements:** add tools based on demand; JSON formatter/validator, QR-code
generator, file-size and data-storage converter; a currency converter defaulting to naira and
crypto price tools (these need an external rates API with caching and must be labelled as
fetching live data, so the "runs in your browser" statement stays accurate for the other
tools); improved search and category filtering; refined mobile usability.

**Outcome: The toolbox grows in response to real needs rather than unnecessary feature
additions.**

---

# Phase 6 — Automated Opportunity Discovery
**Status: Future development — unchanged.**

Explore identifying potential opportunities from public sources: official project
announcements, public grants and scholarships, jobs and freelance opportunities, public Web3
and airdrop announcements, reputable public opportunity directories.

**Potential workflow:** collect candidates from permitted sources → normalise information and
source links → detect duplicates and expired listings → preserve source and discovery
timestamps → run preliminary checks using the same safe URL fetcher and Checker → add
candidates to an administrative review queue → publish only after the required review.

Automation should reduce manual discovery work, not replace editorial judgment or guarantee
legitimacy.

**Outcome: Radar can discover opportunities more efficiently as the platform grows.**

---

# Phase 7 — Community Discussions
**Status: Deferred until there is a reason to introduce them — unchanged.**

Start with focused discussions attached to individual opportunities rather than a
general-purpose social network: is this still active, has anyone received payment, what are
the eligibility requirements, has anyone hit unexpected fees, are there new official updates.
Future capabilities could include replies, moderation, abuse reporting, and notifications —
these require user accounts. Avoid unrestricted direct messages or large generic chat rooms
before there is a clear need and sufficient moderation capacity.

**Outcome: Users can exchange useful context directly where it matters.**

---

# Phase 8 — Contributor Recognition
**Status: Future enhancement — unchanged.**

Contributor profiles and contribution history; helpful-report recognition; trusted-contributor
indicators; notifications when a suggestion is implemented; recognition for well-supported
corrections and useful evidence. Recognition should reward quality and usefulness rather than
report volume, promotional activity, or referral-link posting. A contributor badge must not
imply that every claim from that contributor is accurate.

**Outcome: Encourage constructive participation and better community contributions.**

---

# Phase 9 — Trust, Safety, and Transparency
**Status: Basic Terms, Privacy and corrections/disputes pages shipped; expand as functionality grows.**

Develop clearer public documentation covering: how Radar reviews opportunities; what the URL
Checker actually analyzes, plus a "How Radar assesses risk" page; limitations of automated risk
indicators; how community reports are moderated and screened; what approval or publication does
and does not mean; how users can report abuse or request corrections; how platform owners can
dispute or correct a listing, including what response to expect; how evidence and personal
information are handled, including IP addresses used for rate limiting; how disputes and
inaccurate information are addressed. The basic Terms of Use and Privacy Policy are live in
Phase 1B; continue refining public explanations as the actual review process grows. The footer
already links to the Trust pages.

Only describe processes that Radar actually performs.

**Outcome: Users understand how to interpret Radar's information without mistaking technical
signals or personal reports for guarantees.**

---

# Phase 10 — Monetization and Premium Features
**Status: Later-stage consideration — unchanged.**

Consider monetization after Radar has established useful functionality and a reason for users
to return: faster submission review, enhanced research tools, additional submission-tracking
features, premium convenience features for active contributors. Any premium offering must have
clearly defined benefits. Payment must never guarantee an opportunity's publication,
legitimacy, or favourable review. Keep core trust and safety decisions independent of payment.

**Outcome: Explore sustainable revenue without undermining Radar's credibility.**

---

# Suggested Implementation Order

The phases describe product areas, not a requirement to build everything sequentially.

1. **Stabilize the startup** — core page, Checker, toolbox, provenance and accessibility work
   are substantially complete (Phase 1). Keep addressing verified defects rather than
   reopening completed areas without evidence.
2. **Launch safely** — application-side foundations are in place (Phase 1B): PostgreSQL,
   Alembic, admin hardening, Trust pages, `.env.example`, and compiled local CSS. Next is Railway
   PostgreSQL/migrations, HTTPS/domain, trusted proxy verification, backups/monitoring, the email
   launch-mode decision, cleanup at cutover, Trust-page recheck, and a live SSRF check.
3. **Build the account foundation** (Phase 2) — implemented and locally accepted. Enable accounts
   only with proven email deliverability; otherwise launch public-only with `ACCOUNTS_ENABLED=false`
   until the sender-domain and inbox-placement checks pass. Keep ordinary and admin identities separate.
4. **Extend the human-reviewed contribution MVP** (Phase 3) — the form, inbox and manual draft
   workflow are shipped and locally verified. Hold further Phase 3 work until after launch; the
   first post-launch addition is the admin-triggered, CSRF-protected, rate-limited URL Checker run
   saved to the submission as `Automated analysis`, never affecting status or publication.
5. **Strengthen moderation and risk analysis** as traffic and evidence require (Phases 4 and 4B).
6. **Complete toolbox suggestions** and other additions based on demand (Phase 5).
7. **Explore automated discovery** only with permitted sources and continued human approval
   (Phase 6).
8. **Expand community participation** — focused discussions and contributor recognition only
   if demand justifies them (Phases 7 and 8).
9. **Evaluate monetization** only when the value proposition is clear (Phase 10).

Trust and safety improvements should accompany each phase, not wait until the end. Do not
remove seed/test data or accounts before deployment cutover. At cutover, back up first and remove
only agreed demo/test accounts and records from the production dataset; retain local QA databases
and test data.

---

# Guiding Principles

- Build useful features before adding complexity.
- Keep the startup manageable.
- Do not publish fabricated community activity.
- Preserve source information and communicate uncertainty.
- Show evidence, not verdicts: use counts and reasons, not risk scores or "safe" badges.
- Treat missing data as unknown, never as "no".
- Guard against fake positive reports as well as fake negative ones.
- Never fetch a user-supplied URL without protection against requests to internal addresses.
- Never confuse a published opportunity with a guaranteed legitimate one.
- Keep automated discovery separate from final publication approval.
- Protect users' private information.
- Expand based on actual needs and feedback.
- Monetize value, not trust.

---

**Project Radar's long-term goal:** Become a practical platform where people can discover
opportunities, investigate unfamiliar services, use helpful tools, share experiences, and make
better-informed decisions online.

**Discover. Check. Research. Decide.**
