# Phase 6 Privacy Policy addition — draft for project-owner review

**Status:** Draft only; not applied to `app/templates/legal/privacy.html`. This draft concerns the deferred Grants.gov pilot, which is parked and remains disabled under the 29 October 2026 Nigeria-first scope decision. Current official API terms have not yet been formally accepted/recorded by an authenticated admin. This draft does not authorize any source collection or alter the active manual-curation path.

The existing Privacy Policy should not be rebuilt. The focused gap is that it does not describe public-source opportunity discovery, the limited source records used for human review, contact-field minimization, or the approved pilot retention periods.

## Suggested addition to “2. What we hold, and why”

| When | What is kept | Why |
| --- | --- | --- |
| Radar runs the Grants.gov opportunity-discovery pilot (only if enabled) | A limited set of public opportunity fields and identifiers needed to review a candidate, link to the official source, detect duplicates, and check for source changes. Source contact fields, attachment files, full raw descriptions, and raw API responses may be processed transiently but are not stored. Radar does not send account details, reports, feedback, or other user-submitted content in its API requests. | To identify possible opportunities for a person to review. Every candidate requires human review before a Radar draft is created or anything is published. A source listing is not a safety or legitimacy finding. |

## Suggested addition to “6. How long we keep things”

- **Grants.gov pilot records (only if enabled):** pending candidates are archived/scrubbed after 30 days; rejected/archived candidate markers, seen-key metrics, and machine audit records may be retained for up to 12 months; terminal run logs are retained for 60 days. Raw API responses and reviewer snapshots are not retained. Public listings are not affected by the discovery cleanup and remain subject to Radar’s ordinary listing review and retention practices.

## Review notes before applying

- The project owner approved the 30/12/60-day schedule on 29 October 2026. This is a policy decision only; no cleanup has been run. The authenticated admin confirmation has not been recorded in a database.
- The wording distinguishes source records from information about Radar users and says the pilot is conditional on being enabled. Confirm the source fields, transient handling, and schedule against the final migration/retention implementation before publishing.
- If approved, insert the two passages into the existing sections, update the Privacy page’s displayed `last_updated` date, and then re-review the rendered page. Do not check the privacy/retention admin gates until that review is complete.
