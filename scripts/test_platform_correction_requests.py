"""Isolated smoke test for anonymous, audited platform correction requests.

Run from the repository root with:
    python scripts/test_platform_correction_requests.py

This creates and retains qa_platform_correction_requests.db. It never opens or
cleans project_radar.db or another QA/user database. All records are synthetic.
"""
import asyncio
import os
import sqlite3
import sys
from ipaddress import IPv6Address
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ["APP_ENV"] = "development"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///./qa_platform_correction_requests.db"
os.environ["SECRET_KEY"] = "qa-only-platform-correction-key-not-for-production"
os.environ["ACCOUNTS_ENABLED"] = "false"
os.environ["SMTP_HOST"] = ""
os.environ["SMTP_USERNAME"] = ""
os.environ["SMTP_PASSWORD"] = ""
os.environ["EMAIL_FROM"] = ""
os.environ["PUBLIC_BASE_URL"] = ""

from bs4 import BeautifulSoup
from fastapi import Request
from fastapi.testclient import TestClient

from app.config import settings
from app.database import async_session, engine
from app.main import app
from app.models import (
    AdminUser,
    CommunityReport,
    ModerationSubjectType,
    Opportunity,
    OpportunityStatus,
    ReportModeration,
    ReportType,
    Submission,
    SubmissionKind,
    SubmissionStatus,
)
from app.services.auth import current_admin


def documentation_ip() -> str:
    suffix = uuid4().int & ((1 << 96) - 1)
    return str(IPv6Address((0x20010DB8 << 96) | suffix))


async def seed_listing_and_report() -> tuple[int, int, int, str, str]:
    suffix = uuid4().hex[:12]
    opportunity_name = f"QA correction listing {suffix}"
    opportunity_description = "Synthetic listing used to test the correction request workflow."
    report_body = "Synthetic approved report used only for correction-request QA."
    legacy_body = "Synthetic correction request created before audit workflow was enabled."
    async with async_session() as session:
        opportunity = Opportunity(
            name=opportunity_name,
            slug=f"qa-correction-{suffix}",
            description=opportunity_description,
            official_url=f"https://example.test/qa-correction/{suffix}",
            status=OpportunityStatus.ACTIVE,
        )
        session.add(opportunity)
        await session.flush()
        report = CommunityReport(
            opportunity_id=opportunity.id,
            report_type=ReportType.OTHER,
            body=report_body,
            display_name="Synthetic QA reporter",
            moderation_state=ReportModeration.APPROVED,
        )
        session.add(report)
        legacy_request = Submission(
            kind=SubmissionKind.DISPUTE,
            subject="Synthetic legacy request",
            body=legacy_body,
            related_opportunity_id=opportunity.id,
        )
        session.add(legacy_request)
        await session.commit()
        await session.refresh(opportunity)
        await session.refresh(report)
        await session.refresh(legacy_request)
        result = (
            int(opportunity.id),
            int(report.id),
            int(legacy_request.id),
            opportunity_name,
            opportunity_description,
        )
    await engine.dispose()
    return result


def csrf_from(html: str) -> str:
    token = BeautifulSoup(html, "html.parser").find("input", {"name": "csrf_token"})
    assert token and token.get("value"), "CSRF token not present on form"
    return str(token["value"])


def reference_from(html: str) -> int:
    soup = BeautifulSoup(html, "html.parser")
    reference = soup.select_one(".font-mono")
    assert reference, "Submission reference not shown"
    return int(reference.get_text(strip=True).lstrip("#"))


