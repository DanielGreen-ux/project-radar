"""Shared, explicit retention predicates for discovery preview and cleanup.

These helpers describe eligibility only. Tests may SELECT matching row IDs and
counts, but must never execute the cleanup action or DELETE statements.
"""
from datetime import datetime, timedelta

from sqlalchemy import or_

from app.models.opportunity_discovery import (
    OpportunityDiscoveryCandidate,
    OpportunityDiscoveryCandidateEvent,
    OpportunityDiscoveryRun,
    OpportunityDiscoverySeenKey,
)


ACTIVE_RUN_STATUSES = ("queued", "running")


def pending_candidate_30d_filters(source_id: int, now: datetime) -> tuple:
    return (
        OpportunityDiscoveryCandidate.source_id == source_id,
        OpportunityDiscoveryCandidate.status == "pending",
        OpportunityDiscoveryCandidate.first_seen_at < now - timedelta(days=30),
    )


def archived_candidate_12m_filters(source_id: int, now: datetime) -> tuple:
    return (
        OpportunityDiscoveryCandidate.source_id == source_id,
        OpportunityDiscoveryCandidate.status.in_(("rejected", "archived")),
        OpportunityDiscoveryCandidate.first_seen_at < now - timedelta(days=365),
    )


def candidate_12m_purge_preview_filters(source_id: int, now: datetime) -> tuple:
    """Preview rows purged after applying 30-day pending scrubbing first."""
    return (
        OpportunityDiscoveryCandidate.source_id == source_id,
        OpportunityDiscoveryCandidate.first_seen_at < now - timedelta(days=365),
        or_(
            OpportunityDiscoveryCandidate.status.in_(("rejected", "archived")),
            OpportunityDiscoveryCandidate.status == "pending",
        ),
    )


def seen_key_12m_filters(source_id: int, now: datetime) -> tuple:
    return (
        OpportunityDiscoverySeenKey.source_id == source_id,
        OpportunityDiscoverySeenKey.first_seen_at < now - timedelta(days=365),
    )


def terminal_run_60d_filters(source_id: int, now: datetime) -> tuple:
    return (
        OpportunityDiscoveryRun.source_id == source_id,
        OpportunityDiscoveryRun.status.notin_(ACTIVE_RUN_STATUSES),
        OpportunityDiscoveryRun.finished_at.is_not(None),
        OpportunityDiscoveryRun.finished_at < now - timedelta(days=60),
    )


def terminal_run_missing_finish_filters(source_id: int) -> tuple:
    return (
        OpportunityDiscoveryRun.source_id == source_id,
        OpportunityDiscoveryRun.status.notin_(ACTIVE_RUN_STATUSES),
        OpportunityDiscoveryRun.finished_at.is_(None),
    )


def machine_event_12m_filters(now: datetime) -> tuple:
    return (
        OpportunityDiscoveryCandidateEvent.created_at < now - timedelta(days=365),
    )


__all__ = [
    "pending_candidate_30d_filters",
    "archived_candidate_12m_filters",
    "candidate_12m_purge_preview_filters",
    "seen_key_12m_filters",
    "terminal_run_60d_filters",
    "terminal_run_missing_finish_filters",
    "machine_event_12m_filters",
]
