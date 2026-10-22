# Project Radar — Product Roadmap
**Discover. Check. Research. Decide.**

Last updated: **22 October 2026** · `main` @ `7258136`

---

## Where we are right now

Phase 1 is roughly **two-thirds done**, and Phase 1B is partially done ahead of schedule —
deployment hardening landed earlier than planned because reviewing the code showed two bugs
that would have broken the first deploy.

**Four branches merged into `main` this cycle:**

| Branch | Commit | What it changed |
|---|---|---|
| `chore/deploy-readiness` | `9c154ce` | requirements.txt, production config, cookie flags, API docs |
| `fix/checker-https-signal` | `ada897a` | False "No HTTPS" indicator on every check |
| `fix/mobile-layout` | `5cec83c` | Homepage mobile layout |
| `fix/mobile-list-and-polish` | `a7cdca5` | Mobile list, 404 page, detail duplication, community overflow |

**Verified working after the merge:** all pages return 200, the 404 page renders, the checker
no longer emits a false HTTPS signal, production refuses to boot with a placeholder secret,
and the checker rate-limits at 5 requests/minute.

---

## Next session — start here

1. **Delete the test data.** "Test Opportunity Alpha" is still the first card on the homepage.
2. **Merge nothing — `main` is current.** Just `git pull` and `pip install -r requirements.txt`.
3. Then pick one from the Phase 1 remainder below. The highest-value item is
   **mobile navigation** — see the note under Phase 1.

---

# Phase 1 — Foundation Refinement
**Status: In progress (~65%)**

Goal: Make the existing platform reliable before expanding it.

## Test all existing pages and navigation
**Status: Partly done.** Every page crawled at 390px and 1280px against seeded data.
Found and fixed: a broken mobile opportunity list, a community layout that overflowed 181px
past the viewport, and a `404.html` that was never rendered. Desktop layouts are sound.

**Still open:** mobile has **no navigation at all**. The header nav is `hidden md:flex`, so on a
phone the only route to Tools, Checker or Community is scrolling the homepage. This is the
single biggest usability gap left in Phase 1.

## Refine mobile and tablet responsiveness, including the toolbox tool picker on phones
**Status: Homepage and list done. Toolbox picker not yet reviewed.**

## Improve loading, error, empty, and no-results states
**Status: Partly done.** The 404 page now renders for unknown routes and unknown records.
The opportunities list has a working no-results state and pagination.

**Still open:** no loading state on the checker (a check takes up to 8s), no error boundary,
and `confirm`-style flows in the admin console are unreviewed.

## Ensure opportunity links and community report links lead to the correct destinations
**Status: Verified correct.** Detail, report, and source links all resolve.

## Verify that Community Pulse uses real, eligible activity
**Status: ✅ Verified genuine.** `app/routes/community.py:100-112` builds the feed from real
ORM queries over approved reports and published opportunities, sorted by actual timestamp.
It only *looked* synthetic because the database held seed rows. No code change needed.

## Ensure demonstration or seed data is not mistaken for genuine community activity
**Status: Open.** Still to do: delete seed rows before launch (see the deploy checklist).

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

- **Date every verification status so "Last checked" never contradicts the verification card** — Open.
- **Show each source's type, what it supports, and when last checked; link indicators to sources** — Partly (types and origins shown; no per-source dates yet).
- **One report card everywhere: neutral type tag + "Unverified community experience"** — ✅ Done.
- **"Not listed yet" for empty tabs; remove duplicated Quick Facts** — Partly (Quick Facts no longer duplicates the hero block).
- **Full reports page uses the same neutral tags and "unverified" label** — ✅ Done.
- **Clean up Quick Facts (no duplication)** — ✅ Done.
- **Neutral avatar colours and per-source detail labels on the Sources tab** — Open.

> **Fixed this cycle:** the Overview tab repeated the description that already appears in the
> page header, so the tab opened with a duplicate paragraph instead of content.

## Test the toolbox edge cases
**Status: Open.** Not yet verified: Base64 with non-Latin characters, malformed URL encoding,
timestamps in seconds vs milliseconds, and catastrophic-backtracking regex input that could
freeze the tab. The "runs in your browser" claim holds for the seven current tools (no network
calls), but it has not been proven under those inputs.

## Phase 1 accessibility pass
**Status: Open, not previously listed.**

