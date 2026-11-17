"""Shared SQL visibility gate for public Opportunity routes.

An Opportunity linked to generic intake is private until its candidate has a
recorded admin approval. The existing Grants.gov pilot remains separately
source-gated; this helper applies both predicates so public routes cannot forget
the generic boundary.
"""
from sqlalchemy import and_, exists, not_, or_, select
from sqlalchemy.orm import aliased

from app.models.opportunity import Opportunity
from app.models.opportunity_discovery import OpportunityDiscoveryCandidate
from app.models.opportunity_intake_candidate import OpportunityIntakeCandidate


_GENERIC_PUBLIC_STATES = ("listed", "needs_re_review")
_DISCOVERY_PUBLIC_STATES = ("listed", "needs_re_review")


def _correlation_table(opportunity_id):
    entity = getattr(opportunity_id, "class_", None)
    if entity is not None:
        return entity.__table__
    column = opportunity_id.__clause_element__()
    return column.table


def public_opportunity_clause(opportunity_id):
    """Return a SQL predicate usable with Opportunity.id or a report's FK.

    `needs_re_review` remains public only when a prior explicit approval exists
    and the public Opportunity still points at that previously approved
    destination. A changed source record never silently overwrites the listing;
    an administrator may keep the old destination or explicitly review a new
    one. A source explicitly marked closed is hidden immediately and held
    withdrawn until a later explicit admin approval, even if a fetch says open.
    """
    outer_table = _correlation_table(opportunity_id)
    linked_opportunity = aliased(Opportunity)
    current_destination = (
        select(linked_opportunity.official_url)
        .where(linked_opportunity.id == opportunity_id)
        .correlate(outer_table)
        .scalar_subquery()
    )
    hidden_generic_intake = exists(
        select(1)
        .select_from(OpportunityIntakeCandidate)
        .where(OpportunityIntakeCandidate.linked_opportunity_id == opportunity_id)
        .where(
            or_(
                OpportunityIntakeCandidate.public_approved_at.is_(None),
                OpportunityIntakeCandidate.status.notin_(_GENERIC_PUBLIC_STATES),
                OpportunityIntakeCandidate.source_status_state == "closed",
                OpportunityIntakeCandidate.source_closed_at.is_not(None),
                OpportunityIntakeCandidate.approved_destination_url.is_(None),
                OpportunityIntakeCandidate.approved_destination_url != current_destination,
            )
        )
        .correlate(outer_table)
    )
    hidden_discovery = exists(
        select(1)
        .select_from(OpportunityDiscoveryCandidate)
        .where(OpportunityDiscoveryCandidate.linked_opportunity_id == opportunity_id)
        .where(OpportunityDiscoveryCandidate.status.notin_(_DISCOVERY_PUBLIC_STATES))
        .correlate(outer_table)
    )
    return and_(not_(hidden_generic_intake), not_(hidden_discovery))
