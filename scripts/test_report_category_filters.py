"""Isolated smoke test for public and admin report-category filtering.

Run from the repository root with:
    ./.venv/bin/python scripts/test_report_category_filters.py

This creates and retains qa_report_category_filters.db. It never opens, resets,
or cleans project_radar.db, another QA database, or user data. All records are
synthetic. The test does not change ReportType enum values.
"""
import asyncio
import os
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ["APP_ENV"] = "development"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///./qa_report_category_filters.db"
os.environ["SECRET_KEY"] = "qa-only-report-category-filters-key-not-for-production"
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
    Opportunity,
    OpportunityStatus,
    ReportModeration,
    ReportType,
)
from app.services.auth import current_admin


async def seed_records() -> dict[str, str]:
    suffix = uuid4().hex[:12]
    slug = f"qa-report-categories-{suffix}"
    bodies = {
        "payment": f"Synthetic approved payment claim {suffix}.",
        "account": f"Synthetic approved account claim {suffix}.",
        "suspicious": f"Synthetic approved suspicious-activity claim {suffix}.",
        "pending_withdrawal": f"Synthetic pending withdrawal claim {suffix}.",
    }
    async with async_session() as session:
        opportunity = Opportunity(
            name=f"Category filter QA listing {suffix}",
            slug=slug,
            description="Synthetic listing retained only in the report-category QA database.",
            official_url=f"https://example.test/qa-report-categories/{suffix}",
            status=OpportunityStatus.ACTIVE,
        )
        session.add(opportunity)
        await session.flush()
        session.add_all([
            CommunityReport(
                opportunity_id=opportunity.id,
                report_type=ReportType.PAYMENT_RECEIVED,
                body=bodies["payment"],
                display_name="Category QA reporter",
                moderation_state=ReportModeration.APPROVED,
            ),
            CommunityReport(
                opportunity_id=opportunity.id,
                report_type=ReportType.ACCOUNT_PROBLEM,
                body=bodies["account"],
                display_name="Category QA reporter",
                moderation_state=ReportModeration.APPROVED,
            ),
            CommunityReport(
                opportunity_id=opportunity.id,
                report_type=ReportType.SUSPICIOUS_ACTIVITY,
                body=bodies["suspicious"],
                display_name="Category QA reporter",
                moderation_state=ReportModeration.APPROVED,
            ),
            CommunityReport(
                opportunity_id=opportunity.id,
                report_type=ReportType.WITHDRAWAL_ISSUE,
                body=bodies["pending_withdrawal"],
                display_name="Category QA reporter",
                moderation_state=ReportModeration.PENDING,
            ),
        ])
        await session.commit()

    # TestClient owns its own event loop; release the seeding loop's pool.
    await engine.dispose()
    return {"slug": slug, **bodies}