- 3 unlabelled `<select>` elements on the opportunities list (`status`, `risk_level`, `sort`).
- 18–20 tap targets under 44px on the mobile list page; `Admin` in the header is 36×16.
- Body copy at 13px and meta text at 10px; 15px/12px would be more readable on phones.
- Category pills were moved to `-700` shades this cycle after measuring contrast — the
  `-500/90` shades failed WCAG AA against white text (cyan was 2.43:1).

**Outcome: A stable, credible startup product.**

---

# Phase 1B — Deployment and Launch Readiness
**Status: Partly done ahead of schedule**

Goal: Put Radar online safely.

| Item | Status |
|---|---|
| PostgreSQL instead of SQLite | **Open** — still `sqlite+aiosqlite`. Many free tiers discard local files. |
| Secrets in env vars, never in the repo, maintain `.env.example` | ✅ `.env` gitignored and out of history. **`.env.example` must be replaced** — the old one contained a real `SECRET_KEY` and a plaintext `ADMIN_PASSWORD_HASH`. A clean template is ready. |
| Proxy headers so rate limits and logs see real client IPs | **Open** — depends on the host. |
| Rate-limit Checker, admin login, suggestion form | **Partly.** Checker (5/60s), suggestions and reports (hashed IP) are limited. Admin login is **not**. **The checker's limiter is in-memory per worker** — with more than one worker the effective limit multiplies. Needs Redis as the roadmap already notes. |
| Harden admin console | **Partly.** Bcrypt hashing ✅, signed HttpOnly cookies ✅, `SameSite=lax` ✅, `Secure` in production ✅ (fixed this cycle). **Still open: CSRF protection on forms, login rate limiting, `noindex`, removing the public Admin link.** |
| Pre-launch cleanup: delete test data, hide Login/Sign Up, remove public Admin link | **Open** — all four. |
| Trust pages: Terms, Privacy (incl. IP use for rate limiting), dispute contact | **Open.** The Community page already gives a dispute route by email, which is a start. |
| HTTPS, domain, custom error pages, logging/monitoring, backups | **Partly.** Custom 404 ✅ (fixed this cycle). The rest is open. |
| Re-run the SSRF test script against the deployed environment | **Partly.** Verified locally: 9 attack URLs blocked including `169.254.169.254`, `[::1]`, `::1`, `metadata.google.internal`, private ranges, and redirect targets. Must be repeated once deployed. |

> **Already achieved ahead of plan:** `/docs`, `/redoc` and `/openapi.json` are now disabled in
> production (they published the full API schema to anonymous visitors). The app also refuses
> to start in production with a missing or placeholder `SECRET_KEY` instead of silently signing
> sessions with a publicly known value.

**Outcome: A live, secure first version.**

---

# Phase 2 — User Accounts and Authentication
**Status: Deferred — unchanged.**

Introduce user registration and login when the platform is ready to support user-specific
functionality. Sign-up and login; secure password handling and account recovery with email
verification; profiles and basic settings; a way to associate users with their submissions and
reports, with display names coming from the account rather than typed into the form; access
controls for ordinary users and administrators, with administrator accounts kept separate; a
Users page in the admin console; per-account rate limits in addition to per-IP limits;
protection against spam, abuse, and unauthorised access. Login and Sign Up return to the
navigation when accounts exist. Additional account features can follow when needed.

**Outcome: Users can participate in Radar through their own accounts.**

---

# Phase 3 — Opportunity Submission and Review
**Status: Deferred — unchanged.**

Allow users to suggest opportunities while keeping publication under Radar's control.

**User submission form:** name, official URL, category, description, how it works,
requirements and eligibility, optional reward information, optional source or evidence links,
additional notes.

**Review workflow:** a user submits → Radar validates and stores → an administrator reviews
relevance, sources, evidence, and safety concerns → approved, rejected, or returned for more
information → only approved opportunities are published. Statuses: Pending Review, Under
Review, More Information Needed, Approved/Published, Rejected. A published listing must not
automatically be described as guaranteed legitimate.

**Automated screening:** honeypot field, rate limits, duplicate links already in Radar, banned
words and domains; run the URL Checker on every submitted link and save the result as the
listing's "Automated analysis" source; reject clear spam, dead links, and duplicates, hold
everything else with the reason shown and stronger signals sorted first; record the reason for
every automatic decision. Later, once rules are trusted, consider publishing low-risk
submissions automatically as "Needs Verification". Later still, an admin settings page for
screening thresholds and banned words.

**Outcome: Radar can receive community contributions without sacrificing editorial control.**

