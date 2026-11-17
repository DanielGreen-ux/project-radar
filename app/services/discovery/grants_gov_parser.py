"""Minimal, source-specific parser for the Grants.gov API pilot.

The full API object is handled only in memory. This module returns a small
allowlisted set of fields and never returns agency contact fields, attachments,
full synopsis text, or other response payload data.
"""
from dataclasses import dataclass
from hashlib import sha256
from html.parser import HTMLParser
import json
import re
from typing import Any
from urllib.parse import urlsplit


PARSER_VERSION = "grantsgov-v1"
MAX_TITLE_CHARS = 300
MAX_AGENCY_CHARS = 200
MAX_ELIGIBILITY_CHARS = 2400
MAX_TYPE_ROWS = 40

_EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
_URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.I)
_PHONE_RE = re.compile(
    r"(?<!\w)(?:\+?\d{1,3}[ .()\-]?)?(?:\(?\d{2,4}\)?[ .\-]?)\d{3}[ .\-]?\d{4}(?!\w)"
)

_EXPLICIT_NON_US_RE = re.compile(
    r"\b(?:non[-\s]?u\.?s\.?|non[-\s]?us|non[-\s]?domestic|international|foreign|"
    r"outside\s+(?:the\s+)?(?:united\s+states|u\.?s\.?))\b",
    re.I,
)
_BROAD_NON_US_PERMISSION_RE = re.compile(
    r"\bfrom\s+(?:all|any)\s+countries\b|\b(?:worldwide|globally|all nationalities|"
    r"any nationality|regardless of nationality|regardless of citizenship)\b",
    re.I,
)
_POTENTIAL_LOCATION_RESTRICTION_RE = re.compile(
    r"\b(?:citizens?|citizenship|nationals?|nationality|residents?|residency|"
    r"domicile|domiciled|located|location|based|territory|country)\b",
    re.I,
)
_CONTRADICTORY_RESTRICTION_RE = re.compile(
    r"\b(?:u\.?s\.?\s+citizens?\s+only|united\s+states\s+citizens?\s+only|"
    r"must\s+be\s+(?:a\s+)?u\.?s\.?\s+citizen|must\s+be\s+(?:a\s+)?citizen\s+of\s+the\s+united\s+states|"
    r"u\.?s\.?\s+residents?\s+only|must\s+reside\s+in\s+the\s+united\s+states|"
    r"domestic\s+applicants?\s+only|only\s+u\.?s\.?[-\s]based|"
    r"non[-\s]?u\.?s\.?\s+(?:applicants?|entities|organizations?)\s+(?:are\s+)?not\s+eligible|"
    r"foreign\s+(?:applicants?|entities|organizations?)\s+(?:are\s+)?not\s+eligible)\b",
    re.I,
)


