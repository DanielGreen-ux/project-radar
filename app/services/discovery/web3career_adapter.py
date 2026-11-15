"""Pure, synthetic-tested normalization for the Web3.Career Jobs API.

This module intentionally contains no HTTP client, token handling, scheduler, or
source activation. It converts synthetic API-shaped JSON into the generic
intake model. The provider's exact job-object schema has not been verified, so
field names and aliases in this prototype are provisional and must be checked
against provider documentation or a separately authorized sample before live
use. A separately authorized runner must enforce API terms, source permission,
query limits, and the `apply_url` follow-link requirement before any live
requests or publication.
"""
from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape as _unescape_entities
from html.parser import HTMLParser
import json
import re
from typing import Any

from app.services.opportunity_intake import FetchedOpportunityInput, validate_public_https_url

WEB3_CAREER_SOURCE_KEY = "web3career.jobs"
# Verified 7 Nov 2026: /-/{id} answers 302 to the canonical slugged listing for a
# real id, and 404 for an id that does not exist. It addresses the record without
# this adapter having to reproduce the provider's slug algorithm.
WEB3_CAREER_LISTING_STUB = "https://web3.career/-/{record_id}"
MAX_RECORDS_PER_PAYLOAD = 20
MAX_DESCRIPTION_CHARS = 50_000
MAX_TITLE_CHARS = 300
TRUNCATION_SUFFIX = (
    "\n\n[Description truncated by Radar at 50,000 characters; "
    "review the source for complete terms.]"
)
_EMAIL_RE = re.compile(
    r"(?<![\w.+-])[\w.!#$%&'*+/=?^_`{|}~-]+@"
    r"[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?"
    r"(?:\.[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?)+",
    re.IGNORECASE,
)
_PHONE_RE = re.compile(r"(?<![\w@])\+?\d[\d\s()./-]{5,}\d(?!\w)")
_DATE_LIKE_RE = re.compile(
    r"(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4})"
)


class Web3CareerAdapterError(ValueError):
    """The API-shaped payload cannot safely become a normalized job candidate."""


class _PlainTextExtractor(HTMLParser):
    _BLOCK_TAGS = {
        "address", "article", "blockquote", "br", "dd", "div", "dl", "dt",
        "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2",
        "h3", "h4", "h5", "h6", "header", "hr", "li", "main", "ol",
        "p", "section", "table", "td", "th", "tr", "ul",
    }
    _IGNORED_TAGS = {"script", "style", "noscript", "template"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._ignored_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._IGNORED_TAGS:
            self._ignored_depth += 1
        elif not self._ignored_depth and tag in self._BLOCK_TAGS:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._IGNORED_TAGS and self._ignored_depth:
            self._ignored_depth -= 1
        elif not self._ignored_depth and tag in self._BLOCK_TAGS:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self._ignored_depth:
            self.parts.append(data)


def _text(value: Any) -> str | None:
    """Extract simple scalar text; do not serialize arbitrary nested payloads."""
    if isinstance(value, str):
        result = value.strip()
        return result or None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, dict):
        for key in ("name", "value", "label"):
            result = _text(value.get(key))
            if result:
                return result
    if isinstance(value, list):
        values = [result for item in value if (result := _text(item))]
        return ", ".join(values) if values else None
    return None


