"""Isolated end-to-end test for signed-in public-report flagging.

Run from the repository root with:
    ./.venv/bin/python scripts/test_report_flagging.py

This creates and retains qa_report_flagging.db. It never opens, resets, or
cleans project_radar.db or another QA/user database. All records are synthetic.
"""
import asyncio
import os
import sys
from ipaddress import IPv6Address
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ["APP_ENV"] = "development"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///./qa_report_flagging.db"
os.environ["SECRET_KEY"] = "qa-only-report-flagging-key-not-for-production"
os.environ["ACCOUNTS_ENABLED"] = "false"
os.environ["SMTP_HOST"] = ""
os.environ["SMTP_USERNAME"] = ""
os.environ["SMTP_PASSWORD"] = ""
os.environ["EMAIL_FROM"] = ""
os.environ["PUBLIC_BASE_URL"] = ""

from bs4 import BeautifulSoup
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import select, func

from app.config import settings
from app.database import async_session, engine
from app.main import app
from app.models import (
    AdminUser,
    CommunityReport,
    CommunityReportFlag,
    ModerationAuditEvent,
    ModerationSubjectType,
    Opportunity,
    OpportunityStatus,
    ReportModeration,
    ReportType,
    User,
)
from app.services.account_dependencies import require_user
from app.services.auth import current_admin
from app.services.user_auth import USER_COOKIE_NAME, create_user_session_token


def documentation_ip() -> str:
    suffix = uuid4().int & ((1 << 96) - 1)
    return str(IPv6Address((0x20010DB8 << 96) | suffix))


async def seed_records() -> tuple[int, int, int, str, str]:
    suffix = uuid4().hex[:12]
    body = f"Synthetic approved report {suffix}: an unverified claim for the flagging QA test."
    async with async_session() as session:
        user_one = User(
            email=f"qa-flag-one-{suffix}@example.test",
            password_hash="not-used-by-this-isolated-test",
            display_name="Flag QA One",
            is_active=True,
            session_version=0,
        )
        user_two = User(
            email=f"qa-flag-two-{suffix}@example.test",
            password_hash="not-used-by-this-isolated-test",
            display_name="Flag QA Two",
            is_active=True,
            session_version=0,
        )
        opportunity = Opportunity(
            name=f"Flag QA listing {suffix}",
            slug=f"qa-report-flag-{suffix}",
            description="Synthetic listing used only by the retained report-flag QA database.",
            official_url=f"https://example.test/qa-report-flag/{suffix}",
            status=OpportunityStatus.ACTIVE,
        )
        session.add_all([user_one, user_two, opportunity])
        await session.flush()
        report = CommunityReport(
            opportunity_id=opportunity.id,
            report_type=ReportType.OTHER,
            body=body,
            display_name="Flag QA reporter",
            moderation_state=ReportModeration.APPROVED,
        )
        session.add(report)
        await session.commit()
        ids = (int(user_one.id), int(user_two.id), int(report.id))
        slug = opportunity.slug

    # TestClient owns a separate event loop; release the seeding loop's pool.
    await engine.dispose()
    return (*ids, slug, body)


def csrf_from(html: str) -> str:
    token = BeautifulSoup(html, "html.parser").find("input", {"name": "csrf_token"})
    assert token and token.get("value"), "CSRF token is missing from the rendered form"
    return str(token["value"])


async def stored_state(report_id: int) -> dict:
    async with async_session() as session:
        report = await session.get(CommunityReport, report_id)
        flags = (
            await session.execute(
                select(CommunityReportFlag)
                .where(CommunityReportFlag.report_id == report_id)
                .order_by(CommunityReportFlag.id.asc())
            )
        ).scalars().all()
        events = (
            await session.execute(
                select(ModerationAuditEvent)
                .where(
                    ModerationAuditEvent.subject_type
                    == ModerationSubjectType.COMMUNITY_REPORT_FLAG.value
                )
                .where(ModerationAuditEvent.subject_id.in_([flag.id for flag in flags]))
                .order_by(ModerationAuditEvent.subject_id, ModerationAuditEvent.id)
            )
        ).scalars().all() if flags else []
        total_flags = (
            await session.execute(
                select(func.count(CommunityReportFlag.id)).where(
                    CommunityReportFlag.report_id == report_id
                )
            )
        ).scalar_one()
        return {
            "state": report.moderation_state,
            "body": report.body,
            "flags": flags,
            "events": events,
            "total_flags": total_flags,
        }