class _PlainTextExtractor(HTMLParser):
    """Extract text from source markup while dropping script/style content."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in {"script", "style", "noscript"}:
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in {"script", "style", "noscript"} and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self.parts.append(data)


def _plain_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    parser = _PlainTextExtractor()
    try:
        parser.feed(value)
        parser.close()
    except Exception:
        return None
    text = " ".join(" ".join(parser.parts).split())
    return text or None


def _has_contact_data(value: str) -> bool:
    return bool(_EMAIL_RE.search(value) or _URL_RE.search(value) or _PHONE_RE.search(value))


def _bounded_text(value: Any, limit: int, *, reject_contact: bool = False) -> str | None:
    text = _plain_text(value)
    if not text or len(text) > limit:
        return None
    if reject_contact and _has_contact_data(value if isinstance(value, str) else text):
        return None
    if any(ord(char) < 32 and char not in "\t\n\r" for char in text):
        return None
    return text


def _source_type_rows(value: Any) -> list[dict[str, str]]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_TYPE_ROWS:
        raise ValueError("invalid_applicant_types_schema")
    rows: list[dict[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ValueError("invalid_applicant_types_schema")
        raw_id = item.get("id")
        raw_description = item.get("description")
        if not isinstance(raw_id, (str, int)) or not isinstance(raw_description, str):
            raise ValueError("invalid_applicant_types_schema")
        type_id = str(raw_id).strip()
        description = _bounded_text(raw_description, 200, reject_contact=True)
        if not type_id or len(type_id) > 20:
            raise ValueError("invalid_applicant_types_schema")
        # Malformed or contact-bearing type labels are omitted rather than
        # copied into Radar. The ID remains useful for conservative filtering.
        rows.append({"id": type_id, "description": description or ""})
    return rows


def grants_gov_listing_url(record_id: str) -> str:
    """Build the official listing link from a numeric Grants.gov record ID."""
    if not re.fullmatch(r"\d{1,20}", record_id or ""):
        raise ValueError("invalid_source_record_id")
    return f"https://www.grants.gov/search-results-detail/{record_id}"


def _host(url: str) -> str:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname != "www.grants.gov" or parsed.username or parsed.password:
        raise ValueError("invalid_grants_gov_listing_url")
    return parsed.hostname.lower()


@dataclass(frozen=True)
class ParsedGrantsOpportunity:
    source_record_id: str
    opportunity_number: str | None
    title: str
    agency_name: str | None
    agency_code: str | None
    source_url: str
    destination_url: str
    destination_host: str
    effective_host: str
    eligibility_text: str | None
    applicant_types: list[dict[str, str]]
    is_explicit_non_us: bool
    is_individual_eligible: bool
    eligibility_route: str | None
    deadline_text: str | None
    deadline_timezone: None
    deadline_utc: None
    source_updated_text: str | None
    source_status: str | None
    content_hash: str
    is_eligible_for_review: bool
    is_ambiguous: bool
    filter_reason: str | None


def parse_grants_opportunity(
    search_hit: dict[str, Any],
    detail_data: dict[str, Any],
) -> ParsedGrantsOpportunity:
    """Normalize one search/detail pair; raise on structural API drift.

    Eligibility is deliberately exacting: code 21 may qualify as an
    individual-eligible opportunity only when no explicit contradictory
    restriction is present. Code 99 or 25 alone does not qualify. Foreign or
    international eligibility counts only when the source wording says so.
    """
    if not isinstance(search_hit, dict) or not isinstance(detail_data, dict):
        raise ValueError("invalid_opportunity_schema")

    hit_id = str(search_hit.get("id", "")).strip()
    detail_id = str(detail_data.get("id", hit_id)).strip()
    if not re.fullmatch(r"\d{1,20}", hit_id) or detail_id != hit_id:
        raise ValueError("invalid_source_record_id")

    raw_title = detail_data.get("opportunityTitle") or search_hit.get("title")
    title = _bounded_text(raw_title, MAX_TITLE_CHARS, reject_contact=True)
    if not title:
        raise ValueError("invalid_opportunity_title")

    synopsis = detail_data.get("synopsis")
    if not isinstance(synopsis, dict):
        raise ValueError("invalid_synopsis_schema")

    types = _source_type_rows(synopsis.get("applicantTypes"))
    applicant_text = synopsis.get("applicantEligibilityDesc")
    eligibility_text = None
    eligibility_text_blocked = False
    if applicant_text not in (None, ""):
        if not isinstance(applicant_text, str):
            raise ValueError("invalid_eligibility_schema")
        eligibility_text = _bounded_text(
            applicant_text, MAX_ELIGIBILITY_CHARS, reject_contact=True
        )
        # A present field that cannot be retained safely is unknown; do not
        # infer the absence of a restriction from an omitted/scrubbed field.
        eligibility_text_blocked = eligibility_text is None

    descriptions = " ".join(row["description"] for row in types if row["description"])
    eligibility_evidence = " ".join(part for part in (descriptions, eligibility_text or "") if part)
    type_label_suppressed = any(not row["description"] for row in types)
    eligibility_text_blocked = eligibility_text_blocked or type_label_suppressed
    broad_non_us_permission = bool(_BROAD_NON_US_PERMISSION_RE.search(eligibility_evidence))
    has_contradiction = bool(
        _CONTRADICTORY_RESTRICTION_RE.search(eligibility_evidence)
        or (
            _POTENTIAL_LOCATION_RESTRICTION_RE.search(eligibility_evidence)
            and not broad_non_us_permission
        )
    )
    explicit_non_us = bool(
        _EXPLICIT_NON_US_RE.search(eligibility_evidence) or broad_non_us_permission
    ) and not has_contradiction and not eligibility_text_blocked
    has_individual_code = any(row["id"].lstrip("0") == "21" for row in types)
    individual_eligible = (
        has_individual_code and not has_contradiction and not eligibility_text_blocked
    )

    if explicit_non_us:
        eligibility_route = "explicit_non_us"
        eligible = True
        ambiguous = False
        filter_reason = None
    elif individual_eligible:
        eligibility_route = "individual"
        eligible = True
        ambiguous = False
        filter_reason = None
    else:
        eligibility_route = None
        eligible = False
        ambiguous = bool(
            not types
            or eligibility_text_blocked
            or any(row["id"].lstrip("0") in {"25", "99"} for row in types)
            or has_contradiction
        )
        filter_reason = "eligibility_unknown_or_restricted" if ambiguous else "eligibility_not_in_scope"

    agency_name = _bounded_text(
        synopsis.get("agencyName") or search_hit.get("agencyName"),
        MAX_AGENCY_CHARS,
        reject_contact=True,
    )
    agency_code_value = synopsis.get("agencyCode") or search_hit.get("agencyCode")
    agency_code = None
    if isinstance(agency_code_value, str):
        clean_code = _bounded_text(agency_code_value, 40, reject_contact=True)
        agency_code = clean_code

    opportunity_number_value = detail_data.get("opportunityNumber") or search_hit.get("number")
    opportunity_number = None
    if isinstance(opportunity_number_value, str):
        opportunity_number = _bounded_text(opportunity_number_value, 100, reject_contact=True)

    source_url = grants_gov_listing_url(hit_id)
    host = _host(source_url)
    raw_deadline = search_hit.get("closeDate")
    deadline_text = _bounded_text(raw_deadline, 120, reject_contact=True) if raw_deadline not in (None, "") else None
    raw_updated = synopsis.get("lastUpdatedDate")
    source_updated_text = _bounded_text(raw_updated, 120, reject_contact=True) if raw_updated not in (None, "") else None
    raw_status = search_hit.get("oppStatus")
    source_status = _bounded_text(raw_status, 32, reject_contact=True) if raw_status not in (None, "") else None

    normalized_for_hash = {
        "parser_version": PARSER_VERSION,
        "source_record_id": hit_id,
        "opportunity_number": opportunity_number,
        "title": title,
        "agency_name": agency_name,
        "agency_code": agency_code,
        "source_url": source_url,
        "applicant_types": types,
        "eligibility_text": eligibility_text,
        "is_explicit_non_us": explicit_non_us,
        "is_individual_eligible": individual_eligible,
        "deadline_text": deadline_text,
        "source_updated_text": source_updated_text,
        "source_status": source_status,
    }
    content_hash = "grantsgov-v1:" + sha256(
        json.dumps(normalized_for_hash, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    return ParsedGrantsOpportunity(
        source_record_id=hit_id,
        opportunity_number=opportunity_number,
        title=title,
        agency_name=agency_name,
        agency_code=agency_code,
        source_url=source_url,
        destination_url=source_url,
        destination_host=host,
        effective_host=host,
        eligibility_text=eligibility_text,
        applicant_types=types,
        is_explicit_non_us=explicit_non_us,
        is_individual_eligible=individual_eligible,
        eligibility_route=eligibility_route,
        deadline_text=deadline_text,
        deadline_timezone=None,
        deadline_utc=None,
        source_updated_text=source_updated_text,
        source_status=source_status,
        content_hash=content_hash,
        is_eligible_for_review=eligible,
        is_ambiguous=ambiguous,
        filter_reason=filter_reason,
    )
