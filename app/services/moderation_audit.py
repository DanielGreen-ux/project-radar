"""Shared append-only moderation audit helpers.

All future moderation subjects should use this event stream. The caller changes
its subject's status and adds the event in the same database transaction.
"""
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    CommunityReport,
    ModerationAuditEvent,
    ModerationSubjectType,
    ReportModeration,
)
from app.models.types import utcnow


REASON_REQUIRED_STATUSES = {"rejected", "removed", "declined"}
MAX_MODERATION_REASON_LENGTH = 2000


def append_moderation_audit_event(
    session: AsyncSession,
    *,
    subject_type: ModerationSubjectType | str,
    subject_id: int,
    previous_status: str | None,
    new_status: str,
    actor: str,
    reason: str | None,
    subject_text_snapshot: str,
    require_reason: bool | None = None,
) -> ModerationAuditEvent:
    """Append one event; never update or delete existing audit rows.

    This generic function is intended for community reports now and platform
    correction requests later. The caller must commit the subject update and
    event together in one transaction.
    """
    normalized_subject_type = (
        subject_type.value if isinstance(subject_type, ModerationSubjectType) else subject_type
    )
    allowed_subject_types = {item.value for item in ModerationSubjectType}
    if normalized_subject_type not in allowed_subject_types:
        raise ValueError("Unknown moderation audit subject type.")
    if not isinstance(subject_id, int) or subject_id <= 0:
        raise ValueError("A positive moderation subject ID is required.")
    normalized_new_status = (new_status or "").strip()
    if not normalized_new_status:
        raise ValueError("A new moderation status is required.")
    normalized_previous_status = (previous_status or "").strip() or None

    actor = (actor or "").strip()
    if not actor:
        raise ValueError("An audit actor is required.")

    normalized_reason = (reason or "").strip() or None
    if require_reason is None:
        must_have_reason = normalized_new_status in REASON_REQUIRED_STATUSES
        if (
            normalized_subject_type == ModerationSubjectType.PLATFORM_CORRECTION_REQUEST.value
            and normalized_previous_status is not None
        ):
            must_have_reason = True
    else:
        must_have_reason = require_reason
    if must_have_reason and not normalized_reason:
        raise ValueError(f"A reason is required when setting status to {new_status}.")
    if normalized_reason and len(normalized_reason) > MAX_MODERATION_REASON_LENGTH:
        raise ValueError(
            f"Moderation reasons must be {MAX_MODERATION_REASON_LENGTH} characters or fewer."
        )

    if subject_text_snapshot is None:
        raise ValueError("A subject text snapshot is required.")

    event = ModerationAuditEvent(
        subject_type=normalized_subject_type,
        subject_id=subject_id,
        previous_status=normalized_previous_status,
        new_status=normalized_new_status,
        reason=normalized_reason,
        actor=actor,
        subject_text_snapshot=subject_text_snapshot,
        created_at=utcnow(),
    )
    session.add(event)
    return event


def record_initial_community_report_submission(
    session: AsyncSession,
    report: CommunityReport,
    actor: str,
) -> ModerationAuditEvent:
    """Record the initial `none -> pending` event after the report is flushed."""
    if report.id is None:
        raise ValueError("A report must be persisted before its submission can be audited.")
    initial_status = report.moderation_state or ReportModeration.PENDING
    return append_moderation_audit_event(
        session,
        subject_type=ModerationSubjectType.COMMUNITY_REPORT,
        subject_id=report.id,
        previous_status=None,
        new_status=initial_status.value,
        actor=actor,
        reason=None,
        subject_text_snapshot=report.body,
        require_reason=False,
    )


def record_community_report_status_change(
    session: AsyncSession,
    report: CommunityReport,
    new_status: ReportModeration,
    actor: str,
    reason: str | None = None,
) -> ModerationAuditEvent:
    """Update a report and append its event in the caller's transaction."""
    if report.id is None:
        raise ValueError("A report must be persisted before its status can be audited.")

    previous_status = report.moderation_state
    if previous_status == new_status:
        raise ValueError("The report already has that moderation status.")

    event = append_moderation_audit_event(
        session,
        subject_type=ModerationSubjectType.COMMUNITY_REPORT,
        subject_id=report.id,
        previous_status=previous_status.value if previous_status else None,
        new_status=new_status.value,
        actor=actor,
        reason=reason,
        subject_text_snapshot=report.body,
    )

    now = event.created_at
    report.moderation_state = new_status
    report.moderator_note = event.reason
    report.updated_at = now
    session.add(report)
    return event