> **Note on the Community page "submit" idea:** the right place for a submission form is the
> Opportunities page, not Community — Community is where people report *experience* with
> things already listed. Mixing "here's something new" with "here's what happened to me" will
> muddle both. A minimal version (form → admin queue as *Pending Review*, nothing public until
> approved) is a small slice of Phase 3 that doesn't require Phase 2.

---

# Phase 4 — Community Reporting and Moderation Improvements
**Status: Foundation exists; future improvements planned.**

Build on the existing reports attached to opportunities and the aggregated reports on the
Community page.

**Potential improvements:** better moderation and review tools; more detailed report statuses;
evidence attachments with privacy protections and redaction; correction and dispute handling
with a response route for the platform being reported on; notifications on status change;
improved reporting categories and filters; a contributor's ability to track their own
submissions; an auditable record of moderation decisions.

**Automated report screening:** spam checks first, then publish ordinary reports only as
unverified community experiences; hold reports that use accusation language and reports
arriving in a sudden burst on one opportunity; a "Flag this report" button that sends a
published report back for review; record the reason for every automatic decision; keep a human
in the loop for accusations about named platforms.

**Reports and risk:** reports never change an opportunity's risk indicators automatically;
link risk indicators to the reports or sources that support them ("mentioned in N of M
reports"), which needs a schema change; show helpful votes once accounts exist; use the same
wording for what the platform actually does ("published", not "approved", if reports are only
screened); categories can include payment received, withdrawal problems, unexpected fees,
suspicious activity, account restrictions, and expired opportunities. Reports must remain
distinguishable from independently verified findings.

**Outcome: A more useful and trustworthy community reporting system.**

---

# Phase 4B — URL Checker and Risk Analysis Enhancements
**Status: Cache already built; rest is future.**

| Item | Status |
|---|---|
| Cache results ~10 minutes, label saved results with original check time, never cache failures or timeouts | ✅ **Built** (`services/analyzer/cache.py`, 600s TTL, wired into the orchestrator). Failures bypass the cache. Incremental improvement left: exposing the original check time in the UI. |
| Cross-check domain age against RDAP; show "domain age may be unreliable" on disagreement | Open |
| Run the Checker on each listing's link and save as an "Automated analysis" source with a date | Partly — seeding does this manually |
| Re-check published listings periodically so "Last checked" stays meaningful; flag closed or changed links | Open |
| Show a redirect to a different domain as a risk indicator with its evidence | Open |
| Publish a "How Radar assesses risk" page listing the rules and tiers | Open |
| Optional: saved check history for administrators | Open |
| Optional: AI-assisted analysis, always labelled "Automated analysis", never a verdict | Open |

**Outcome: Risk indicators that are better evidenced and kept up to date.**

---

# Phase 5 — Toolbox Expansion
**Status: Existing tools built; upgrades deferred.**

**Suggested Tool feature:** the modal, validation, submission, and rate limiting are built.
Remaining: storage of suggestions for administrative review, plus review statuses and admin
notes when the review interface arrives.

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
**Status: Basic guidance exists; expand as functionality grows.**

Develop clearer public documentation covering: how Radar reviews opportunities; what the URL
Checker actually analyzes, plus a "How Radar assesses risk" page; limitations of automated risk
indicators; how community reports are moderated and screened; what approval or publication does
and does not mean; how users can report abuse or request corrections; how platform owners can
dispute or correct a listing, including what response to expect; how evidence and personal
information are handled, including IP addresses used for rate limiting; how disputes and
inaccurate information are addressed. Full Terms of Use and Privacy Policy (basic versions
needed before launch, in Phase 1B), with a "Trust" column in the footer once these pages exist.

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

1. **Stabilize the startup** — test pages, data, links, responsive layouts, finish the Checker
   and detail page fixes **(Phase 1)**. *Two-thirds done.*
2. **Launch safely** — deploy with PostgreSQL, hardened admin access, and the minimum trust
   pages **(Phase 1B)**. *Partly done ahead of schedule.*
3. **Build the account foundation** — authentication when needed for user-specific actions
   **(Phase 2)**.
4. **Implement opportunity submissions** — endpoint, storage, automated screening, review
   workflow **(Phase 3)**.
5. **Strengthen moderation and risk analysis** **(Phases 4 and 4B)**.
6. **Complete toolbox suggestions** **(Phase 5)**.
7. **Explore automated discovery** **(Phase 6)**.
8. **Expand community participation** — focused discussions and contributor recognition if
   demand justifies them **(Phases 7 and 8)**.
9. **Evaluate monetization** — only when the value proposition is clear **(Phase 10)**.

Trust and safety improvements should accompany each phase, not wait until the end.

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
