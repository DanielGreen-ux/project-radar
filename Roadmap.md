# Project Radar — Product Roadmap
**Discover. Check. Research. Decide.**


Radar's first version focuses on delivering its core functionality without requiring every planned feature to be ready at launch.

Phase 1 — Foundation Refinement
Goal: Make the existing platform reliable before expanding it.

Test all existing pages and navigation.

Refine mobile and tablet responsiveness, including the toolbox tool picker on phones.

Improve loading, error, empty, and no-results states.

Ensure opportunity links and community report links lead to the correct destinations.

Verify that Community Pulse uses real, eligible activity.

Ensure demonstration or seed data is not mistaken for genuine community activity.

Clearly distinguish automated technical checks, community claims, and administrative review.

Continue publishing product updates through the official Radar X account.

Finish the URL Checker decisions already made:

Build the assessment wording from weighted signals, so informational rows (such as a blocked address or an undisclosed server) do not count toward the tier. No "minor signal" or "nothing alarming" wording; the top tier avoids "commonly associated with fraud".

If HTTPS fails to connect or negotiate TLS (not on a timeout), try HTTP inside one overall time limit, and treat missing HTTPS as its own indicator.

Use the heading "Could not complete all checks" when only some probes fail, and keep "Site could not be reached" for when everything fails.

Show a generic message for blocked addresses ("This address can't be analysed by Radar") and keep the matching rule in server logs only.

Show certificate issue and expiry dates, and add an inconsistency note only when the certificate was issued before the domain's creation date.

Show a clear "too many checks, try again in a minute" message when the rate limit is hit.

Send URLs pasted into the homepage search box to the Checker.

Finish the opportunity detail page fixes:

Date every verification status, so "Last checked" never contradicts the verification card.

Show each source's type, what it supports, and when it was last checked, and link each risk indicator to its source.

Use one report card everywhere: a neutral type tag plus an "Unverified community experience" label.

Show "Not listed yet" for empty tabs and remove duplicated Quick Facts.

Ensure the full reports page uses the same neutral tags and "unverified" label as the cards.

Clean up Quick Facts (no duplication).

Apply neutral avatar colours and per-source detail labels on the Sources tab.

Test the toolbox edge cases: Base64 with non-Latin characters, malformed URL encoding, timestamps in seconds versus milliseconds, and regular expressions that could freeze the tab. Confirm the tools make no network requests, so the "runs in your browser" statement stays true.

Outcome: A stable, credible startup product.

Phase 1B — Deployment and Launch Readiness
Goal: Put Radar online safely.

Move from SQLite to PostgreSQL and run Alembic migrations on every deploy. SQLite is for local development only, because many hosts' free tiers discard local files.

Keep production secrets in environment variables, never in the repository, and maintain an .env.example.

Run behind the host's proxy with proxy headers enabled and trusted, so rate limits and logs see real client IP addresses.

Rate-limit the Checker, admin login, and suggestion form, using a shared store such as Redis if more than one worker runs.

Harden the admin console: hashed passwords, login rate limiting, secure signed cookies (HttpOnly, Secure, SameSite), CSRF protection on forms, no public link to it, and a noindex tag.

Pre-launch cleanup: delete test opportunities, test reports, and test suggestions; remove placeholder numbers; hide Login and Sign Up until accounts exist; remove the public "Admin" link.

Publish minimum trust pages before launch: Terms of Use, Privacy Policy (including that IP addresses are used for rate limiting), and a clear contact route for platform owners who want to dispute or correct a listing. Add footer links only once these pages exist.

Set up HTTPS and a domain, custom error pages, logging and monitoring, and database backups.

Re-run the SSRF test script (loopback, private ranges, metadata addresses, IPv6 and numeric IP forms, redirects to internal addresses) against the deployed environment.

Outcome: A live, secure first version.

Phase 2 — User Accounts and Authentication
Status: Deferred

Introduce user registration and login when the platform is ready to support user-specific functionality.

Planned capabilities:

Sign-up and login.

Secure password handling and account recovery, including email verification.

User profiles and basic account settings.

A way to associate users with their submissions and reports, with the display name coming from the account rather than being typed into the form.

Access controls for ordinary users and administrators, with administrator accounts kept separate from user accounts.

A Users page in the admin console.

Per-account rate limits, in addition to per-IP limits.

Appropriate protection against spam, abuse, and unauthorized access.

Login and Sign Up return to the navigation when accounts exist.

Additional account features can follow when needed, rather than making the initial authentication system unnecessarily complex.

Outcome: Users can participate in Radar through their own accounts.

Phase 3 — Opportunity Submission and Review
Status: Deferred

Allow users to suggest opportunities while keeping publication under Radar's control.

User submission form
Opportunity name.

Official URL.

Category.

Description and how it works.

Requirements and eligibility.

Optional reward information.