def _first_text(job: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = _text(job.get(key))
        if value:
            return value
    return None


def _redact_contact_details(value: str) -> str:
    """Remove email addresses and likely phone numbers from free-text fields."""
    clean = _EMAIL_RE.sub("[email removed]", value)

    def redact_phone(match: re.Match[str]) -> str:
        candidate = match.group(0)
        digits = re.sub(r"\D", "", candidate)
        compact = re.sub(r"\s+", "", candidate)
        # Preserve common numeric date formats such as 2026-11-10.
        if len(digits) < 7 or _DATE_LIKE_RE.fullmatch(compact):
            return candidate
        return "[phone removed]"

    return _PHONE_RE.sub(redact_phone, clean)


def _plain_text(raw: str) -> str:
    parser = _PlainTextExtractor()
    try:
        parser.feed(raw)
        parser.close()
    except Exception as exc:  # HTMLParser is forgiving, but fail closed on unexpected errors.
        raise Web3CareerAdapterError("Job description could not be normalized safely.") from exc
    return _redact_contact_details(" ".join("".join(parser.parts).split()))


def parse_json_payload(raw: str | bytes | bytearray) -> Any:
    """Parse JSON text without network access; malformed input fails closed."""
    if isinstance(raw, (bytes, bytearray)):
        try:
            raw = bytes(raw).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise Web3CareerAdapterError("API response is not valid UTF-8 JSON.") from exc
    if not isinstance(raw, str):
        raise Web3CareerAdapterError("JSON payload must be text or UTF-8 bytes.")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise Web3CareerAdapterError("Malformed JSON; no records can be staged.") from exc


def extract_job_records(payload: Any) -> list[dict[str, Any]]:
    """Extract job dictionaries from the documented mixed-type root array.

    The provider documentation describes a root JSON array containing metadata
    strings plus a nested jobs array. This also accepts a direct array of job
    dictionaries, a `jobs`/`data`/`results` wrapper, and an empty result. It
    rejects ambiguous or malformed shapes rather than guessing.
    """
    if isinstance(payload, dict):
        for key in ("jobs", "data", "results"):
            records = payload.get(key)
            if isinstance(records, list) and all(isinstance(item, dict) for item in records):
                return records
        raise Web3CareerAdapterError("API object did not contain a recognized jobs array.")

    if not isinstance(payload, list):
        raise Web3CareerAdapterError("API response must be a JSON array or a recognized object wrapper.")
    if not payload:
        return []

    nested_job_arrays = [
        item for item in payload
        if isinstance(item, list) and all(isinstance(record, dict) for record in item)
    ]
    if nested_job_arrays:
        non_empty = [records for records in nested_job_arrays if records]
        if len(non_empty) == 1:
            return non_empty[0]
        if len(non_empty) > 1:
            raise Web3CareerAdapterError("API response contains multiple possible jobs arrays.")
        return []
    if all(isinstance(item, dict) for item in payload):
        return payload
    raise Web3CareerAdapterError("Could not locate a dictionary-only jobs array in the API response.")


def _bounded_description(description: str, metadata: list[str]) -> str:
    metadata_text = "\n".join(metadata)
    combined = "\n\n".join(part for part in (description, metadata_text) if part)
    if len(combined) <= MAX_DESCRIPTION_CHARS:
        return combined

    # Preserve source metadata and make any shortened description explicit.
    suffix = TRUNCATION_SUFFIX
    separator = "\n\n" if metadata_text else ""
    available = MAX_DESCRIPTION_CHARS - len(metadata_text) - len(separator) - len(suffix)
    if available < 0:
        raise Web3CareerAdapterError("Source metadata exceeds the Radar description limit.")
    shortened = description[:available].rstrip()
    bounded = shortened + suffix + (separator + metadata_text if metadata_text else "")
    if len(bounded) > MAX_DESCRIPTION_CHARS:
        raise Web3CareerAdapterError("Normalized job description exceeds the Radar staging limit.")
    return bounded


def _display_text(value: str | None) -> str | None:
    """Decode HTML entities in a short display field.

    The live API returns titles such as "Chief Trust &amp; Treasury Officer".
    Left undecoded, Jinja escapes the ampersand again and the page shows
    "&amp;" to the reader. Descriptions are handled separately by _plain_text,
    which already decodes character references.
    """
    if value is None:
        return None
    decoded = _unescape_entities(value)
    return decoded if decoded.strip() else None


def _canonical_listing_url(job: dict[str, Any]) -> str | None:
    """Resolve the canonical Web3.Career listing URL.

    A live response (7 Nov 2026) carries no `url` field at all: the only link is
    `apply_url`, which redirects back to the listing page with tracking parameters.
    When the record has a numeric id, the documented short form is used; otherwise
    an explicit url field is required, as before.
    """
    explicit = _first_text(job, "url", "job_url", "web3career_url")
    if explicit:
        return explicit
    record_id = _first_text(job, "id", "job_id", "jobId")
    if record_id and record_id.isdigit() and len(record_id) <= 20:
        return WEB3_CAREER_LISTING_STUB.format(record_id=record_id)
    return None


def _format_posting_date(value: str) -> str:
    """Turn an RFC 2822 timestamp into an ISO date; leave other text as stated."""
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return value
    if parsed is None:
        return value
    try:
        return parsed.date().isoformat()
    except (AttributeError, ValueError):
        return value


def _epoch_posting_date(value: Any) -> str | None:
    """Fallback for the `date_epoch` integer the live API also sends."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    try:
        return datetime.fromtimestamp(value, tz=timezone.utc).date().isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def normalize_job(
    job: dict[str, Any],
    *,
    category_id: int | None = None,
    source_key: str = WEB3_CAREER_SOURCE_KEY,
) -> FetchedOpportunityInput:
    """Normalize one API job without fetching, publishing, or inferring eligibility."""
    if not isinstance(job, dict):
        raise Web3CareerAdapterError("Each job record must be an object.")

    title_raw = _display_text(_first_text(job, "title", "job_title"))
    company_raw = _display_text(
        _first_text(job, "company", "company_name", "hiringOrganization")
    )
    title = _redact_contact_details(title_raw or "")
    company = _redact_contact_details(company_raw or "") or None
    raw_source_url = _canonical_listing_url(job)
    raw_apply_value = job.get("apply_url")
    raw_apply_url = raw_apply_value if isinstance(raw_apply_value, str) else None
    if not title:
        raise Web3CareerAdapterError("Job is missing a title.")
    if not raw_source_url:
        raise Web3CareerAdapterError("Job is missing its canonical Web3.Career source URL.")
    if not raw_apply_url:
        raise Web3CareerAdapterError("Job is missing the required apply_url destination.")

    # The provider requires apply_url to be used unchanged. Reject whitespace
    # rather than silently trimming or rewriting this field.
    if raw_apply_url != raw_apply_url.strip():
        raise Web3CareerAdapterError("apply_url contains surrounding whitespace and cannot be preserved exactly.")
    try:
        source_url = validate_public_https_url(raw_source_url, "source_url")
        destination_url = validate_public_https_url(raw_apply_url, "destination_url")
    except ValueError as exc:
        raise Web3CareerAdapterError(str(exc)) from exc
    if destination_url != raw_apply_url:
        raise Web3CareerAdapterError("apply_url validation would alter the provider URL.")

    display_title = f"{title} — {company}" if company and company.casefold() not in title.casefold() else title
    if len(display_title) > MAX_TITLE_CHARS:
        raise Web3CareerAdapterError("Job title plus company exceeds the Radar title limit.")

    raw_description = _first_text(job, "description", "description_html") or ""
    description = _plain_text(raw_description)
    metadata: list[str] = []
    location_raw = _display_text(_first_text(job, "location", "job_location", "jobLocation"))
    location = _redact_contact_details(location_raw) if location_raw else None
    remote = job.get("remote")
    if remote is None:
        # The live API names this field is_remote; older documentation used remote.
        remote = job.get("is_remote")
    if isinstance(remote, bool):
        remote_text = "Yes" if remote else "No"
    elif isinstance(remote, str) and remote.strip().lower() in {"yes", "no", "true", "false"}:
        remote_text = "Yes" if remote.strip().lower() in {"yes", "true"} else "No"
    else:
        remote_text = None
    employment_type_raw = _display_text(
        _first_text(job, "employment_type", "employmentType", "type")
    )
    employment_type = _redact_contact_details(employment_type_raw) if employment_type_raw else None
    salary_raw = _display_text(_first_text(job, "salary", "compensation"))
    salary = _redact_contact_details(salary_raw) if salary_raw else None
    posted_raw = _first_text(job, "date_posted", "datePosted", "posted", "date")
    if posted_raw:
        posted = _redact_contact_details(_format_posting_date(posted_raw))
    else:
        posted = _epoch_posting_date(job.get("date_epoch"))
    employer_site = _first_text(job, "company_website", "company_url", "employer_url")
    if employer_site:
        try:
            employer_site = validate_public_https_url(employer_site, "employer_website")
        except ValueError as exc:
            raise Web3CareerAdapterError(str(exc)) from exc

    if company:
        metadata.append(f"Company as listed by Web3.Career: {company}")
    if location:
        metadata.append(f"Location as listed by Web3.Career: {location}")
    if remote_text:
        metadata.append(f"Remote status as listed by Web3.Career: {remote_text}")
    if employment_type:
        metadata.append(f"Employment type as listed by Web3.Career: {employment_type}")
    if salary:
        metadata.append(f"Compensation as listed by Web3.Career: {salary}")
    if posted:
        metadata.append(f"Posting date as listed by Web3.Career: {posted}")
    if employer_site:
        metadata.append(f"Employer website as listed by Web3.Career: {employer_site}")
    description = _bounded_description(description, metadata)

    raw_requirements = _first_text(job, "requirements")
    requirements = _plain_text(raw_requirements) if raw_requirements else None
    raw_applicant_locations = _first_text(
        job, "applicant_location_requirements", "applicantLocationRequirements"
    )
    applicant_locations = (
        _redact_contact_details(_plain_text(raw_applicant_locations))
        if raw_applicant_locations else None
    )
    if applicant_locations:
        location_note = f"Applicant-location requirement as listed by Web3.Career: {applicant_locations}"
        requirements = "\n\n".join(part for part in (requirements, location_note) if part)
    if requirements and len(requirements) > 20_000:
        raise Web3CareerAdapterError("Requirements exceed the Radar staging limit.")

    raw_status = _first_text(job, "status")
    status_lower = (raw_status or "").strip().lower()
    if status_lower == "open":
        status_state = "open"
    elif status_lower in {"closed", "expired", "inactive", "filled"}:
        status_state = "closed"
    else:
        # Do not infer that a job is still accepting applicants merely because
        # it appears in an API response, says "active", or has a remote flag.
        status_state = "unknown"

    record_id = _first_text(job, "id", "job_id", "jobId")
    deadline = _first_text(job, "deadline", "deadline_text", "validThrough", "valid_through")
    if record_id and len(record_id) > 255:
        raise Web3CareerAdapterError("Source record ID exceeds the Radar staging limit.")
    if raw_status and len(raw_status) > 40:
        raise Web3CareerAdapterError("Source status exceeds the Radar staging limit.")
    if deadline and len(deadline) > 120:
        raise Web3CareerAdapterError("Deadline text exceeds the Radar staging limit.")
    if applicant_locations and len(applicant_locations) > 20_000:
        raise Web3CareerAdapterError("Applicant-location requirements exceed the Radar staging limit.")

    return FetchedOpportunityInput(
        source_key=source_key,
        source_record_id=record_id,
        title=display_title,
        description=description,
        requirements=requirements,
        category_id=category_id,
        source_url=source_url,
        destination_url=destination_url,
        eligibility_text=applicant_locations,
        eligibility_scope="unknown",
        deadline_text=deadline,
        source_status=raw_status,
        source_status_state=status_state,
    )


def normalize_payload(
    payload: Any,
    *,
    category_id: int | None = None,
    source_key: str = WEB3_CAREER_SOURCE_KEY,
) -> list[FetchedOpportunityInput]:
    """Normalize a bounded payload; over-cap input fails before partial staging."""
    records = extract_job_records(payload)
    if len(records) > MAX_RECORDS_PER_PAYLOAD:
        raise Web3CareerAdapterError(
            f"Payload exceeds the {MAX_RECORDS_PER_PAYLOAD}-record staging cap; no records normalized."
        )
    return [
        normalize_job(job, category_id=category_id, source_key=source_key)
        for job in records
    ]
