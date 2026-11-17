"""Human decision helpers for discovery candidates."""
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import ModerationSubjectType
from app.models.moderation_audit_event import ModerationAuditEvent
from app.models.opportunity_discovery import OpportunityDiscoveryCandidate
from app.services.moderation_audit import append_moderation_audit_event
from app.models.types import utcnow


def candidate_audit_snapshot(candidate: OpportunityDiscoveryCandidate) -> str:
    """A minimized audit snapshot: IDs/hashes only, never source text or contacts."""
    return (
        f"Discovery candidate ID: {candidate.id}\n"
        f"Source: Grants.gov\n"
        f"Fingerprint: {candidate.fingerprint}\n"
        f"Content hash: {candidate.content_hash}\n"
        f"Linked opportunity ID: {candidate.linked_opportunity_id or 'none'}"
    )


def append_candidate_review_event(
    session: AsyncSession,
    candidate: OpportunityDiscoveryCandidate,
    *,
    previous_status: str | None,
    new_status: str,
    actor: str,
    reason_code: str,
    require_reason: bool = False,
) -> ModerationAuditEvent:
    if candidate.id is None:
        raise ValueError("A discovery candidate must be persisted before audit.")
    event = append_moderation_audit_event(
        session,
        subject_type=ModerationSubjectType.OPPORTUNITY_DISCOVERY_CANDIDATE,
        subject_id=candidate.id,
        previous_status=previous_status,
        new_status=new_status,
        actor=actor,
        reason=reason_code,
        subject_text_snapshot=candidate_audit_snapshot(candidate),
        require_reason=require_reason,
    )
    # Status changes and audit rows share the same transaction.
    candidate.status = new_status
    candidate.reviewed_by = actor.removeprefix("admin:")
    candidate.reviewed_at = event.created_at or utcnow()
    candidate.review_reason_code = reason_code
    session.add(candidate)
    return event