Optional source or evidence links.

Additional notes.

Review workflow
A user submits an opportunity.

Radar validates and stores the submission.

An administrator reviews its relevance, sources, evidence, and safety concerns.

The submission is approved, rejected, or returned for additional information.

Only approved opportunities are published.

Possible statuses:

Pending Review

Under Review

More Information Needed

Approved / Published

Rejected

A published listing must not automatically be described as guaranteed legitimate.

Automated screening (reduces manual review)
One administrator cannot read every submission by hand, so the system screens first and the administrator handles what it cannot decide.

Spam checks: honeypot field, rate limits, duplicate links already in Radar, and banned words and domains.

Run the URL Checker automatically on every submitted link and save the result as the listing's "Automated analysis" source.

Triage: reject clear spam, dead links, and duplicates; hold everything else for review, showing the reason it was held and sorting stronger signals first.

Record the reason for every automatic decision, so held items can be explained and the rules tuned.

Test the rules with sample spam, duplicates, and normal submissions.

Later, once the rules are trusted, consider publishing low-risk submissions automatically as "Needs Verification". Until then, every submission is reviewed by an administrator.

Later, add an admin settings page for screening thresholds and banned words.

Outcome: Radar can receive community contributions without sacrificing editorial control.

Phase 4 — Community Reporting and Moderation Improvements
Status: Foundation exists; future improvements planned

Build on the existing reports attached to opportunities and the aggregated reports on the Community page.

Potential improvements:

Better report moderation and review tools.

More detailed report statuses.

Evidence attachments with privacy protections and redaction.

Report correction and dispute handling, with a response route for the platform being reported on.

Notifications when a report or submission changes status.

Improved reporting categories and filters.

A contributor's ability to track their own submissions.

An auditable record of moderation decisions.

Automated report screening:

Spam checks first, then publish ordinary reports only as unverified community experiences.

Hold reports that use accusation language, and reports that arrive in a sudden burst on one opportunity.

A "Flag this report" button that sends a published report back for review.

Record the reason for every automatic decision.

Keep a human in the loop for accusations about named platforms.

Reports and risk:

Reports never change an opportunity's risk indicators automatically.

Link risk indicators to the reports or sources that support them ("mentioned in N of M reports"), which needs a schema change.

Show helpful votes on reports once accounts exist.

Use the same wording for what the platform actually does ("published", not "approved", if reports are only screened).

Report categories can include payment received, withdrawal problems, unexpected fees, suspicious activity, account restrictions, and expired opportunities.

Reports must remain distinguishable from independently verified findings.

Outcome: A more useful and trustworthy community reporting system.

Phase 4B — URL Checker and Risk Analysis Enhancements
Status: Future development

Make the Checker's findings stronger and connect them to listings.

Cross-check domain age against RDAP when WHOIS data looks inconsistent, and show "domain age may be unreliable" when they disagree.

Cache results for about ten minutes, label saved results with their original check time, and never cache failures or timeouts.

Run the Checker on each listing's link and save the result as an "Automated analysis" source with a date.

Re-check published listings periodically so "Last checked" stays meaningful, and flag links that have closed or changed.

Show a redirect to a different domain as a risk indicator with its evidence.

Publish a "How Radar assesses risk" page that lists the rules and tiers.

Optional: a saved check history for administrators.

Optional: AI-assisted analysis, such as summarising listing text or flagging claim patterns, always labelled "Automated analysis" and never presented as a verdict.

Every feature that fetches a user-supplied URL must keep the SSRF protections.

Outcome: Risk indicators that are better evidenced and kept up to date.

Phase 5 — Toolbox Expansion
Status: Existing tools built; upgrades deferred

Suggested Tool feature
The Suggest a Tool modal, validation, submission, and rate limiting are built.

Remaining capabilities:

Storage of suggestions for administrative review.

Review statuses and administrative notes when the review interface is introduced.

The initial backend can accept suggestions without requiring a full review dashboard immediately.

Future toolbox improvements
Add useful tools based on user demand.

Add the remaining planned tools: JSON formatter and validator, QR-code generator, file-size and data-storage converter.

Add a currency converter (defaulting to naira) and crypto price and conversion tools. These need an external rates API with caching, and they must be labelled as fetching live data, so the "runs in your browser" statement stays accurate for the other tools.

Improve search and category filtering.

Refine mobile usability.

Prioritize tools that provide practical value to Radar users.

Outcome: The toolbox grows in response to real needs rather than unnecessary feature additions.

Phase 6 — Automated Opportunity Discovery
Status: Future development

Explore ways to identify potential opportunities from relevant public sources, such as:

Official project announcements.

Public grants and scholarships.

Jobs and freelance opportunities.

Public Web3 and airdrop announcements.

Reputable public opportunity directories.

Potential workflow:

Collect candidate listings from permitted sources.

