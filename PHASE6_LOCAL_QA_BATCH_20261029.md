# Phase 6 — Candidate Source Reference (Not Imported)

**Prepared:** 29 October 2026  
**Owner-selected scope:** Core Nigeria-first — NIMASA-BEAP, EFCC recruitment, and NiYA course.  
**Status:** Source details prepared as future QA fixtures for the fetch-to-Radar workflow. **No scanner ran and no database records have been created.** The selected design is a private, unlisted candidate queue with explicit admin approval before public listing; if admins are offline, candidates wait. This workflow is not implemented for general Nigerian sources, and this design decision does not authorize fetches or database changes. Recheck each official page before any later staging or listing.

## Guardrails

- Preserve existing QA/test data; do not delete it.
- **Do not manually enter this batch yet.** It is source-reference material, not a scanner output or a database import. The owner selected a private, unlisted candidate queue with explicit admin approval before public listing; this design is not implemented for general Nigerian sources.
- If an admin is offline, a fetched candidate waits; there is no one-hour auto-publication. This policy choice does not authorize any source fetch, database write/migration, or scanner activation.
- The current public opportunities route can display `needs_verification` records; that status is not a hidden/private staging state. A future scanner must use a separate unlisted candidate queue, then require an explicit admin decision before creating/publishing a public listing.
- The source fields should travel together when the workflow is implemented: source name, official URL, and checked/fetched date. Favicon fetch remains off by default; no icon URL is needed.
- No scanner run, database write, or publication occurred in preparing this reference.
- The current model/form has no dedicated deadline field. Put source-stated dates in the description or requirements, preserve any timezone wording, and do not invent a closing time.
- The seed category list has no dedicated Scholarship, Fellowship, or Internship filter; this selected batch avoids that category-mapping issue.

## 1. NIMASA Blue Economy Accelerator Programme (NIMASA-BEAP)

**Category:** Other  
**Name:** NIMASA Blue Economy Accelerator Programme (NIMASA-BEAP)  
**Official source name:** NIMASA-BEAP Portal  
**Official URL:** <https://nbeap.nimasa.gov.ng/>  
**Checked:** 2026-10-29  
**Secondary official evidence:** [NIMASA announcement](https://nimasa.gov.ng/nimasa-unveils-blue-economy-accelerator-programme-national-innovation-hackathon/)  
**Suggested status:** `needs_verification`  
**Suggested verification status:** `unverified`

**Description draft**  
NIMASA-BEAP is an accelerator for Nigerian maritime and blue-economy startups. The official portal lists applications from 5 October to 13 November 2026 and says applying is free. Selected ventures may receive mentorship, capacity-building, investor access, and funding opportunities; no fixed award amount or funding guarantee is stated on the pages reviewed.

**How it works draft**  
Apply through the NIMASA-BEAP portal. The portal describes an eight-step application, including a startup profile, founders/team, subsector, business and impact details, financials, and document uploads. A pitch deck and founder ID are listed; a CAC certificate is optional. The programme schedule lists a hackathon on 8–10 December 2026 and a 12-week accelerator in Q1 2027.

**Requirements draft**  
The portal lists a Nigerian-registered or in-progress startup, maritime/blue-economy activity, at least one Nigerian founder or co-founder, a team of at least two, and a stage from idea to growth. NIMASA’s announcement says the call is for young innovators aged 18–28. Recheck the live eligibility flow before entry; the main-page summary does not explain how the age rule applies across the full team.

**Reward info:** Funding opportunities; not guaranteed  
**Free to participate:** Yes  
**Requires deposit:** No  
**KYC:** No separate KYC rule stated; founder ID is requested.

## 2. EFCC Recruitment Portal — four cadres

**Category:** Jobs  
**Name:** EFCC Recruitment — four cadres  
**Official source name:** EFCC Recruitment Portal  
**Official URL:** <https://recruitment.efcc.gov.ng/>  
**Checked:** 2026-10-29  
**Application route:** <https://recruitment.efcc.gov.ng/signup>  
**Suggested status:** `needs_verification` while the official portal still shows the intake open; change to `closed` or omit if the deadline has passed.  
**Suggested verification status:** `unverified`

**Urgent deadline note:** The portal currently says applications are open until **30 October 2026**. It does not show a closing time or timezone. Check the portal again immediately before entry; do not show this as open after the stated date.

**Description draft**  
The EFCC is inviting qualified Nigerian citizens to apply across four recruitment cadres. The official portal states that applications are open until 30 October 2026 and that applying is free. Age and qualification requirements differ by cadre; applicants should use the official portal for the full rules.

**How it works draft**  
Register on the official portal, verify the email address, complete the online form, upload the required documents, and submit. The portal says only one application is allowed and warns that submitted applications cannot be edited.

**Requirements draft**  
Nigerian citizenship and NIN are required. Age and education requirements vary: the portal lists GL 08, GL 06, GL 04, and professionals/skilled workers cadres. General requirements include declared qualifications, basic computer skills, medical fitness, no tattoos, and no criminal record. The portal also gives extra single-status and height rules for cadets; see the source page for the complete cadre-specific criteria.

**Reward info:** Leave blank; no salary amount is stated on the portal.  
**Free to participate:** Yes — the portal says the application is free.  
**Requires deposit:** No  
**KYC:** NIN is required; do not label that as a separate KYC requirement unless Radar’s field definition calls for it.

## 3. NiYA Academy — “What Comes Next” course

**Category:** Course  
**Name:** What Comes Next — NiYA Academy  
**Official source name:** Nigerian Youth Academy (NiYA)  
**Official URL:** <https://learn.niya.gov.ng/course/What-comes-next>  
**Checked:** 2026-10-29  
**Enrollment route:** The course page’s “Enroll on Course” link.  
**Suggested status:** `needs_verification`  
**Suggested verification status:** `unverified`

**Description draft**  
A free career-readiness course covering career planning, job-search and application skills, workplace readiness, and personal development. The official course page offers online enrollment and an official certificate. No closing date is shown.

**How it works draft**  
Register or sign in to NiYA Academy and enroll through the course page. The page lists a one-hour course, course content, a final assessment, and an official certificate.

**Requirements draft**  
The page says it is intended for young graduates, job seekers, students, youth professionals, and career changers. It does not state a formal age, nationality, or residency restriction, or an application deadline.

**Reward info:** Free course + official certificate  
**Free to participate:** Yes  
**Requires deposit:** No  
**KYC:** No KYC requirement stated on the course page.

## Checks for the eventual fetch-to-review workflow

1. Recheck each official page and preserve the exact source URL, source name, fetch/check date, eligibility, and deadline wording.
2. Confirm fetched candidates stay in a private review queue and do **not** appear on the public opportunity list before an explicit admin decision.
3. Test de-duplication, changed/closed source handling, category mapping, list/detail rendering, provenance display, and mobile layout on the local host.
4. After an admin approves an item for listing, preserve `Unverified` unless a separate, explicit review decision supports another label; the listing must not imply guaranteed funding, eligibility, or endorsement.
5. If a source deadline passes or the offer closes while waiting for review, mark the candidate stale/closed or reject it. Never auto-publish it because an admin was offline.
6. Preserve QA records after the test. Do not publish or transfer them to production without a separate review and approval.