def main() -> None:
    admin = AdminUser(
        id=1,
        username="qa-correction-admin",
        password_hash="not-used-by-this-isolated-test",
        is_active=True,
    )

    async def fake_admin(request: Request) -> AdminUser:
        request.state.new_submissions_count = 0
        return admin

    app.dependency_overrides[current_admin] = fake_admin
    try:
        with TestClient(app) as client:
            opportunity_id, report_id, legacy_id, opportunity_name, opportunity_description = asyncio.run(
                seed_listing_and_report()
            )
            settings.accounts_enabled = False

            # General corrections are attached to a listing and stay available
            # anonymously while all account-required contribution paths are paused.
            general_form = client.get(
                f"/feedback?kind=dispute&opportunity_id={opportunity_id}"
            )
            assert general_form.status_code == 200, general_form.text
            assert "Radar listing" in general_form.text
            assert opportunity_name in general_form.text
            assert "Contributions are temporarily paused" not in general_form.text
            assert "Sign in to contribute" not in general_form.text
            assert 'type="file"' not in general_form.text
            first_body = "QA correction request: please review this listing's published terms."
            first_response = client.post(
                "/feedback",
                data={
                    "csrf_token": csrf_from(general_form.text),
                    "kind": "dispute",
                    "related_opportunity_id": str(opportunity_id),
                    "subject": "QA request for listing review",
                    "body": first_body,
                    "contact_email": "",
                    "opportunity_url": "",
                    "website": "",
                },
                headers={"X-Forwarded-For": documentation_ip()},
            )
            assert first_response.status_code == 200, first_response.text
            assert "Received — thank you." in first_response.text
            assert "unverified" in first_response.text.lower()
            assert "does not automatically edit" in first_response.text
            first_id = reference_from(first_response.text)
            print("PASS — anonymous opportunity correction is accepted in public-only mode and stored for review")

            # A report-specific correction must bind to both the report and its
            # parent opportunity, derived and validated on the server.
            report_form = client.get(f"/feedback?kind=dispute&report={report_id}")
            assert report_form.status_code == 200, report_form.text
            report_form_soup = BeautifulSoup(report_form.text, "html.parser")
            assert report_form_soup.find("input", {"name": "related_report_id"})["value"] == str(report_id)
            assert report_form_soup.find("input", {"name": "related_opportunity_id"})["value"] == str(opportunity_id)
            second_body = "QA report dispute: this synthetic report needs a human review."
            second_response = client.post(
                "/feedback",
                data={
                    "csrf_token": csrf_from(report_form.text),
                    "kind": "dispute",
                    "related_report_id": str(report_id),
                    "related_opportunity_id": str(opportunity_id),
                    "subject": "QA report review",
                    "body": second_body,
                    "contact_email": "",
                    "opportunity_url": "",
                    "website": "",
                },
                headers={"X-Forwarded-For": documentation_ip()},
            )
            assert second_response.status_code == 200, second_response.text
            second_id = reference_from(second_response.text)
            print("PASS — report disputes are linked to both the report and its opportunity")

            # Public-only mode blocks other contribution kinds, but the correction
            # exception also remains anonymous when accounts are re-enabled.
            paused_feedback = client.get("/feedback?kind=opportunity")
            assert paused_feedback.status_code == 200
            assert "Contributions are temporarily paused" in paused_feedback.text
            blocked = client.post(
                "/feedback",
                data={"kind": "feedback", "body": "This account-required message is blocked."},
            )
            assert blocked.status_code == 503, blocked.text

            settings.accounts_enabled = True
            third_form = client.get(f"/feedback?kind=dispute&opportunity_id={opportunity_id}")
            assert third_form.status_code == 200
            assert "Sign in to contribute" not in third_form.text
            third_response = client.post(
                "/feedback",
                data={
                    "csrf_token": csrf_from(third_form.text),
                    "kind": "dispute",
                    "related_opportunity_id": str(opportunity_id),
                    "subject": "QA anonymous request with accounts enabled",
                    "body": "QA correction request accepted without any signed-in account.",
                    "contact_email": "",
                    "opportunity_url": "",
                    "website": "",
                },
                headers={"X-Forwarded-For": documentation_ip()},
            )
            assert third_response.status_code == 200, third_response.text
            third_id = reference_from(third_response.text)
            print("PASS — the public correction form remains anonymous with accounts enabled and disabled")

            # Admin status transitions must have a reason; rejected attempts leave
            # the stored status and shared audit stream unchanged.
            queue = client.get(f"{settings.admin_url_prefix}/submissions?kind=dispute")
            assert queue.status_code == 200, queue.text
            assert "Received" in queue.text
            assert "Shared audit history" in queue.text
            assert "No audit event is on record" in queue.text
            csrf = csrf_from(queue.text)
            missing_reason = client.post(
                f"{settings.admin_url_prefix}/submissions/{first_id}/update",
                data={"csrf_token": csrf, "status": "under_review", "admin_note": "   "},
                follow_redirects=False,
            )
            assert missing_reason.status_code == 303
            assert "error=reason_required" in missing_reason.headers["location"]
            legacy_reason = "The old request is now being reviewed; its earlier status history is not available."
            legacy_transition = client.post(
                f"{settings.admin_url_prefix}/submissions/{legacy_id}/update",
                data={"csrf_token": csrf, "status": "under_review", "admin_note": legacy_reason},
                follow_redirects=False,
            )
            assert legacy_transition.status_code == 303, legacy_transition.text
            reason_one = "Review started; the public source supplied with the request is being checked."
            moved_to_review = client.post(
                f"{settings.admin_url_prefix}/submissions/{first_id}/update",
                data={"csrf_token": csrf, "status": "under_review", "admin_note": reason_one},
                follow_redirects=False,
            )
            assert moved_to_review.status_code == 303, moved_to_review.text
            reason_two = "Official terms were checked and the listing details were corrected by an administrator."
            corrected = client.post(
                f"{settings.admin_url_prefix}/submissions/{first_id}/update",
                data={"csrf_token": csrf, "status": "corrected", "admin_note": reason_two},
                follow_redirects=False,
            )
            assert corrected.status_code == 303, corrected.text

            reason_three = "The submitted material did not establish an inaccuracy after review."
            declined = client.post(
                f"{settings.admin_url_prefix}/submissions/{second_id}/update",
                data={"csrf_token": csrf, "status": "declined", "admin_note": reason_three},
                follow_redirects=False,
            )
            assert declined.status_code == 303, declined.text
            review_queue = client.get(f"{settings.admin_url_prefix}/submissions?kind=dispute")
            assert "Corrected" in review_queue.text
            assert "Declined" in review_queue.text
            assert "Earlier status history predates the shared audit workflow" in review_queue.text
            assert legacy_reason in review_queue.text
            assert reason_one in review_queue.text
            assert reason_two in review_queue.text
            assert reason_three in review_queue.text
            assert "admin:qa-correction-admin" in review_queue.text
            print("PASS — receipt is audited; every later correction status change requires and records a reason")

            settings.accounts_enabled = False

    finally:
        app.dependency_overrides.pop(current_admin, None)

    with sqlite3.connect("qa_platform_correction_requests.db") as connection:
        submission_rows = connection.execute(
            "SELECT id, user_id, kind, status, related_opportunity_id, related_report_id "
            "FROM submissions WHERE id IN (?, ?, ?, ?) ORDER BY id",
            (first_id, second_id, third_id, legacy_id),
        ).fetchall()
        audit_rows = connection.execute(
            "SELECT subject_id, previous_status, new_status, reason, actor, subject_text_snapshot "
            "FROM moderation_audit_events WHERE subject_type = ? "
            "AND subject_id IN (?, ?, ?, ?) ORDER BY subject_id, id",
            (
                ModerationSubjectType.PLATFORM_CORRECTION_REQUEST.value,
                first_id,
                second_id,
                third_id,
                legacy_id,
            ),
        ).fetchall()
        opportunity_row = connection.execute(
            "SELECT name, description, status FROM opportunities WHERE id = ?",
            (opportunity_id,),
        ).fetchone()
        report_row = connection.execute(
            "SELECT opportunity_id, body, moderation_state FROM community_reports WHERE id = ?",
            (report_id,),
        ).fetchone()

    expected_submissions = sorted([
        (first_id, None, SubmissionKind.DISPUTE.name, SubmissionStatus.ACTIONED.name, opportunity_id, None),
        (second_id, None, SubmissionKind.DISPUTE.name, SubmissionStatus.REJECTED.name, opportunity_id, report_id),
        (third_id, None, SubmissionKind.DISPUTE.name, SubmissionStatus.NEW.name, opportunity_id, None),
        (legacy_id, None, SubmissionKind.DISPUTE.name, SubmissionStatus.READ.name, opportunity_id, None),
    ])
    assert submission_rows == expected_submissions, submission_rows

    first_events = [row for row in audit_rows if row[0] == first_id]
    second_events = [row for row in audit_rows if row[0] == second_id]
    third_events = [row for row in audit_rows if row[0] == third_id]
    legacy_events = [row for row in audit_rows if row[0] == legacy_id]
    assert [(row[1], row[2], row[3], row[4]) for row in first_events] == [
        (None, "received", None, "public:anonymous"),
        ("received", "under_review", reason_one, "admin:qa-correction-admin"),
        ("under_review", "corrected", reason_two, "admin:qa-correction-admin"),
    ], first_events
    assert [(row[1], row[2], row[3], row[4]) for row in second_events] == [
        (None, "received", None, "public:anonymous"),
        ("received", "declined", reason_three, "admin:qa-correction-admin"),
    ], second_events
    assert len(third_events) == 1 and third_events[0][1:5] == (
        None,
        "received",
        None,
        "public:anonymous",
    ), third_events
    assert len(legacy_events) == 1 and legacy_events[0][1:5] == (
        "received",
        "under_review",
        legacy_reason,
        "admin:qa-correction-admin",
    ), legacy_events
    assert "Synthetic correction request created before audit workflow was enabled." in legacy_events[0][5]
    assert first_body in first_events[0][5] and f"Opportunity ID: {opportunity_id}" in first_events[0][5]
    assert second_body in second_events[0][5]
    assert opportunity_row == (
        opportunity_name,
        opportunity_description,
        OpportunityStatus.ACTIVE.name,
    ), opportunity_row
    assert report_row == (
        opportunity_id,
        "Synthetic approved report used only for correction-request QA.",
        ReportModeration.APPROVED.name,
    ), report_row

    print("PASS — audit snapshots retain request text and targets; a legacy request gets no invented receipt event")
    print("PASS — neither request receipt nor status decisions automatically edit a listing or hide a report")
    print("PASS — qa_platform_correction_requests.db is retained; no email or evidence-upload dependency")


if __name__ == "__main__":
    main()
