"""Public-listing gates for opportunities created from discovery candidates."""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminUser, Opportunity, OpportunityStatus
from app.models.opportunity_discovery import (
    OpportunityDiscoveryCandidate,
    OpportunityDiscoveryCandidateEvent,
)
from app.models.types import utcnow
from app.services.discovery.review import append_candidate_review_event


async def candidate_for_opportunity(
    session: AsyncSession,
    opportunity_id: int,
) -> OpportunityDiscoveryCandidate | None:
    return (
        await session.execute(
            select(OpportunityDiscoveryCandidate)
            .where(OpportunityDiscoveryCandidate.linked_opportunity_id == opportunity_id)
            .order_by(OpportunityDiscoveryCandidate.id.desc())
            .limit(1)
            .with_for_update()
        )
    ).scalars().first()


def _listing_matches_candidate(
    opportunity: Opportunity,
    candidate: OpportunityDiscoveryCandidate,
) -> bool:
    return bool(
        (opportunity.official_url or "") == candidate.source_url
        and candidate.destination_url == candidate.source_url
        and candidate.destination_host == "www.grants.gov"
        and candidate.effective_host == "www.grants.gov"
    )


def require_candidate_publication_ready(
    opportunity: Opportunity,
    candidate: OpportunityDiscoveryCandidate,
) -> None:
    if (candidate.source_status or "").strip().lower() != "posted":
        raise ValueError("This Grants.gov opportunity is no longer confirmed as posted. Keep it unpublished until the source status is reviewed.")
    if candidate.status == "draft_needs_review":
        raise ValueError("This private draft changed at the source. Review the current record before publication.")
    if candidate.status == "needs_re_review":
        raise ValueError("This Grants.gov item changed since review. Re-review it before making the listing active.")
    if candidate.status in {"rejected", "archived"}:
        raise ValueError("This discovery candidate is closed. It cannot be published from the old candidate record.")
    if candidate.status not in {"draft_created", "listed"}:
        raise ValueError("Create and review an unlisted draft before publishing this candidate.")
    if not _listing_matches_candidate(opportunity, candidate):
        raise ValueError("The outbound URL must remain the Grants.gov source link for this pilot.")
    if candidate.status == "listed" and candidate.approved_content_hash != candidate.content_hash:
        raise ValueError("The source content hash changed. Re-review before publishing.")


def record_human_publication(
    session: AsyncSession,
    opportunity: Opportunity,
    candidate: OpportunityDiscoveryCandidate,
    admin: AdminUser,
) -> None:
    previous_status = candidate.status
    previous_hash = candidate.approved_content_hash
    if previous_status == "listed":
        return
    candidate.approved_content_hash = candidate.content_hash
    candidate.approved_destination_url = candidate.destination_url
    candidate.approved_destination_host = candidate.destination_host
    candidate.approved_effective_host = candidate.effective_host
    append_candidate_review_event(
        session,
        candidate,
        previous_status=previous_status,
        new_status="listed",
        actor=f"admin:{admin.username}",
        reason_code="admin_explicitly_activated_listing",
    )
    session.add(
        OpportunityDiscoveryCandidateEvent(
            candidate_id=candidate.id,
            run_id=candidate.last_run_id,
            event_type="human_listing_activation",
            previous_status=previous_status,
            new_status="listed",
            previous_hash=previous_hash,
            new_hash=candidate.content_hash,
            created_at=utcnow(),
        )
    )
    session.add(opportunity)
