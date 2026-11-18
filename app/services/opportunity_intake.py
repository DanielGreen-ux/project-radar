"""Generic, permission-gated staging and admin-review policy.

This module does not fetch URLs, schedule jobs, or publish on a timer. A future
adapter may call `stage_fetched_candidate` only after the default-off global
switch and the matching, enabled source-permission record are both satisfied.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
import hashlib
import ipaddress
import json
import re
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import (
    AdminUser,
    Category,
    ModerationSubjectType,
    Opportunity,
    OpportunityIntakeCandidate,
    OpportunityIntakeSource,
    OpportunityStatus,
    Source,
    SourceType,
    VerificationStatus,
)
from app.models.types import utcnow
from app.services.moderation_audit import append_moderation_audit_event
from app.services.slugs import slugify


SUPPORTED_SOURCE_FIELDS = {
    "source_record_id",
    "title",
    "description",
    "how_it_works",
    "requirements",
    "reward_info",
    "category_id",
    "source_url",
    "destination_url",
    "eligibility_text",
    "eligibility_scope",
    "deadline_text",
    "deadline_timezone",
    "source_status",
    "source_status_state",
    "is_free",
    "requires_deposit",
    "requires_kyc",
}
REQUIRED_ALLOWLIST_FIELDS = {"title", "description", "source_url", "destination_url"}
SUPPORTED_ELIGIBILITY_SCOPES = {
    "explicit_nigeria",
    "nigeria_state_limited",
    "general_international",
    "unknown",
}
SUPPORTED_SOURCE_STATUS_STATES = {"open", "closed", "unknown"}
REVIEWABLE_STATES = {"queued", "draft_created", "draft_needs_review", "needs_re_review"}
TERMINAL_REVIEW_STATES = {"rejected", "duplicate", "stale", "expired"}
DECISION_STATES = {"rejected", "duplicate", "stale", "expired"}
CLOSED_SOURCE_STATUS_WORDS = {
    "closed",
    "closed_to_applications",
    "applications_closed",
    "call_closed",
    "cancelled",
    "canceled",
    "deadline_passed",
    "ended",
    "expired",
    "inactive",
    "not_accepting_applications",
    "not_open",
    "no_longer_accepting_applications",
    "registration_closed",
    "submissions_closed",
    "unavailable",
}
_SOURCE_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
_NUMERIC_IP_HOST_RE = re.compile(
    r"^(?:[0-9]+|0x[0-9a-f]+)(?:\.(?:[0-9]+|0x[0-9a-f]+))*$",
    re.IGNORECASE,
)
_LOCAL_HOST_SUFFIXES = (
    ".localhost",
    ".local",
    ".internal",
    ".test",
    ".lan",
    ".home.arpa",
    ".localdomain",
)


class IntakePolicyError(ValueError):
    """A staging or review action violates a fail-closed intake policy."""


@dataclass(frozen=True)
class FetchedOpportunityInput:
    """Allowlisted, normalized source fields; never a raw response payload."""

    source_key: str
    source_url: str
    destination_url: str
    title: str = ""
    description: str = ""
    source_record_id: str | None = None
    how_it_works: str | None = None
    requirements: str | None = None
    reward_info: str | None = None
    category_id: int | None = None
    eligibility_text: str | None = None
    eligibility_scope: str = "unknown"
    deadline_text: str | None = None
    deadline_timezone: str | None = None
    source_status: str | None = None
    source_status_state: str = "unknown"
    is_free: bool | None = None
    requires_deposit: bool | None = None
    requires_kyc: bool | None = None


def _aware_utc(value: datetime, label: str) -> datetime:
    if not isinstance(value, datetime):
        raise IntakePolicyError(f"{label} must be a datetime.")
    # SQLite drops timezone metadata for DateTime(timezone=True); this project
    # writes these values as UTC, so a naive value read back from SQLite is UTC.
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def validate_public_https_url(raw_value: str, label: str) -> str:
    """Validate an outbound HTTPS link without performing DNS or HTTP work."""
    if not isinstance(raw_value, str):
        raise IntakePolicyError(f"{label} must be text.")
    value = raw_value.strip()
    if not value or len(value) > 1000 or any(ord(char) < 32 for char in value):
        raise IntakePolicyError(f"{label} must be a valid HTTPS URL of 1,000 characters or fewer.")
    try:
        parsed = urlsplit(value)
        # Accessing .port raises ValueError on malformed or out-of-range ports.
        port = parsed.port
    except ValueError as exc:
        raise IntakePolicyError(f"{label} has a malformed host or port.") from exc
    host = (parsed.hostname or "").rstrip(".").lower()
    if (
        parsed.scheme.lower() != "https"
        or not host
        or parsed.username is not None
        or parsed.password is not None
        or not parsed.netloc
        or "\\" in parsed.netloc
    ):
        raise IntakePolicyError(f"{label} must be a public HTTPS URL without credentials.")
    if port is not None and not (1 <= port <= 65535):
        raise IntakePolicyError(f"{label} has an invalid port.")
    if host == "localhost" or host.endswith(_LOCAL_HOST_SUFFIXES):
        raise IntakePolicyError(f"{label} cannot point to a local or test host.")
    if "%" in host:
        raise IntakePolicyError(f"{label} cannot use percent-encoded hostnames.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None and not address.is_global:
        raise IntakePolicyError(f"{label} cannot point to a private or reserved IP address.")
    # WHATWG/browser URL parsers also accept legacy IPv4 spellings such as
    # 127.1, a single integer, octal, and 0x-prefixed hexadecimal. Reject hosts
    # made only of numeric address components rather than treating them as DNS.
    if address is None and _NUMERIC_IP_HOST_RE.fullmatch(host):
        raise IntakePolicyError(f"{label} cannot use a numeric or noncanonical IP host.")
    return value


def _clean_optional_text(value: str | None, label: str, limit: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise IntakePolicyError(f"{label} must be text.")
    clean = value.strip()
    if len(clean) > limit:
        raise IntakePolicyError(f"{label} must be {limit} characters or fewer.")
    if "\x00" in clean:
        raise IntakePolicyError(f"{label} contains an unsupported control character.")
    return clean or None


def _normalized_input(payload: FetchedOpportunityInput) -> dict[str, Any]:
    if not isinstance(payload.source_key, str) or not _SOURCE_KEY_RE.fullmatch(payload.source_key.strip()):
        raise IntakePolicyError("source_key must be a lowercase identifier using letters, digits, dot, underscore, or hyphen.")
    if not isinstance(payload.title, str) or not isinstance(payload.description, str):
        raise IntakePolicyError("title and description must be text.")
    if "\x00" in payload.title or "\x00" in payload.description:
        raise IntakePolicyError("title and description cannot contain NUL characters.")
    if not isinstance(payload.eligibility_scope, str):
        raise IntakePolicyError("eligibility_scope must be text.")
    if not isinstance(payload.source_status_state, str):
        raise IntakePolicyError("source_status_state must be text.")
    scope = (payload.eligibility_scope or "unknown").strip().lower()
    if scope not in SUPPORTED_ELIGIBILITY_SCOPES:
        raise IntakePolicyError("Unknown eligibility_scope; do not infer Nigerian eligibility.")
    source_state = (payload.source_status_state or "unknown").strip().lower()
    if source_state not in SUPPORTED_SOURCE_STATUS_STATES:
        raise IntakePolicyError("source_status_state must be open, closed, or unknown.")
    raw_source_status = _clean_optional_text(payload.source_status, "source_status", 40)
    normalized_raw_status = re.sub(r"[ -]+", "_", (raw_source_status or "").lower())
    if normalized_raw_status in CLOSED_SOURCE_STATUS_WORDS:
        source_state = "closed"

    clean = {
        "source_key": payload.source_key.strip(),
        "source_record_id": _clean_optional_text(payload.source_record_id, "source_record_id", 255),
        "title": payload.title.strip(),
        "description": payload.description.strip(),
        "how_it_works": _clean_optional_text(payload.how_it_works, "how_it_works", 20000),
        "requirements": _clean_optional_text(payload.requirements, "requirements", 20000),
        "reward_info": _clean_optional_text(payload.reward_info, "reward_info", 60),
        "category_id": payload.category_id,
        "source_url": validate_public_https_url(payload.source_url, "source_url"),
        "destination_url": validate_public_https_url(payload.destination_url, "destination_url"),
        "eligibility_text": _clean_optional_text(payload.eligibility_text, "eligibility_text", 20000),
        "eligibility_scope": scope,
        "deadline_text": _clean_optional_text(payload.deadline_text, "deadline_text", 120),
        "deadline_timezone": _clean_optional_text(payload.deadline_timezone, "deadline_timezone", 80),
        "source_status": raw_source_status,
        "source_status_state": source_state,
        "is_free": payload.is_free,
        "requires_deposit": payload.requires_deposit,
        "requires_kyc": payload.requires_kyc,
    }
    if len(clean["title"]) > 300:
        raise IntakePolicyError("title must be 300 characters or fewer.")
    if len(clean["description"]) > 50000:
        raise IntakePolicyError("description must be 50,000 characters or fewer.")
    if clean["category_id"] is not None and (
        isinstance(clean["category_id"], bool)
        or not isinstance(clean["category_id"], int)
        or clean["category_id"] <= 0
    ):
        raise IntakePolicyError("category_id must be a positive integer or omitted.")
    for bool_field in ("is_free", "requires_deposit", "requires_kyc"):
        if clean[bool_field] is not None and not isinstance(clean[bool_field], bool):
            raise IntakePolicyError(f"{bool_field} must be true, false, or omitted.")
    return clean


def _validate_source_permission(
    source: OpportunityIntakeSource,
    *,
    now: datetime,
) -> tuple[str, datetime, str, set[str]]:
    if not source.enabled:
        raise IntakePolicyError("This source is not enabled for intake.")
    source_key = (source.source_key or "").strip()
    source_name = (source.name or "").strip()
    permission_reference = (source.permission_reference or "").strip()
    if not source_key or not source_name or not permission_reference:
        raise IntakePolicyError("Source name, key, and written-permission reference are required.")
    if len(source_key) > 80 or len(source_name) > 200 or len(permission_reference) > 500:
        raise IntakePolicyError("Source permission metadata exceeds its allowed length.")
    if not source.terms_reviewed_at or not (source.terms_reviewed_by or "").strip():
        raise IntakePolicyError("A terms review date and reviewer are required before staging.")
    terms_reviewed_at = _aware_utc(source.terms_reviewed_at, "terms_reviewed_at")
    if terms_reviewed_at > now:
        raise IntakePolicyError("terms_reviewed_at cannot be in the future.")
    if len((source.terms_reviewed_by or "").strip()) > 100:
        raise IntakePolicyError("terms_reviewed_by must be 100 characters or fewer.")
    allowed_fields = source.allowed_fields or []
    if not isinstance(allowed_fields, list) or any(not isinstance(item, str) for item in allowed_fields):
        raise IntakePolicyError("The source field allowlist must be a list of field names.")
    allowlist = {item.strip() for item in allowed_fields if item.strip()}
    if not REQUIRED_ALLOWLIST_FIELDS.issubset(allowlist):
        raise IntakePolicyError("The source field allowlist must include title, description, source_url, and destination_url.")
    if not allowlist.issubset(SUPPORTED_SOURCE_FIELDS):
        raise IntakePolicyError("The source allowlist contains unsupported fields.")
    return source_name, terms_reviewed_at, permission_reference, allowlist


def _fingerprint(source_key: str, clean: dict[str, Any]) -> str:
    if clean["source_record_id"]:
        identity = f"id\0{clean['source_record_id']}"
    else:
        # Titles are mutable source content, not stable identity. When a stable
        # source ID is unavailable, use the normalized source/destination URL
        # pair so title-only edits update the same candidate for review.
        identity = "\0".join(
            [
                "fallback",
                clean["source_url"].casefold(),
                clean["destination_url"].casefold(),
            ]
        )
    return hashlib.sha256(f"{source_key}\0{identity}".encode("utf-8")).hexdigest()


def _content_hash(clean: dict[str, Any]) -> str:
    content = {key: value for key, value in clean.items() if key != "source_key"}
    canonical = json.dumps(content, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def candidate_audit_snapshot(
    candidate: OpportunityIntakeCandidate,
    *,
    previous_hash: str | None = None,
) -> str:
    parts = [
        f"Candidate ID: {candidate.id}",
        f"Source: {candidate.source_name} ({candidate.source_key})",
        f"Permission reference: {candidate.permission_reference}",
        f"Terms reviewed at: {candidate.terms_reviewed_at.isoformat() if candidate.terms_reviewed_at else 'unknown'}",
        f"Terms reviewed by: {candidate.terms_reviewed_by or 'unknown'}",
        f"Fingerprint: {candidate.fingerprint}",
        f"Content hash: {candidate.content_hash}",
        f"Source closed at: {candidate.source_closed_at.isoformat() if candidate.source_closed_at else 'never'}",
        f"Linked Opportunity ID: {candidate.linked_opportunity_id or 'none'}",
        f"Title: {candidate.title or '(missing)'}",
        f"Source URL: {candidate.source_url}",
        f"Destination URL: {candidate.destination_url}",
        f"Eligibility scope: {candidate.eligibility_scope}",
        f"Source status state: {candidate.source_status_state}",
    ]
    if previous_hash:
        parts.append(f"Previous content hash: {previous_hash}")
    return "\n".join(parts)


def _approved_listing_audit_snapshot(
    candidate: OpportunityIntakeCandidate,
    opportunity: Opportunity,
    checked_at: datetime,
) -> str:
    """Capture the exact publication decision without duplicating full text."""
    def text_digest(value: str | None) -> dict[str, int | str]:
        clean_value = value or ""
        return {
            "sha256": hashlib.sha256(clean_value.encode("utf-8")).hexdigest(),
            "length": len(clean_value),
        }

    def enum_value(value: Any) -> str:
        return str(value.value if hasattr(value, "value") else value)

    snapshot = {
        "candidate_snapshot": candidate_audit_snapshot(candidate),
        "source_checked_at": checked_at.isoformat(),
        "approved_opportunity": {
            "id": opportunity.id,
            "slug": opportunity.slug,
            "name": opportunity.name,
            "category_id": opportunity.category_id,
            "official_url": opportunity.official_url,
            "status": enum_value(opportunity.status),
            "verification_status": enum_value(opportunity.verification_status),
            "is_free": opportunity.is_free,
            "requires_deposit": opportunity.requires_deposit,
            "requires_kyc": opportunity.requires_kyc,
            "description": text_digest(opportunity.description),
            "how_it_works": text_digest(opportunity.how_it_works),
            "requirements": text_digest(opportunity.requirements),
            "reward_info": text_digest(opportunity.reward_info),
        },
    }
    return json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _requirements_for_opportunity(clean: dict[str, Any]) -> str | None:
    parts = [clean["requirements"]] if clean["requirements"] else []
    if clean["eligibility_text"]:
        parts.append(f"Source-stated eligibility: {clean['eligibility_text']}")
    if clean["deadline_text"]:
        deadline = clean["deadline_text"]
        if clean["deadline_timezone"]:
            deadline += f" ({clean['deadline_timezone']})"
        parts.append(f"Source-stated deadline: {deadline}")
    return "\n\n".join(parts) or None


def _new_slug(session: AsyncSession, title: str, fingerprint: str) -> str:
    # The deterministic suffix avoids a global listing collision without making
    # a public link from the source text alone.
    base = (slugify(title) or "opportunity")[:64].strip("-") or "opportunity"
    return f"{base}-{fingerprint[:10]}"


async def _create_linked_opportunity(
    session: AsyncSession,
    *,
    candidate: OpportunityIntakeCandidate,
    title: str,
    description: str,
    how_it_works: str | None,
    requirements: str | None,
    reward_info: str | None,
    category_id: int | None,
    is_free: bool | None,
    requires_deposit: bool | None,
    requires_kyc: bool | None,
    now: datetime,
) -> Opportunity:
    if category_id is not None and await session.get(Category, category_id) is None:
        raise IntakePolicyError("The selected category does not exist.")
    slug = _new_slug(session, title, candidate.fingerprint)
    existing_slug = (
        await session.execute(select(Opportunity.id).where(Opportunity.slug == slug).limit(1))
    ).scalar_one_or_none()
    if existing_slug is not None:
        suffix = 2
        while True:
            alternate_slug = f"{slug[:68]}-{suffix}"
            existing_slug = (
                await session.execute(
                    select(Opportunity.id).where(Opportunity.slug == alternate_slug).limit(1)
                )
            ).scalar_one_or_none()
            if existing_slug is None:
                slug = alternate_slug
                break
            suffix += 1

    opportunity = Opportunity(
        name=title.strip(),
        slug=slug,
        description=description.strip(),
        official_url=candidate.destination_url,
        how_it_works=(how_it_works or "").strip() or None,
        requirements=(requirements or "").strip() or None,
        reward_info=(reward_info or "").strip() or None,
        category_id=category_id,
        status=OpportunityStatus.NEEDS_VERIFICATION,
        verification_status=VerificationStatus.UNVERIFIED,
        verified_at=None,
        is_free=bool(is_free) if is_free is not None else False,
        requires_deposit=bool(requires_deposit) if requires_deposit is not None else False,
        requires_kyc=requires_kyc,
        date_discovered=candidate.first_seen_at,
        last_checked_at=None,
        created_at=now,
        updated_at=now,
    )
    session.add(opportunity)
    await session.flush()
    candidate.linked_opportunity_id = opportunity.id
    candidate.status = "draft_created"
    candidate.updated_at = now
    session.add(candidate)
    session.add(
        Source(
            opportunity_id=opportunity.id,
            source_type=SourceType.OFFICIAL,
            url=candidate.source_url,
            title=candidate.source_name,
            notes=None,
            is_verified=False,
            last_checked_at=candidate.last_checked_at,
            created_at=now,
        )
    )
    return opportunity


async def stage_fetched_candidate(
    session: AsyncSession,
    payload: FetchedOpportunityInput,
    *,
    now: datetime | None = None,
) -> OpportunityIntakeCandidate:
    """Stage one normalized fixture/source record; never commits or publishes.

    The caller owns the transaction. This API refuses work unless the global
    queue switch and a matching source-level written-permission record are both
    enabled. It intentionally has no HTTP client, scheduler, or source adapter.
    """
    if not settings.generic_intake_queue_enabled:
        raise IntakePolicyError("Generic intake staging is disabled by the global feature gate.")
    current_time = _aware_utc(now or utcnow(), "now")
    clean = _normalized_input(payload)
    source = (
        await session.execute(
            select(OpportunityIntakeSource)
            .where(OpportunityIntakeSource.source_key == clean["source_key"])
            .with_for_update()
        )
    ).scalars().first()
    if source is None:
        raise IntakePolicyError("No permission record exists for this source.")
    source_name, terms_reviewed_at, permission_reference, allowed_fields = _validate_source_permission(
        source, now=current_time
    )
    supplied_fields = {
        field_name
        for field_name, value in clean.items()
        if (
            field_name != "source_key"
            and value is not None
            and value != ""
            and not (field_name in {"eligibility_scope", "source_status_state"} and value == "unknown")
        )
    }
    if not supplied_fields.issubset(allowed_fields):
        denied = ", ".join(sorted(supplied_fields - allowed_fields))
        raise IntakePolicyError(f"The source permission allowlist does not include: {denied}.")
    if clean["category_id"] is not None and await session.get(Category, clean["category_id"]) is None:
        raise IntakePolicyError("The proposed category does not exist.")

    fingerprint = _fingerprint(clean["source_key"], clean)
    content_hash = _content_hash(clean)
    candidate = (
        await session.execute(
            select(OpportunityIntakeCandidate)
            .where(
                OpportunityIntakeCandidate.source_id == source.id,
                OpportunityIntakeCandidate.fingerprint == fingerprint,
            )
            .with_for_update()
        )
    ).scalars().first()
    if candidate is not None:
        if candidate.status in TERMINAL_REVIEW_STATES:
            # A new fetch never reverses a human terminal decision.
            candidate.last_checked_at = current_time
            candidate.updated_at = current_time
            session.add(candidate)
            return candidate
        if candidate.content_hash == content_hash:
            previous_status = candidate.status
            previous_permission_snapshot = {
                "source_name": candidate.source_name,
                "permission_reference": candidate.permission_reference,
                "terms_reviewed_at": (
                    candidate.terms_reviewed_at.isoformat()
                    if candidate.terms_reviewed_at else None
                ),
                "terms_reviewed_by": candidate.terms_reviewed_by,
            }
            permission_snapshot_changed = (
                candidate.source_name != source_name
                or candidate.permission_reference != permission_reference
                or _aware_utc(candidate.terms_reviewed_at, "candidate terms_reviewed_at")
                != terms_reviewed_at
                or candidate.terms_reviewed_by != (source.terms_reviewed_by or "").strip()
            )
            needs_closure_hold = (
                clean["source_status_state"] == "closed"
                and candidate.source_closed_at is None
            )
            if permission_snapshot_changed or needs_closure_hold:
                candidate.source_name = source_name
                candidate.permission_reference = permission_reference
                candidate.terms_reviewed_at = terms_reviewed_at
                candidate.terms_reviewed_by = (source.terms_reviewed_by or "").strip()
                if needs_closure_hold:
                    candidate.source_closed_at = current_time
                if (
                    candidate.public_approved_at is not None
                    or previous_status in {"listed", "needs_re_review"}
                ):
                    candidate.status = "needs_re_review"
                elif candidate.linked_opportunity_id is not None:
                    candidate.status = "draft_needs_review"
                else:
                    candidate.status = "queued"
                candidate.last_checked_at = current_time
                candidate.updated_at = current_time
                session.add(candidate)
                if permission_snapshot_changed:
                    snapshot = json.dumps(
                        {
                            "candidate_snapshot": candidate_audit_snapshot(candidate),
                            "previous_source_permission": previous_permission_snapshot,
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                    )
                    reason = "source_permission_snapshot_changed_requires_human_review"
                else:
                    snapshot = candidate_audit_snapshot(candidate)
                    reason = "source_marked_closed_requires_withdrawal"
                append_moderation_audit_event(
                    session,
                    subject_type=ModerationSubjectType.OPPORTUNITY_INTAKE_CANDIDATE,
                    subject_id=candidate.id,
                    previous_status=previous_status,
                    new_status=candidate.status,
                    actor=f"intake:{clean['source_key']}",
                    reason=reason,
                    subject_text_snapshot=snapshot,
                    require_reason=False,
                )
            else:
                candidate.last_checked_at = current_time
                candidate.updated_at = current_time
                session.add(candidate)
            return candidate

        previous_hash = candidate.content_hash
        previous_status = candidate.status
        for field_name, value in clean.items():
            if field_name != "source_key":
                setattr(candidate, field_name, value)
        candidate.source_name = source_name
        candidate.permission_reference = permission_reference
        candidate.terms_reviewed_at = terms_reviewed_at
        candidate.terms_reviewed_by = (source.terms_reviewed_by or "").strip()
        if clean["source_status_state"] == "closed" and candidate.source_closed_at is None:
            candidate.source_closed_at = current_time
        candidate.content_hash = content_hash
        candidate.last_checked_at = current_time
        candidate.updated_at = current_time
        if candidate.public_approved_at is not None or previous_status in {"listed", "needs_re_review"}:
            candidate.status = "needs_re_review"
        elif candidate.linked_opportunity_id is not None:
            candidate.status = "draft_needs_review"
        else:
            candidate.status = "queued"
        session.add(candidate)
        append_moderation_audit_event(
            session,
            subject_type=ModerationSubjectType.OPPORTUNITY_INTAKE_CANDIDATE,
            subject_id=candidate.id,
            previous_status=previous_status,
            new_status=candidate.status,
            actor=f"intake:{clean['source_key']}",
            reason="source_content_changed_requires_human_review",
            subject_text_snapshot=candidate_audit_snapshot(candidate, previous_hash=previous_hash),
            require_reason=False,
        )
        return candidate

    candidate = OpportunityIntakeCandidate(
        source_id=source.id,
        source_key=clean["source_key"],
        source_name=source_name,
        permission_reference=permission_reference,
        terms_reviewed_at=terms_reviewed_at,
        terms_reviewed_by=(source.terms_reviewed_by or "").strip(),
        source_record_id=clean["source_record_id"],
        fingerprint=fingerprint,
        content_hash=content_hash,
        title=clean["title"],
        description=clean["description"],
        how_it_works=clean["how_it_works"],
        requirements=clean["requirements"],
        reward_info=clean["reward_info"],
        category_id=clean["category_id"],
        source_url=clean["source_url"],
        destination_url=clean["destination_url"],
        eligibility_text=clean["eligibility_text"],
        eligibility_scope=clean["eligibility_scope"],
        deadline_text=clean["deadline_text"],
        deadline_timezone=clean["deadline_timezone"],
        source_status=clean["source_status"],
        source_status_state=clean["source_status_state"],
        source_closed_at=current_time if clean["source_status_state"] == "closed" else None,
        is_free=clean["is_free"],
        requires_deposit=clean["requires_deposit"],
        requires_kyc=clean["requires_kyc"],
        status="queued",
        first_seen_at=current_time,
        last_checked_at=current_time,
        created_at=current_time,
        updated_at=current_time,
    )
    session.add(candidate)
    await session.flush()

    # Invalid/missing source title or description remains in the private queue
    # without an Opportunity, ready for a human to supply the minimum draft data.
    if candidate.title and candidate.description:
        await _create_linked_opportunity(
            session,
            candidate=candidate,
            title=candidate.title,
            description=candidate.description,
            how_it_works=candidate.how_it_works,
            requirements=_requirements_for_opportunity(clean),
            reward_info=candidate.reward_info,
            category_id=candidate.category_id,
            is_free=candidate.is_free,
            requires_deposit=candidate.requires_deposit,
            requires_kyc=candidate.requires_kyc,
            now=current_time,
        )
    else:
        candidate.status = "queued"
        session.add(candidate)

    append_moderation_audit_event(
        session,
        subject_type=ModerationSubjectType.OPPORTUNITY_INTAKE_CANDIDATE,
        subject_id=candidate.id,
        previous_status=None,
        new_status=candidate.status,
        actor=f"intake:{clean['source_key']}",
        reason="normalized_source_record_staged",
        subject_text_snapshot=candidate_audit_snapshot(candidate),
        require_reason=False,
    )
    return candidate


async def create_linked_draft_from_queue(
    session: AsyncSession,
    candidate: OpportunityIntakeCandidate,
    *,
    admin: AdminUser,
    title: str,
    description: str,
    category_id: int | None,
    now: datetime | None = None,
) -> Opportunity:
    """Create the missing private draft after an admin supplies minimum fields."""
    if not settings.generic_intake_queue_enabled:
        raise IntakePolicyError("Generic intake review is disabled.")
    if candidate.status != "queued" or candidate.linked_opportunity_id is not None:
        raise IntakePolicyError("This candidate is no longer waiting for a draft.")
    clean_title = (title or "").strip()
    clean_description = (description or "").strip()
    if not clean_title or len(clean_title) > 300:
        raise IntakePolicyError("A title of 1–300 characters is required.")
    if not clean_description or len(clean_description) > 50000:
        raise IntakePolicyError("A description of 1–50,000 characters is required.")
    source = await session.get(OpportunityIntakeSource, candidate.source_id)
    if source is None:
        raise IntakePolicyError("The source permission record no longer exists.")
    _, terms_reviewed_at, permission_reference, _ = _validate_source_permission(
        source, now=_aware_utc(now or utcnow(), "now")
    )
    if (
        candidate.permission_reference != permission_reference
        or _aware_utc(candidate.terms_reviewed_at, "candidate terms_reviewed_at")
        != terms_reviewed_at
        or candidate.terms_reviewed_by != (source.terms_reviewed_by or "").strip()
    ):
        raise IntakePolicyError("Source permission changed after staging; re-stage under the current permission record.")
    if category_id is not None and await session.get(Category, category_id) is None:
        raise IntakePolicyError("The selected category does not exist.")

    current_time = _aware_utc(now or utcnow(), "now")
    opportunity = await _create_linked_opportunity(
        session,
        candidate=candidate,
        title=clean_title,
        description=clean_description,
        how_it_works=candidate.how_it_works,
        requirements=_requirements_for_opportunity(
            {
                "requirements": candidate.requirements,
                "eligibility_text": candidate.eligibility_text,
                "deadline_text": candidate.deadline_text,
                "deadline_timezone": candidate.deadline_timezone,
            }
        ),
        reward_info=candidate.reward_info,
        category_id=category_id,
        is_free=candidate.is_free,
        requires_deposit=candidate.requires_deposit,
        requires_kyc=candidate.requires_kyc,
        now=current_time,
    )
    candidate.reviewed_by = admin.username
    candidate.reviewed_at = current_time
    candidate.review_reason_code = "admin_created_private_draft"
    candidate.review_reason = "Admin supplied minimum draft fields; publication remains pending."
    session.add(candidate)
    append_moderation_audit_event(
        session,
        subject_type=ModerationSubjectType.OPPORTUNITY_INTAKE_CANDIDATE,
        subject_id=candidate.id,
        previous_status="queued",
        new_status="draft_created",
        actor=f"admin:{admin.username}",
        reason="admin_created_private_draft_after_review",
        subject_text_snapshot=candidate_audit_snapshot(candidate),
        require_reason=False,
    )
    return opportunity


def parse_review_date(raw_date: str, *, today: date | None = None) -> datetime:
    """Store a date-only human check at noon UTC, matching existing admin provenance."""
    try:
        parsed_date = datetime.strptime((raw_date or "").strip(), "%Y-%m-%d").date()
    except ValueError as exc:
        raise IntakePolicyError("Enter a valid official-source last-checked date.") from exc
    if parsed_date > (today or utcnow().date()):
        raise IntakePolicyError("The source check date cannot be in the future.")
    return datetime(parsed_date.year, parsed_date.month, parsed_date.day, 12, tzinfo=timezone.utc)


async def approve_candidate_for_listing(
    session: AsyncSession,
    candidate: OpportunityIntakeCandidate,
    *,
    admin: AdminUser,
    checked_at: datetime,
    confirm_source_current: bool,
    confirm_draft_reviewed: bool,
    now: datetime | None = None,
    category_id: int | None = None,
    how_it_works: str | None = None,
    requirements: str | None = None,
) -> Opportunity:
    """Explicit, audited admin publication; never sets legitimacy verification.

    ``category_id`` is the admin's choice from the approval form. Supplying it
    here means the category is set inside the same locked transaction as the
    approval, instead of a separate detour through the draft editor.
    """
    if not settings.generic_intake_queue_enabled:
        raise IntakePolicyError("Generic intake review is disabled.")
    if confirm_source_current is not True or confirm_draft_reviewed is not True:
        raise IntakePolicyError("Explicit source-current and linked-draft confirmations are required.")
    if candidate.status not in REVIEWABLE_STATES:
        raise IntakePolicyError("This candidate is not in a reviewable state.")
    if candidate.linked_opportunity_id is None:
        raise IntakePolicyError("Create a linked private draft before approval.")
    if candidate.source_status_state == "closed":
        raise IntakePolicyError("The candidate is marked closed/expired at source; do not list it.")
    checked_at = _aware_utc(checked_at, "checked_at")
    current_time = _aware_utc(now or utcnow(), "now")
    if checked_at.date() > current_time.date():
        raise IntakePolicyError("The source check date cannot be in the future.")

    source_permission = await session.get(
        OpportunityIntakeSource, candidate.source_id, with_for_update=True
    )
    if source_permission is None:
        raise IntakePolicyError("The source permission record no longer exists.")
    _, terms_reviewed_at, permission_reference, _ = _validate_source_permission(
        source_permission, now=current_time
    )
    if (
        candidate.permission_reference != permission_reference
        or _aware_utc(candidate.terms_reviewed_at, "candidate terms_reviewed_at")
        != terms_reviewed_at
        or candidate.terms_reviewed_by != (source_permission.terms_reviewed_by or "").strip()
    ):
        raise IntakePolicyError("Source permission changed after staging; re-stage under the current permission record.")

    opportunity = await session.get(
        Opportunity, candidate.linked_opportunity_id, with_for_update=True
    )
    if opportunity is None:
        raise IntakePolicyError("The linked draft no longer exists.")
    validate_public_https_url(candidate.source_url, "source_url")
    validate_public_https_url(candidate.destination_url, "destination_url")
    if (opportunity.official_url or "").strip() != candidate.destination_url:
        raise IntakePolicyError("The linked draft destination differs from the candidate; reconcile it before approval.")
    if not opportunity.name.strip() or not opportunity.description.strip():
        raise IntakePolicyError("The linked draft needs a title and description before approval.")
    if category_id is not None:
        if await session.get(Category, category_id) is None:
            raise IntakePolicyError("The selected category does not exist.")
        opportunity.category_id = category_id
    if how_it_works is None:
        # The source does not supply this field for most jobs. Fall back to
        # the staged candidate's own value rather than leaving the public
        # page with an empty section the reader has to interpret.
        how_it_works = (candidate.how_it_works or "").strip() or None
    if how_it_works is not None:
        cleaned_how_it_works = how_it_works.strip()
        if len(cleaned_how_it_works) > 20000:
            raise IntakePolicyError("How it works must be 20,000 characters or fewer.")
        opportunity.how_it_works = cleaned_how_it_works or None
    if requirements is None and candidate.requirements:
        # Same reasoning as how_it_works: the source's own words beat a
        # section that reads as unfinished.
        requirements = candidate.requirements
    if requirements is not None:
        cleaned_requirements = requirements.strip()
        if len(cleaned_requirements) > 20000:
            raise IntakePolicyError("Requirements must be 20,000 characters or fewer.")
        opportunity.requirements = cleaned_requirements or None
    if opportunity.category_id is None:
        raise IntakePolicyError("Choose a category for the linked draft before approval.")
    if await session.get(Category, opportunity.category_id) is None:
        raise IntakePolicyError("The linked draft category no longer exists.")

    official_source = (
        await session.execute(
            select(Source)
            .where(
                Source.opportunity_id == opportunity.id,
                Source.source_type == SourceType.OFFICIAL,
            )
            .order_by(Source.id.asc())
            .with_for_update()
        )
    ).scalars().first()
    if official_source is None:
        official_source = Source(
            opportunity_id=opportunity.id,
            source_type=SourceType.OFFICIAL,
            url=candidate.source_url,
            title=candidate.source_name,
            is_verified=True,
            last_checked_at=checked_at,
            created_at=current_time,
        )
    else:
        official_source.url = candidate.source_url
        official_source.title = candidate.source_name
        official_source.is_verified = True
        official_source.last_checked_at = checked_at
    session.add(official_source)

    previous_status = candidate.status
    candidate.status = "listed"
    candidate.public_approved_at = current_time
    candidate.approved_content_hash = candidate.content_hash
    candidate.approved_destination_url = opportunity.official_url
    candidate.source_status_state = "open"
    # A previous source closure holds the listing out of public routes until
    # this explicit re-approval; a fresh source check now clears that hold.
    candidate.source_closed_at = None
    candidate.reviewed_at = current_time
    candidate.reviewed_by = admin.username
    candidate.review_reason_code = "admin_explicitly_approved_for_listing"
    candidate.review_reason = "Current permitted official source was rechecked; listing explicitly approved."
    candidate.updated_at = current_time

    opportunity.status = OpportunityStatus.ACTIVE
    opportunity.verification_status = VerificationStatus.UNVERIFIED
    opportunity.verified_at = None
    opportunity.last_checked_at = checked_at
    opportunity.updated_at = current_time
    session.add_all([candidate, opportunity])

    append_moderation_audit_event(
        session,
        subject_type=ModerationSubjectType.OPPORTUNITY_INTAKE_CANDIDATE,
        subject_id=candidate.id,
        previous_status=previous_status,
        new_status="listed",
        actor=f"admin:{admin.username}",
        reason="admin_explicitly_approved_after_current_source_review",
        subject_text_snapshot=_approved_listing_audit_snapshot(
            candidate, opportunity, checked_at
        ),
        require_reason=False,
    )
    return opportunity


async def record_candidate_outcome(
    session: AsyncSession,
    candidate: OpportunityIntakeCandidate,
    *,
    admin: AdminUser,
    decision: str,
    reason: str,
    duplicate_of_candidate_id: int | None = None,
    now: datetime | None = None,
) -> None:
    """Record a reasoned terminal admin decision in the same transaction."""
    if not settings.generic_intake_queue_enabled:
        raise IntakePolicyError("Generic intake review is disabled.")
    decision = (decision or "").strip().lower()
    if decision not in DECISION_STATES:
        raise IntakePolicyError("Choose rejected, duplicate, stale, or expired.")
    if candidate.status not in REVIEWABLE_STATES:
        raise IntakePolicyError("This candidate is no longer awaiting review.")
    clean_reason = (reason or "").strip()
    if not clean_reason or len(clean_reason) > 2000:
        raise IntakePolicyError("A reason of 1–2,000 characters is required.")
    if decision == "duplicate":
        if duplicate_of_candidate_id is None:
            raise IntakePolicyError("Select the existing candidate/listing this item duplicates.")
        if duplicate_of_candidate_id == candidate.id:
            raise IntakePolicyError("A candidate cannot be a duplicate of itself.")
        duplicate = await session.get(OpportunityIntakeCandidate, duplicate_of_candidate_id)
        if duplicate is None:
            raise IntakePolicyError("The duplicate target does not exist.")
        candidate.duplicate_of_candidate_id = duplicate.id
    elif duplicate_of_candidate_id is not None:
        raise IntakePolicyError("A duplicate target is only valid for the duplicate decision.")

    current_time = _aware_utc(now or utcnow(), "now")
    previous_status = candidate.status
    candidate.status = decision
    candidate.reviewed_at = current_time
    candidate.reviewed_by = admin.username
    candidate.review_reason_code = f"admin_marked_{decision}"
    candidate.review_reason = clean_reason
    candidate.updated_at = current_time
    session.add(candidate)

    if candidate.public_approved_at is not None and candidate.linked_opportunity_id is not None:
        opportunity = await session.get(Opportunity, candidate.linked_opportunity_id)
        if opportunity is not None:
            opportunity.status = OpportunityStatus.CLOSED
            opportunity.updated_at = current_time
            session.add(opportunity)

    append_moderation_audit_event(
        session,
        subject_type=ModerationSubjectType.OPPORTUNITY_INTAKE_CANDIDATE,
        subject_id=candidate.id,
        previous_status=previous_status,
        new_status=decision,
        actor=f"admin:{admin.username}",
        reason=clean_reason,
        subject_text_snapshot=candidate_audit_snapshot(candidate),
        require_reason=True,
    )