def main() -> None:
    expected_report_type_values = {
        "payment_received",
        "withdrawal_issue",
        "account_problem",
        "referral_reward",
        "suspicious_activity",
        "platform_closed",
        "other",
    }
    assert {report_type.value for report_type in ReportType} == expected_report_type_values

    admin = AdminUser(
        id=1,
        username="qa-category-reviewer",
        password_hash="not-used-by-this-isolated-test",
        is_active=True,
    )

    async def fake_admin(request: Request) -> AdminUser:
        request.state.new_submissions_count = 0
        return admin

    app.dependency_overrides[current_admin] = fake_admin

    try:
        with TestClient(app) as client:
            records = asyncio.run(seed_records())
            settings.accounts_enabled = False

            archive = client.get("/community/reports")
            assert archive.status_code == 200, archive.text
            assert records["payment"] in archive.text
            assert records["account"] in archive.text
            assert records["suspicious"] in archive.text
            assert records["pending_withdrawal"] not in archive.text
            for label in (
                "All",
                "Payment received",
                "Withdrawal issue",
                "Account problem",
                "Referral reward received",
                "Suspicious activity",
                "Platform closed",
                "Other",
            ):
                assert label in archive.text, f"Missing public category label: {label}"
            assert "not independently verified facts" in archive.text
            assert "Unverified" in archive.text
            assert "Account-only flagging is paused" not in archive.text
            assert "Flag for human review" not in archive.text
            archive_soup = BeautifulSoup(archive.text, "html.parser")
            archive_notice = archive_soup.find(id="dispute-info")
            assert archive_notice and len(archive_notice.find_all("p")) == 2
            assert "above" not in archive_notice.get_text(" ").lower()
            assert len(archive_soup.select("#community-main-filters [data-main-filter]")) == 5
            assert len(archive_soup.select("#more-report-categories [data-more-filter]")) == 3

            community_home = client.get("/community")
            assert community_home.status_code == 200, community_home.text
            assert "Sign-ups opening soon" in community_home.text
            assert "Accounts paused" not in community_home.text
            assert "Unverified" in community_home.text
            assert "Unverified community experience" not in community_home.text
            soup = BeautifulSoup(community_home.text, "html.parser")
            notice = soup.find(id="dispute-info")
            assert notice and len(notice.find_all("p")) == 2
            assert "account-only flagging" not in notice.get_text(" ").lower()
            assert "above" not in notice.get_text(" ").lower()
            main_filters = soup.find(id="community-main-filters")
            assert main_filters
            assert [item.get("data-main-filter") for item in main_filters.select("[data-main-filter]")] == [
                "all",
                "withdrawal_issue",
                "payment_received",
                "suspicious_activity",
                "account_problem",
            ]
            more_filters = soup.find(id="more-report-categories")
            assert more_filters and "More" in more_filters.get_text(" ")
            assert [item.get("data-more-filter") for item in more_filters.select("[data-more-filter]")] == [
                "referral_reward",
                "platform_closed",
                "other",
            ]
            sidebar = soup.find("aside")
            assert sidebar and "lg:sticky" in sidebar.get("class", [])
            grid = next(
                node for node in soup.find_all("div")
                if "lg:items-start" in node.get("class", [])
            )
            assert "lg:items-stretch" not in grid.get("class", [])
            report_card = soup.find("article")
            assert report_card and "py-3" in report_card.get("class", [])
            print("PASS — community page has a two-point notice, compact one-row filters, concise labels, and a sticky natural-height sidebar")

            invalid_filter = client.get("/community/reports?type=not-a-real-category")
            assert invalid_filter.status_code == 200, invalid_filter.text
            assert records["payment"] in invalid_filter.text
            assert records["pending_withdrawal"] not in invalid_filter.text
            print("PASS — public archive exposes all stable categories, marks claims unverified, and fails closed to All for invalid filters")

            payment_archive = client.get("/community/reports?type=payment_received")
            assert payment_archive.status_code == 200, payment_archive.text
            assert records["payment"] in payment_archive.text
            assert records["account"] not in payment_archive.text
            assert records["pending_withdrawal"] not in payment_archive.text

            filtered_community = client.get("/community?type=account_problem")
            assert filtered_community.status_code == 200, filtered_community.text
            assert records["account"] in filtered_community.text
            assert records["payment"] not in filtered_community.text
            filtered_soup = BeautifulSoup(filtered_community.text, "html.parser")
            assert filtered_soup.select_one('[data-main-filter="account_problem"][aria-current="true"]')

            more_selection = client.get("/community?type=platform_closed")
            assert more_selection.status_code == 200, more_selection.text
            more_soup = BeautifulSoup(more_selection.text, "html.parser")
            active_more = more_soup.find(id="more-report-categories")
            assert active_more and not active_more.has_attr("open")
            more_summary = active_more.find("summary")
            assert more_summary and "Platform closed selected" in more_summary.get("aria-label", "")

            opportunity_reports = client.get(
                f"/opportunities/{records['slug']}/reports?type=suspicious_activity"
            )
            assert opportunity_reports.status_code == 200, opportunity_reports.text
            assert records["suspicious"] in opportunity_reports.text
            assert records["payment"] not in opportunity_reports.text
            assert "not independently verified Radar findings" in opportunity_reports.text
            print("PASS — public category filters work on the community preview, full archive, and opportunity reports")

            pending_queue = client.get(
                f"{settings.admin_url_prefix}/reports?status=pending&type=withdrawal_issue"
            )
            assert pending_queue.status_code == 200, pending_queue.text
            assert records["pending_withdrawal"] in pending_queue.text
            assert records["payment"] not in pending_queue.text
            assert "Filter by report category" in pending_queue.text
            assert "Unverified community experience" in pending_queue.text
            assert f"?status=approved&amp;type=withdrawal_issue" in pending_queue.text

            approved_queue = client.get(
                f"{settings.admin_url_prefix}/reports?status=approved&type=payment_received"
            )
            assert approved_queue.status_code == 200, approved_queue.text
            assert records["payment"] in approved_queue.text
            assert records["account"] not in approved_queue.text
            assert "Payment received" in approved_queue.text
            print("PASS — admin can filter by category within moderation states; status tabs preserve the selected category")

    finally:
        app.dependency_overrides.pop(current_admin, None)

    print("PASS — report-category filter checks complete; qa_report_category_filters.db was retained")


if __name__ == "__main__":
    main()