Normalize their information and source links.

Detect duplicates and expired listings.

Preserve source and discovery timestamps.

Run appropriate preliminary checks, using the same safe URL fetcher and Checker as submissions.

Add candidates to an administrative review queue.

Publish only after the required review and approval.

Automation should reduce manual discovery work, not replace editorial judgment or guarantee legitimacy.

Outcome: Radar can discover opportunities more efficiently as the platform grows.

Phase 7 — Community Discussions
Status: Deferred until there is a reason to introduce them

Start with focused discussions attached to individual opportunities rather than building a general-purpose social network.

Possible discussion topics:

Is this opportunity still active?

Has anyone received payment?

What are the eligibility requirements?

Has anyone encountered unexpected fees?

Are there new updates from the official project?

Future capabilities could include replies (including replies to reports), moderation, abuse reporting, and notifications. These require user accounts.

Avoid introducing unrestricted direct messages or large generic chat rooms before there is a clear need and sufficient moderation capacity.

Outcome: Users can exchange useful context directly where it matters.

Phase 8 — Contributor Recognition
Status: Future enhancement

Recognize people who make meaningful contributions to Radar.

Potential features:

Contributor profiles and contribution history.

Helpful-report recognition.

Trusted-contributor indicators.

Notifications when a suggestion is implemented.

Recognition for well-supported corrections and useful evidence.

Recognition should reward quality and usefulness rather than report volume, promotional activity, or referral-link posting.

A contributor badge must not imply that every claim from that contributor is accurate.

Outcome: Encourage constructive participation and better community contributions.

Phase 9 — Trust, Safety, and Transparency
Status: Basic guidance exists; expand as functionality grows

Develop clearer public documentation covering:

How Radar reviews opportunities.

What the URL Checker actually analyzes, and a "How Radar assesses risk" page.

Limitations of automated risk indicators.

How community reports are moderated and screened.

What approval or publication does and does not mean.

How users can report abuse or request corrections.

How platform owners can dispute or correct a listing, including what response to expect.

How evidence and personal information are handled, including that IP addresses are used for rate limiting.

How disputes and inaccurate information are addressed.

Full Terms of Use and Privacy Policy (basic versions are needed before launch, in Phase 1B), with a "Trust" column in the footer once these pages exist.

Only describe processes that Radar actually performs.

Outcome: Users understand how to interpret Radar's information without mistaking technical signals or personal reports for guarantees.

Phase 10 — Monetization and Premium Features
Status: Later-stage consideration

Consider monetization after Radar has established useful functionality and a reason for users to return.

Potential ideas previously considered:

Faster submission review.

Enhanced research tools.

Additional submission-tracking features.

Premium convenience features for active contributors.

Any premium offering must have clearly defined benefits. Payment must never guarantee an opportunity's publication, legitimacy, or favorable review.

Keep core trust and safety decisions independent of payment.

Outcome: Explore sustainable revenue without undermining Radar's credibility.

Suggested Implementation Order
The phases above describe product areas, not a requirement to build everything sequentially.

Stabilize the startup: Test existing pages, data, links, and responsive layouts, and finish the Checker and detail page fixes (Phase 1).

Launch safely: Deploy with PostgreSQL, hardened admin access, and the minimum trust pages (Phase 1B).

Build the account foundation: Introduce authentication when needed for user-specific actions (Phase 2).

Implement opportunity submissions: Add the submission endpoint, storage, automated screening, and review workflow (Phase 3).

Strengthen moderation and risk analysis: Improve report handling, privacy, and status tracking, and strengthen the Checker (Phases 4 and 4B).

Complete toolbox suggestions: Add suggestion review and the remaining tools (Phase 5).

Explore automated discovery: Build candidate collection and deduplication with human approval (Phase 6).

Expand community participation: Add focused discussions and contributor recognition if demand justifies them (Phases 7 and 8).

Evaluate monetization: Introduce premium features only when the value proposition is clear (Phase 10).

Trust and safety improvements should accompany each phase, not wait until the end.

Guiding Principles
Build useful features before adding complexity.

Keep the startup manageable.

Do not publish fabricated community activity.

Preserve source information and communicate uncertainty.

Show evidence, not verdicts: use counts and reasons, not risk scores or "safe" badges.

Treat missing data as unknown, never as "no".

Guard against fake positive reports as well as fake negative ones.

Never fetch a user-supplied URL without protection against requests to internal addresses.

Never confuse a published opportunity with a guaranteed legitimate one.

Keep automated discovery separate from final publication approval.

Protect users' private information.

Expand based on actual needs and feedback.

Monetize value, not trust.

Project Radar's long-term goal: Become a practical platform where people can discover opportunities, investigate unfamiliar services, use helpful tools, share experiences, and make better-informed decisions online.

Discover. Check. Research. Decide.

