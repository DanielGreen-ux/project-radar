"""Isolated smoke test for append-only community-report moderation history.

Run from the repository root with:
    python scripts/test_moderation_audit.py

This creates and retains qa_moderation_audit_v2.db. It never cleans, resets, or opens
project_radar.db or any existing QA/user database. Synthetic records are retained.
"""
import asyncio
import os
import sqlite3
import sys
from ipaddress import IPv6Address
from pathlib import Path
from uuid import uuid4

# Make the repository root importable when run as `python scripts/...`.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Force this script onto its own retained QA database before importing the app.
os.environ["APP_ENV"] = "development"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///./qa_moderation_audit_v2.db"
os.environ["SECRET_KEY"] = "qa-only-moderation-audit-key-not-for-production"
os.environ["ACCOUNTS_ENABLED"] = "true"
os.environ["SMTP_HOST"] = ""
os.environ["SMTP_USERNAME"] = ""
os.environ["SMTP_PASSWORD"] = ""
os.environ["EMAIL_FROM"] = ""
os.environ["PUBLIC_BASE_URL"] = ""

from bs4 import BeautifulSoup
from fastapi import Request
from fastapi.testclient import TestClient

from app.database import async_session, engine
from app.main import app
from app.models import AdminUser, ModerationSubjectType, Opportunity, User
from app.services.moderation_audit import append_moderation_audit_event
from app.services.account_dependencies import require_user
from app.services.auth import current_admin
from app.services.csrf import CSRF_COOKIE_NAME, create_csrf_nonce, generate_csrf_token


class EventCollector:
    """Minimal session stub for testing future correction-request audit use."""

    def __init__(self) -> None:
        self.events = []

    def add(self, event) -> None:
        self.events.append(event)


async def seed_opportunity_and_users() -> tuple[int, int, int]:
    suffix = uuid4().hex[:12]
    async with async_session() as session:
        user_one = User(
            email=f"qa-audit-one-{suffix}@example.test",
            password_hash="not-used-by-this-isolated-test",
            display_name="Audit QA Reporter One",
            is_active=True,
        )
        user_two = User(
            email=f"qa-audit-two-{suffix}@example.test",
            password_hash="not-used-by-this-isolated-test",
            display_name="Audit QA Reporter Two",
            is_active=True,
        )
        opportunity = Opportunity(
            name=f"Audit QA opportunity {suffix}",
            slug=f"audit-qa-{suffix}",
            description="Synthetic opportunity used only by the retained moderation-audit QA database.",
            official_url="https://example.test/qa-audit",
        )
        session.add_all([user_one, user_two, opportunity])
        await session.commit()
        await session.refresh(user_one)
        await session.refresh(user_two)
        await session.refresh(opportunity)
        ids = (int(user_one.id), int(user_two.id), int(opportunity.id))

    # The app's TestClient runs requests on a different event loop. Dispose this
    # loop's idle SQLite connection pool before handing the engine to that loop.
    await engine.dispose()
    return ids