def main() -> None:
    admin = AdminUser(
        id=1,
        username="qa-flag-reviewer",
        password_hash="not-used-by-this-isolated-test",
        is_active=True,
    )

    async def fake_admin(request: Request) -> AdminUser:
        request.state.new_submissions_count = 0
        return admin

    app.dependency_overrides[current_admin] = fake_admin

    try:
        with TestClient(app) as client:
            user_one_id, user_two_id, report_id, slug, report_body = asyncio.run(seed_records())
            settings.accounts_enabled = False
            user_one_token = create_user_session_token(user_one_id, 0)
            client.cookies.set(USER_COOKIE_NAME, user_one_token, path="/")

            # Public-only mode hides account flag controls, but anonymous
            # correction intake remains visible and available.
            public_page = client.get(f"/opportunities/{slug}")
            assert public_page.status_code == 200, public_page.text
            assert "Flag for human review" not in public_page.text
            assert "Sign in to flag for review" not in public_page.text
            paused_community = client.get("/community")
            assert paused_community.status_code == 200
            assert "Account-only flagging is paused" not in paused_community.text
            assert "Sign-ups opening soon" in paused_community.text
            assert "send a correction request" in paused_community.text
            correction_form = client.get(f"/feedback?kind=dispute&report={report_id}")
            assert correction_form.status_code == 200, correction_form.text
            assert "Sign in to contribute" not in correction_form.text
            blocked_public_only = client.post(
                f"/api/reports/{report_id}/flag",
                data={"reason": "inaccurate"},
                headers={"X-Forwarded-For": documentation_ip()},
            )
            assert blocked_public_only.status_code == 503, blocked_public_only.text
            print("PASS — with accounts disabled, flag controls are unavailable and anonymous correction intake remains open")

            settings.accounts_enabled = True

            # A visitor without a signed-in account cannot submit a flag.
            client.cookies.delete(USER_COOKIE_NAME)
            anonymous_post = client.post(
                f"/api/reports/{report_id}/flag",
                data={"reason": "inaccurate"},
                headers={"X-Forwarded-For": documentation_ip()},
            )
            assert anonymous_post.status_code == 401, anonymous_post.text
            print("PASS — anonymous users cannot submit account-only flags")

            # Signed-in users see the form and may file one categorized flag.
            client.cookies.set(USER_COOKIE_NAME, user_one_token, path="/")
            page = client.get(f"/opportunities/{slug}")
            assert page.status_code == 200, page.text
            soup = BeautifulSoup(page.text, "html.parser")
            flag_form = soup.find("form", action=f"/api/reports/{report_id}/flag")
            assert flag_form, "Signed-in user did not receive the flag form"
            assert "does not hide or remove the report automatically" in page.text
            community_page = client.get("/community")
            assert community_page.status_code == 200, community_page.text
            assert f'action="/api/reports/{report_id}/flag"' in community_page.text
            all_reports_page = client.get(f"/opportunities/{slug}/reports")
            assert all_reports_page.status_code == 200, all_reports_page.text
            assert f'action="/api/reports/{report_id}/flag"' in all_reports_page.text
            response = client.post(
                f"/api/reports/{report_id}/flag",
                data={
                    "csrf_token": csrf_from(page.text),
                    "reason": "inaccurate",
                    "details": "Synthetic QA context only; no allegation is being made.",
                    "website": "",
                },
                headers={"X-Forwarded-For": documentation_ip()},
            )
            assert response.status_code == 200, response.text
            assert "Flag received" in response.text
            assert "remains publicly visible" in response.text
            state = asyncio.run(stored_state(report_id))
            assert state["state"] == ReportModeration.APPROVED
            assert state["total_flags"] == 1
            assert state["flags"][0].user_id == user_one_id
            assert len(state["events"]) == 1
            assert state["events"][0].previous_status is None
            assert state["events"][0].new_status == "received"
            assert state["events"][0].actor == f"user:{user_one_id}"
            assert "Community report ID" in state["events"][0].subject_text_snapshot
            assert "Synthetic QA context only" in state["events"][0].subject_text_snapshot
            print("PASS — signed-in flag is recorded with an initial audit event; report stays approved")

            duplicate = client.post(
                f"/api/reports/{report_id}/flag",
                data={
                    "csrf_token": csrf_from(page.text),
                    "reason": "spam",
                    "details": "Duplicate test",
                    "website": "",
                },
                headers={"X-Forwarded-For": documentation_ip()},
            )
            assert duplicate.status_code == 200, duplicate.text
            assert "already flagged" in duplicate.text.lower()
            assert asyncio.run(stored_state(report_id))["total_flags"] == 1
            print("PASS — the same account cannot file duplicate flags for one report")

            # A second account can flag the same report. The moderation tab
            # aggregates those flags but does not mutate the public report.
            user_two_token = create_user_session_token(user_two_id, 0)
            client.cookies.set(USER_COOKIE_NAME, user_two_token, path="/")
            second_page = client.get(f"/opportunities/{slug}")
            second = client.post(
                f"/api/reports/{report_id}/flag",
                data={
                    "csrf_token": csrf_from(second_page.text),
                    "reason": "other",
                    "details": "A separate synthetic review request.",
                    "website": "",
                },
                headers={"X-Forwarded-For": documentation_ip()},
            )
            assert second.status_code == 200, second.text
            state = asyncio.run(stored_state(report_id))
            assert state["state"] == ReportModeration.APPROVED
            assert state["total_flags"] == 2
            assert len(state["events"]) == 2

            queue = client.get("/radar-console/reports?status=flagged")
            assert queue.status_code == 200, queue.text
            assert report_body in queue.text
            assert "Review flags" in queue.text
            assert "2 open" in queue.text
            assert "Mark open flags reviewed" in queue.text
            assert "Flagged for human review" not in queue.text
            print("PASS — open account flags appear in the admin review queue without changing report visibility")

            # A reason is mandatory to close flags; a valid human review appends
            # one audit transition per flag while leaving the report approved.
            missing_reason = client.post(
                f"/radar-console/reports/{report_id}/flags/review",
                data={"csrf_token": csrf_from(queue.text), "reason": ""},
            )
            assert missing_reason.status_code == 422, missing_reason.text
            assert len([flag for flag in asyncio.run(stored_state(report_id))["flags"] if flag.reviewed_at is None]) == 2

            reviewed = client.post(
                f"/radar-console/reports/{report_id}/flags/review",
                data={
                    "csrf_token": csrf_from(queue.text),
                    "reason": "QA reviewer checked the synthetic claim; retained as an unverified report.",
                },
                follow_redirects=False,
            )
            assert reviewed.status_code == 303, reviewed.text
            state = asyncio.run(stored_state(report_id))
            assert state["state"] == ReportModeration.APPROVED
            assert all(flag.reviewed_at is not None for flag in state["flags"])
            assert len(state["events"]) == 4
            reviewed_events = [event for event in state["events"] if event.new_status == "reviewed"]
            assert len(reviewed_events) == 2
            assert all(event.previous_status == "received" for event in reviewed_events)
            assert all(event.reason for event in reviewed_events)
            assert all("QA reviewer checked" in event.reason for event in reviewed_events)
            print("PASS — flag decisions require a reason and enter the shared append-only audit log")

            empty_queue = client.get("/radar-console/reports?status=flagged")
            assert empty_queue.status_code == 200
            assert "No reports in this queue." in empty_queue.text
            approved_queue = client.get("/radar-console/reports?status=approved")
            assert approved_queue.status_code == 200
            assert report_body in approved_queue.text
            community = client.get("/community")
            assert community.status_code == 200
            assert report_body in community.text
            print("PASS — reviewing flags leaves the report approved and publicly visible")

    finally:
        app.dependency_overrides.pop(current_admin, None)


if __name__ == "__main__":
    main()
