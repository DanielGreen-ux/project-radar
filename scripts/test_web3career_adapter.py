"""Synthetic-only contract tests for the Web3.Career API normalizer.

No API token, HTTP client, live endpoint, database, or scanner is used.
"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.discovery.preliminary_review_flags import preliminary_review_flags
from app.services.discovery.web3career_fixture import build_live_shape_payload
from app.services.discovery.web3career_adapter import (
    MAX_DESCRIPTION_CHARS,
    MAX_RECORDS_PER_PAYLOAD,
    WEB3_CAREER_SOURCE_KEY,
    TRUNCATION_SUFFIX,
    Web3CareerAdapterError,
    extract_job_records,
    normalize_job,
    normalize_payload,
    parse_json_payload,
)


class Web3CareerAdapterTests(unittest.TestCase):
    def make_job(self):
        return {
            "id": "position-42",
            "title": "Senior Solidity Engineer",
            "company": "Acme Protocol (invented)",
            "url": "https://source.example.com/jobs/position-42",
            "apply_url": "https://jobs.acme.example.com/apply?id=42&source=synthetic",
            "company_website": "https://acme.example.com/",
            "description": (
                "<p>Build &amp; maintain <strong>Solidity</strong> contracts.</p>"
                "<ul><li>Review code</li></ul><script>must not appear</script>"
            ),
            "location": "Nigeria",
            "remote": True,
            "employment_type": "Full-time",
            "salary": "Not disclosed",
            "date_posted": "2026-10-29",
            "tags": ["solidity", "blockchain"],
        }

    def test_extracts_documented_mixed_root_array(self):
        jobs = [self.make_job(), {**self.make_job(), "id": "position-43"}]
        payload = ["metadata-one", "metadata-two", jobs]
        self.assertEqual(extract_job_records(payload), jobs)

    def test_accepts_direct_job_array_and_wrapper(self):
        jobs = [self.make_job()]
        self.assertEqual(extract_job_records(jobs), jobs)
        self.assertEqual(extract_job_records({"jobs": jobs}), jobs)
        self.assertEqual(extract_job_records({"data": jobs}), jobs)
        self.assertEqual(extract_job_records([]), [])
        self.assertEqual(extract_job_records(["metadata", []]), [])
        self.assertEqual(normalize_payload([]), [])

    def test_rejects_ambiguous_nested_job_arrays(self):
        with self.assertRaisesRegex(Web3CareerAdapterError, "multiple possible"):
            extract_job_records(["metadata", [self.make_job()], [self.make_job()]])

    def test_parses_empty_json_and_fails_closed_on_malformed_json(self):
        self.assertEqual(parse_json_payload("[]"), [])
        self.assertEqual(parse_json_payload(b'["fixture", []]'), ["fixture", []])
        with self.assertRaisesRegex(Web3CareerAdapterError, "Malformed JSON"):
            parse_json_payload('[{"title":')
        with self.assertRaisesRegex(Web3CareerAdapterError, "UTF-8"):
            parse_json_payload(b"\xff\xfe")

    def test_normalizes_without_inference_or_apply_url_rewriting(self):
        job = self.make_job()
        normalized = normalize_job(job, category_id=7)
        self.assertEqual(normalized.source_key, WEB3_CAREER_SOURCE_KEY)
        self.assertEqual(normalized.source_record_id, "position-42")
        self.assertEqual(normalized.title, "Senior Solidity Engineer — Acme Protocol (invented)")
        self.assertEqual(normalized.source_url, job["url"])
        self.assertEqual(normalized.destination_url, job["apply_url"])
        self.assertEqual(normalized.category_id, 7)
        self.assertIn("Build & maintain Solidity contracts.", normalized.description)
        self.assertIn("Company as listed by Web3.Career: Acme Protocol (invented)", normalized.description)
        self.assertIn("Location as listed by Web3.Career: Nigeria", normalized.description)
        self.assertIn("Remote status as listed by Web3.Career: Yes", normalized.description)
        self.assertIn("Employer website as listed by Web3.Career: https://acme.example.com/", normalized.description)
        self.assertIn("2026-10-29", normalized.description)
        self.assertNotIn("<p>", normalized.description)
        self.assertNotIn("must not appear", normalized.description)
        self.assertEqual(normalized.eligibility_scope, "unknown")
        self.assertIsNone(normalized.eligibility_text)
        self.assertEqual(normalized.source_status_state, "unknown")

    def test_html_entities_remain_plain_text_for_template_escaping(self):
        job = self.make_job()
        job["description"] = "Escaped: &lt;script&gt;alert(1)&lt;/script&gt; &amp; &#x1F680;"
        normalized = normalize_job(job)
        self.assertIn("<script>alert(1)</script>", normalized.description)
        self.assertIn("& 🚀", normalized.description)
        # It is ordinary text; the Jinja admin template must autoescape it.
        self.assertNotIn("<script>alert(1)</script>", normalized.destination_url)

    def test_redacts_email_and_phone_but_keeps_dates_unicode_and_pay(self):
        job = self.make_job()
        job["description"] = (
            "<p>Contact hiring@example.com or +234 803 555 0199.</p>"
            "<p>Date 2026-11-10; pay ₦450,000–₦600,000 and 0.5 ETH monthly. β 🚀</p>"
        )
        normalized = normalize_job(job)
        self.assertNotIn("hiring@example.com", normalized.description)
        self.assertNotIn("+234 803 555 0199", normalized.description)
        self.assertIn("[email removed]", normalized.description)
        self.assertIn("[phone removed]", normalized.description)
        self.assertIn("2026-11-10", normalized.description)
        self.assertIn("₦450,000–₦600,000", normalized.description)
        self.assertIn("0.5 ETH", normalized.description)
        self.assertIn("β 🚀", normalized.description)

    def test_long_description_is_explicitly_truncated_to_staging_limit(self):
        job = self.make_job()
        job["description"] = "x" * (MAX_DESCRIPTION_CHARS + 5_000)
        normalized = normalize_job(job)
        self.assertLessEqual(len(normalized.description), MAX_DESCRIPTION_CHARS)
        self.assertIn(TRUNCATION_SUFFIX.strip(), normalized.description)
        self.assertIn("Company as listed by Web3.Career", normalized.description)

    def test_caps_batch_at_twenty_without_returning_a_partial_batch(self):
        jobs = [{**self.make_job(), "id": f"position-{i}"} for i in range(MAX_RECORDS_PER_PAYLOAD + 1)]
        with self.assertRaisesRegex(Web3CareerAdapterError, "20-record staging cap"):
            normalize_payload(["fixture metadata", jobs])

    def test_preserves_explicit_applicant_location_and_deadline_only(self):
        job = self.make_job()
        job["applicant_location_requirements"] = ["Nigeria", "Ghana"]
        job["deadline"] = "2026-11-10 23:59 WAT"
        normalized = normalize_job(job)
        self.assertEqual(normalized.eligibility_text, "Nigeria, Ghana")
        self.assertEqual(normalized.deadline_text, "2026-11-10 23:59 WAT")
        self.assertEqual(normalized.eligibility_scope, "unknown")

    def test_location_variants_are_kept_source_stated_not_classified(self):
        variants = (
            ("Remote (global)", None),
            ("Nigeria, Ghana, Kenya only", "Nigeria, Ghana, Kenya"),
            ("Not stated", None),
            ("Enugu, Nigeria", "Nigeria only"),
        )
        for location, applicants in variants:
            with self.subTest(location=location):
                job = self.make_job()
                job["location"] = location
                if applicants:
                    job["applicant_location_requirements"] = applicants
                else:
                    job.pop("applicant_location_requirements", None)
                normalized = normalize_job(job)
                self.assertIn(f"Location as listed by Web3.Career: {location}", normalized.description)
                self.assertEqual(normalized.eligibility_scope, "unknown")
                self.assertEqual(normalized.eligibility_text, applicants)

    def test_maps_only_explicit_open_and_closed_statuses(self):
        job = self.make_job()
        job["status"] = "open"
        self.assertEqual(normalize_job(job).source_status_state, "open")
        job["status"] = "active"
        self.assertEqual(normalize_job(job).source_status_state, "unknown")
        job["status"] = "expired"
        self.assertEqual(normalize_job(job).source_status_state, "closed")

    def test_rejects_hostile_links_and_credentials(self):
        bad_urls = (
            "javascript:alert(1)",
            "data:text/html,<script>alert(1)</script>",
            "jobs.example.com/apply/42",  # no scheme
            "https://user@jobs.example.com/apply/42",
            "https://attacker.example.com@jobs.example.com/apply/42",
        )
        for url in bad_urls:
            with self.subTest(url=url):
                job = self.make_job()
                job["apply_url"] = url
                with self.assertRaises(Web3CareerAdapterError):
                    normalize_job(job)

    def test_different_application_host_is_allowed_but_flagged(self):
        job = self.make_job()
        job["apply_url"] = "https://ats.vendor.example.net/apply/42"
        normalized = normalize_job(job)
        flags = preliminary_review_flags(
            description=normalized.description,
            source_url=normalized.source_url,
            destination_url=normalized.destination_url,
        )
        self.assertTrue(any("differs from the listed employer website" in flag for flag in flags))

    def test_punycode_and_wallet_signing_language_trigger_preliminary_flags(self):
        job = self.make_job()
        job["apply_url"] = "https://xn--exmple-cua.example/apply/42"
        job["description"] = "Connect your wallet and sign this transaction to continue."
        normalized = normalize_job(job)
        flags = preliminary_review_flags(
            description=normalized.description,
            source_url=normalized.source_url,
            destination_url=normalized.destination_url,
        )
        self.assertTrue(any("Wallet or transaction-signing language" in flag for flag in flags))
        self.assertTrue(any("punycode/IDN" in flag for flag in flags))

    def test_rejects_missing_required_links_and_apply_url_whitespace(self):
        job = self.make_job()
        job.pop("apply_url")
        with self.assertRaisesRegex(Web3CareerAdapterError, "apply_url"):
            normalize_job(job)

        job = self.make_job()
        job["apply_url"] = "https://jobs.acme.example.com/apply?x=1 "
        with self.assertRaisesRegex(Web3CareerAdapterError, "whitespace"):
            normalize_job(job)

    def test_rejects_missing_canonical_source_url_and_title(self):
        job = self.make_job()
        job.pop("url")
        with self.assertRaisesRegex(Web3CareerAdapterError, "canonical"):
            normalize_job(job)

        job = self.make_job()
        job.pop("title")
        with self.assertRaisesRegex(Web3CareerAdapterError, "title"):
            normalize_job(job)

    def test_empty_and_malformed_payloads_never_yield_candidates(self):
        self.assertEqual(normalize_payload(parse_json_payload("[]")), [])
        with self.assertRaises(Web3CareerAdapterError):
            normalize_payload(parse_json_payload("{broken"))


class LiveResponseShapeTests(unittest.TestCase):
    """The shape the API actually returned on 7 Nov 2026, not the documented one.

    These are the tests that would have caught the first live fetch failing: the
    response has no `url` field, names the remote flag `is_remote`, dates are
    RFC 2822, and apply_url points back at Web3.Career itself.
    """

    def setUp(self):
        self.records = normalize_payload(build_live_shape_payload())

    def test_every_live_record_normalizes(self):
        self.assertEqual(len(self.records), 3)

    def test_canonical_listing_url_is_derived_from_the_numeric_id(self):
        self.assertEqual(self.records[0].source_url, "https://web3.career/-/156020")
        self.assertEqual(self.records[1].source_url, "https://web3.career/-/156019")

    def test_apply_url_is_untouched_including_its_token(self):
        self.assertEqual(self.records[0].destination_url, "https://web3.career/r/wIDM2UTM__ZyLkVz")
        self.assertEqual(self.records[2].destination_url, "https://web3.career/r/3EDM2UTM__ZyLkVz")

    def test_is_remote_is_read_as_the_remote_flag(self):
        self.assertIn("Remote status as listed by Web3.Career: No", self.records[0].description)
        self.assertIn("Remote status as listed by Web3.Career: Yes", self.records[1].description)

    def test_rfc2822_date_becomes_an_iso_date(self):
        self.assertIn("Posting date as listed by Web3.Career: 2026-11-07", self.records[0].description)

    def test_date_epoch_is_used_when_the_text_date_is_absent(self):
        payload = build_live_shape_payload()
        job = payload[2][0]
        job.pop("date")
        record = normalize_payload(payload)[0]
        self.assertIn("Posting date as listed by Web3.Career: 2026-11-07", record.description)

    def test_numeric_id_becomes_the_record_id(self):
        self.assertEqual(self.records[0].source_record_id, "156020")

    def test_title_gains_the_company_without_duplicating_it(self):
        self.assertEqual(self.records[0].title, "Events Coordinator — Rain")

    def test_status_is_not_inferred_from_presence(self):
        for record in self.records:
            self.assertEqual(record.source_status_state, "unknown")

    def test_non_numeric_id_without_url_still_fails_closed(self):
        payload = build_live_shape_payload()
        payload[2][0]["id"] = "not-a-number"
        with self.assertRaisesRegex(Web3CareerAdapterError, "canonical"):
            normalize_payload(payload)

    def test_escaped_ampersand_in_a_title_is_decoded_once(self):
        """The live API sends "Chief Trust &amp; Treasury Officer"."""
        payload = build_live_shape_payload()
        payload[2][0]["title"] = "Chief Trust &amp; Treasury Officer"
        record = normalize_payload(payload)[0]
        self.assertEqual(record.title, "Chief Trust &amp; Treasury Officer".replace("&amp;", "&") + " — Rain")
        self.assertNotIn("&amp;", record.title)
        self.assertIn("&", record.title)

    def test_escaped_entities_in_company_and_location_are_decoded(self):
        payload = build_live_shape_payload()
        payload[2][0]["company"] = "Marks &amp; Spencer"
        payload[2][0]["location"] = "Brighton &amp; Hove, UK"
        record = normalize_payload(payload)[0]
        self.assertIn("Marks & Spencer", record.title)
        self.assertIn("Brighton & Hove, UK", record.description)

    def test_contact_details_are_removed_from_the_live_description(self):
        self.assertNotIn("events@example.com", self.records[0].description)
        self.assertNotIn("555 0100", self.records[0].description)

    def test_no_record_claims_a_status_or_eligibility_scope(self):
        for record in self.records:
            self.assertEqual(record.eligibility_scope, "unknown")


if __name__ == "__main__":
    unittest.main(verbosity=2)