def main() -> None:
    admin = AdminUser(
        id=1,
        username="qa-moderator",
        password_hash="not-used-by-this-isolated-test",
        is_active=True,
    )
    # Use fresh documentation-range IPv6 addresses on each run so the retained
    # QA database does not trip the real anti-spam rate limit on reruns.
    ip_seed = uuid4().int & ((1 << 96) - 1)
    test_ips = [
        str(IPv6Address((0x20010DB8 << 96) | ip_seed)),
        str(IPv6Address((0x20010DB8 << 96) | ((ip_seed + 1) & ((1 << 96) - 1)))),
    ]

    with TestClient(app) as client:
        user_one_id, user_two_id, opportunity_id = asyncio.run(seed_opportunity_and_users())
        user_one = User(
            id=user_one_id,
            email=f"qa-audit-user-{user_one_id}@example.test",
            password_hash="not-used-by-this-isolated-test",
            display_name="Audit QA Reporter One",
            is_active=True,
            session_version=0,
        )
        user_two = User(
            id=user_two_id,
            email=f"qa-audit-user-{user_two_id}@example.test",
            password_hash="not-used-by-this-isolated-test",
            display_name="Audit QA Reporter Two",
            is_active=True,
            session_version=0,
        )
        active_user = {"value": user_one}

        async def fake_admin(request: Request) -> AdminUser:
            request.state.new_submissions_count = 0
            return admin

        async def fake_user() -> User:
            return active_user["value"]

        app.dependency_overrides[current_admin] = fake_admin
        app.dependency_overrides[require_user] = fake_user

        try:
            nonce = create_csrf_nonce()
            csrf = generate_csrf_token(nonce)
            client.cookies.set(CSRF_COOKIE_NAME, nonce, path="/")
            api_headers = {"X-CSRF-Token": csrf}

            first_body = "QA report one: a synthetic withdrawal delay claim for the audit test."
            first = client.post(
                "/api/reports",
                json={
                    "opportunity_id": opportunity_id,
                    "report_type": "withdrawal_issue",
                    "body": first_body,
                },
                headers={**api_headers, "X-Forwarded-For": test_ips[0]},
            )
            assert first.status_code == 200, first.text
            first_id = first.json()["report_id"]
            assert first.json()["moderation_state"] == "pending"
            print("PASS — initial report submission creates a pending record")

            pending_page = client.get("/radar-console/reports?status=pending")
            assert pending_page.status_code == 200
            assert "Moderation history (1)" in pending_page.text
            assert "Initial submission" in pending_page.text
            assert first_body in pending_page.text
            print("PASS — initial none-to-pending event captures actor and report-text snapshot")

            rejected_without_reason = client.post(
                f"/radar-console/reports/{first_id}/reject",
                data={"csrf_token": csrf, "reason": "   "},
                follow_redirects=False,
            )
            assert rejected_without_reason.status_code == 422, rejected_without_reason.text
            still_pending = client.get("/radar-console/reports?status=pending")
            assert "Moderation history (1)" in still_pending.text
            print("PASS — rejection without a reason is refused without a status change or event")

            rejection_reason = "The claim could not be substantiated during review."
            rejected = client.post(
                f"/radar-console/reports/{first_id}/reject",
                data={"csrf_token": csrf, "reason": rejection_reason},
                follow_redirects=False,
            )
            assert rejected.status_code == 303, rejected.text
            rejected_page = client.get("/radar-console/reports?status=rejected")
            assert rejected_page.status_code == 200
            assert "Moderation history (2)" in rejected_page.text
            assert rejection_reason in rejected_page.text
            assert "admin:qa-moderator" in rejected_page.text
            print("PASS — rejection writes a reasoned, attributed audit event")

            # Use a separate synthetic account because report throttling limits each
            # account to one contribution in the five-minute window.
            active_user["value"] = user_two
            second_body = "QA report two: a separate synthetic payment-delay claim for the audit test."
            second = client.post(
                "/api/reports",
                json={
                    "opportunity_id": opportunity_id,
                    "report_type": "payment_received",
                    "body": second_body,
                },
                headers={**api_headers, "X-Forwarded-For": test_ips[1]},
            )
            assert second.status_code == 200, second.text
            second_id = second.json()["report_id"]

            approved = client.post(
                f"/radar-console/reports/{second_id}/approve",
                data={"csrf_token": csrf, "reason": ""},
                follow_redirects=False,
            )
            assert approved.status_code == 303, approved.text
            print("PASS — approval accepts an optional reason")

            removed_without_reason = client.post(
                f"/radar-console/reports/{second_id}/remove",
                data={"csrf_token": csrf, "reason": ""},
                follow_redirects=False,
            )
            assert removed_without_reason.status_code == 422, removed_without_reason.text
            approved_page = client.get("/radar-console/reports?status=approved")
            assert "Moderation history (2)" in approved_page.text
            print("PASS — removal without a reason is refused and leaves the approved report unchanged")

            removal_reason = "The submitter later confirmed this report was inaccurate."
            removed = client.post(
                f"/radar-console/reports/{second_id}/remove",
                data={"csrf_token": csrf, "reason": removal_reason},
                follow_redirects=False,
            )
            assert removed.status_code == 303, removed.text
            removed_page = client.get("/radar-console/reports?status=removed")
            assert removed_page.status_code == 200
            assert "Moderation history (3)" in removed_page.text
            assert removal_reason in removed_page.text
            assert second_body in removed_page.text
            community = client.get("/community")
            assert community.status_code == 200
            assert second_body not in community.text
            print("PASS — removal is reasoned, audited, and withdraws the report from public display")

        finally:
            app.dependency_overrides.pop(current_admin, None)
            app.dependency_overrides.pop(require_user, None)

    with sqlite3.connect("qa_moderation_audit_v2.db") as connection:
        first_events = connection.execute(
            "SELECT subject_type, subject_id, previous_status, new_status, reason, actor, "
            "subject_text_snapshot, created_at FROM moderation_audit_events "
            "WHERE subject_type = 'community_report' AND subject_id = ? ORDER BY id",
            (first_id,),
        ).fetchall()
        second_events = connection.execute(
            "SELECT subject_type, subject_id, previous_status, new_status, reason, actor, "
            "subject_text_snapshot, created_at FROM moderation_audit_events "
            "WHERE subject_type = 'community_report' AND subject_id = ? ORDER BY id",
            (second_id,),
        ).fetchall()
        foreign_keys = connection.execute(
            "PRAGMA foreign_key_list('moderation_audit_events')"
        ).fetchall()

    assert len(first_events) == 2, first_events
    assert first_events[0][0:6] == (
        "community_report", first_id, None, "pending", None, f"user:{user_one_id}"
    )
    assert first_events[1][0:6] == (
        "community_report", first_id, "pending", "rejected", rejection_reason, "admin:qa-moderator"
    )
    assert all(row[6] == first_body and row[7] for row in first_events)

    assert len(second_events) == 3, second_events
    assert second_events[0][0:6] == (
        "community_report", second_id, None, "pending", None, f"user:{user_two_id}"
    )
    assert second_events[1][0:6] == (
        "community_report", second_id, "pending", "approved", None, "admin:qa-moderator"
    )
    assert second_events[2][0:6] == (
        "community_report", second_id, "approved", "removed", removal_reason, "admin:qa-moderator"
    )
    assert all(row[6] == second_body and row[7] for row in second_events)
    assert not foreign_keys, "Audit records must not cascade-delete with their subject row."
    print("PASS — persisted events have UTC-capable timestamps, statuses, reasons, actors, and immutable text snapshots")
    print("PASS — the shared audit stream has no subject foreign key, preserving history if a subject is later deleted")

    correction_events = EventCollector()
    try:
        append_moderation_audit_event(
            correction_events,
            subject_type=ModerationSubjectType.PLATFORM_CORRECTION_REQUEST,
            subject_id=123,
            previous_status="received",
            new_status="under_review",
            actor="admin:qa-moderator",
            reason="",
            subject_text_snapshot="Synthetic platform correction request.",
        )
    except ValueError as exc:
        assert "reason is required" in str(exc)
    else:
        raise AssertionError("Correction-request status changes must include an audit reason")
    assert not correction_events.events
    append_moderation_audit_event(
        correction_events,
        subject_type=ModerationSubjectType.PLATFORM_CORRECTION_REQUEST,
        subject_id=123,
        previous_status="received",
        new_status="under_review",
        actor="admin:qa-moderator",
        reason="The submitted claim is being reviewed; identity is unverified.",
        subject_text_snapshot="Synthetic platform correction request.",
    )
    assert len(correction_events.events) == 1
    assert correction_events.events[0].subject_type == "platform_correction_request"
    print("PASS — the shared audit helper supports correction requests and requires reasons for their status decisions")
    print("PASS — moderation audit checks complete; qa_moderation_audit_v2.db was retained")


if __name__ == "__main__":
    main()
