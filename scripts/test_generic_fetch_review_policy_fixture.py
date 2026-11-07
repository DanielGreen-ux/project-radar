"""Fixture-only contract test for the proposed generic fetch-to-review workflow.

This is a reference model, not an integrated application queue. It deliberately
uses only the Python standard library and synthetic values: no database, HTTP,
source access, credentials, or scanner is used.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum


class State(str, Enum):
    QUEUED = "queued"
    DRAFT_CREATED = "draft_created"
    APPROVED = "approved"
    REJECTED = "rejected"
    DUPLICATE = "duplicate"
    STALE = "stale"
    EXPIRED = "expired"


@dataclass
class Candidate:
    state: State = State.QUEUED
    public_visible: bool = False
    verification_status: str = "unverified"
    reviewer: str | None = None
    reviewed_at: datetime | None = None
    decision_reason: str | None = None


def create_candidate_from_fixture() -> Candidate:
    """Model the output after a permitted fetch; the fixture performs no fetch."""
    return Candidate()


def time_based_publish(candidate: Candidate, elapsed: timedelta) -> None:
    """Elapsed time never changes publication state in the chosen policy."""
    _ = elapsed
    if candidate.state != State.APPROVED:
        candidate.public_visible = False


def approve_for_listing(
    candidate: Candidate,
    *,
    actor: str,
    source_permission_confirmed: bool,
    source_rechecked_open: bool,
    provenance_complete: bool,
    now: datetime,
) -> None:
    """Only an explicit admin decision after source/provenance checks may list."""
    if not actor.startswith("admin:"):
        raise ValueError("An authenticated admin decision is required.")
    if not source_permission_confirmed:
        raise ValueError("Source permission is not confirmed.")
    if not source_rechecked_open:
        raise ValueError("The official source is not confirmed open.")
    if not provenance_complete:
        raise ValueError("Official source name, URL, and check time are required.")
    if candidate.state not in {State.QUEUED, State.DRAFT_CREATED}:
        raise ValueError("Candidate is not in a reviewable state.")
    candidate.state = State.APPROVED
    candidate.public_visible = True
    candidate.reviewer = actor.removeprefix("admin:")
    candidate.reviewed_at = now
    candidate.decision_reason = "admin_explicitly_approved"
    # Approval to list is not a legitimacy guarantee; do not auto-verify.
    candidate.verification_status = "unverified"


def reject_candidate(candidate: Candidate, *, actor: str, reason: str) -> None:
    if not actor.startswith("admin:"):
        raise ValueError("An authenticated admin decision is required.")
    if not reason.strip():
        raise ValueError("A rejection reason is required.")
    if candidate.state not in {State.QUEUED, State.DRAFT_CREATED, State.STALE}:
        raise ValueError("Candidate is not in a rejectable state.")
    candidate.state = State.REJECTED
    candidate.public_visible = False
    candidate.reviewer = actor.removeprefix("admin:")
    candidate.reviewed_at = datetime.now(timezone.utc)
    candidate.decision_reason = reason.strip()


def main() -> None:
    fixed_now = datetime(2026, 10, 29, 12, 0, tzinfo=timezone.utc)

    # A fixture representing a fetched item is a private queue candidate.
    queued = create_candidate_from_fixture()
    assert queued.state == State.QUEUED
    assert not queued.public_visible

    # Waiting an hour (or longer) never auto-publishes it.
    time_based_publish(queued, timedelta(hours=1))
    assert queued.state == State.QUEUED
    assert not queued.public_visible

    # Non-admins, unapproved sources, closed sources, and incomplete provenance fail closed.
    invalid_reviews = [
        dict(actor="operator:alice", source_permission_confirmed=True, source_rechecked_open=True, provenance_complete=True),
        dict(actor="admin:alice", source_permission_confirmed=False, source_rechecked_open=True, provenance_complete=True),
        dict(actor="admin:alice", source_permission_confirmed=True, source_rechecked_open=False, provenance_complete=True),
        dict(actor="admin:alice", source_permission_confirmed=True, source_rechecked_open=True, provenance_complete=False),
    ]
    for review in invalid_reviews:
        try:
            approve_for_listing(queued, now=fixed_now, **review)
        except ValueError:
            pass
        else:
            raise AssertionError(f"Unsafe approval unexpectedly passed: {review}")
        assert not queued.public_visible

    # A valid explicit admin approval is the only path to public visibility.
    approve_for_listing(
        queued,
        actor="admin:reviewer",
        source_permission_confirmed=True,
        source_rechecked_open=True,
        provenance_complete=True,
        now=fixed_now,
    )
    assert queued.state == State.APPROVED
    assert queued.public_visible
    assert queued.reviewer == "reviewer"
    assert queued.reviewed_at == fixed_now
    assert queued.verification_status == "unverified"

    # Rejected items remain private and have a reason.
    rejected = create_candidate_from_fixture()
    reject_candidate(rejected, actor="admin:reviewer", reason="duplicate source record")
    assert rejected.state == State.REJECTED
    assert not rejected.public_visible
    assert rejected.decision_reason == "duplicate source record"

    print("PASS: fixture contract enforces private-by-default, no timed publication, admin/source/provenance gates, and Unverified after listing.")
    print("NOTE: reference-model test only; the generic queue is not integrated or persisted.")


if __name__ == "__main__":
    main()
