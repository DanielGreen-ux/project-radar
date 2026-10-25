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
    Submission,
    SubmissionKind,
    SubmissionStatus,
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


PLATFORM_CORRECTION_STATUS_TO_SUBMISSION_STATUS = {
    "received": SubmissionStatus.NEW,
    "under_review": SubmissionStatus.READ,
    "corrected": SubmissionStatus.ACTIONED,
    "declined": SubmissionStatus.REJECTED,
}
SUBMISSION_STATUS_TO_PLATFORM_CORRECTION_STATUS = {
    submission_status: correction_status
    for correction_status, submission_status in PLATFORM_CORRECTION_STATUS_TO_SUBMISSION_STATUS.items()
}


def platform_correction_status_for_submission(status: SubmissionStatus | str) -> str:
    """Translate the legacy inbox enum into the correction workflow's public states."""
    try:
        normalized_status = status if isinstance(status, SubmissionStatus) else SubmissionStatus(status)
    except ValueError as exc:
        raise ValueError("Unknown correction request status.") from exc
    try:
        return SUBMISSION_STATUS_TO_PLATFORM_CORRECTION_STATUS[normalized_status]
    except KeyError as exc:
        raise ValueError("Unknown correction request status.") from exc


def platform_correction_request_snapshot(submission: Submission) -> str:
    """Freeze the request content and target references in the audit stream."""
    parts = []
    if submission.related_opportunity_id is not None:
        parts.append(f"Opportunity ID: {submission.related_opportunity_id}")
    if submission.related_report_id is not None:
        parts.append(f"Community report ID: {submission.related_report_id}")
    if submission.subject:
        parts.append(f"Subject: {submission.subject}")
    if submission.opportunity_url:
        parts.append(f"Related URL: {submission.opportunity_url}")
    parts.append(f"Message:\n{submission.body}")
    return "\n".join(parts)


def record_initial_platform_correction_request(
    session: AsyncSession,
    submission: Submission,
    actor: str,
) -> ModerationAuditEvent:
    """Append the initial `received` event after the request has been flushed."""
    if submission.id is None:
        raise ValueError("A correction request must be persisted before it can be audited.")
    if submission.kind != SubmissionKind.DISPUTE:
        raise ValueError("Only correction/dispute submissions use the correction audit stream.")
    if submission.status != SubmissionStatus.NEW:
        raise ValueError("A new correction request must begin in the received state.")

    return append_moderation_audit_event(
        session,
        subject_type=ModerationSubjectType.PLATFORM_CORRECTION_REQUEST,
        subject_id=submission.id,
        previous_status=None,
        new_status="received",
        actor=actor,
        reason=None,
        subject_text_snapshot=platform_correction_request_snapshot(submission),
        require_reason=False,
    )


def record_platform_correction_request_status_change(
    session: AsyncSession,
    submission: Submission,
    new_status: str,
    actor: str,
    reason: str,
) -> ModerationAuditEvent:
    """Update an inbox request and append a reasoned event in the same transaction."""
    if submission.id is None:
        raise ValueError("A correction request must be persisted before it can be audited.")
    if submission.kind != SubmissionKind.DISPUTE:
        raise ValueError("Only correction/dispute submissions use the correction audit stream.")

    normalized_new_status = (new_status or "").strip().lower()
    next_submission_status = PLATFORM_CORRECTION_STATUS_TO_SUBMISSION_STATUS.get(
        normalized_new_status
    )
    if next_submission_status is None:
        raise ValueError("Unknown correction request status.")

    previous_status = platform_correction_status_for_submission(submission.status)
    if previous_status == normalized_new_status:
        raise ValueError("The correction request already has that status.")

    event = append_moderation_audit_event(
        session,
        subject_type=ModerationSubjectType.PLATFORM_CORRECTION_REQUEST,
        subject_id=submission.id,
        previous_status=previous_status,
        new_status=normalized_new_status,
        actor=actor,
        reason=reason,
        subject_text_snapshot=platform_correction_request_snapshot(submission),
        require_reason=True,
    )
    submission.status = next_submission_status
    submission.updated_at = event.created_at
    session.add(submission)
    return event
