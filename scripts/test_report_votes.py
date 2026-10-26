"""Isolated end-to-end QA for default-off helpful votes.

Run from the repository root with:
    ./.venv/bin/python scripts/test_report_votes.py

The script creates/uses only qa_report_votes_phase45.db and retains its
synthetic QA rows. It never opens, resets, or cleans project_radar.db or another
QA/user database. Production account/vote settings are not changed by this test.
"""
import asyncio
import os
import sqlite3
import sys
from datetime import timedelta
from ipaddress import IPv6Address
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

QA_DB = Path("qa_report_votes_phase45.db")
os.environ["APP_ENV"] = "development"
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{QA_DB.as_posix()}"
os.environ["SECRET_KEY"] = "qa-only-report-votes-key-never-use-in-production"
os.environ["ACCOUNTS_ENABLED"] = "true"
os.environ["COMMUNITY_VOTES_ENABLED"] = "true"
os.environ["SMTP_HOST"] = ""
os.environ["SMTP_USERNAME"] = ""
os.environ["SMTP_PASSWORD"] = ""
os.environ["EMAIL_FROM"] = ""
os.environ["PUBLIC_BASE_URL"] = ""

from bs4 import BeautifulSoup
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.config import Settings, settings
from app.database import async_session, engine
from app.main import app
from app.models import (
    AdminUser,
    CommunityReport,
    CommunityReportVote,
    CommunityReportVoteSuppression,
    ModerationAuditEvent,
    ModerationSubjectType,
    Opportunity,
    OpportunityStatus,
    ReportModeration,
    ReportType,
    User,
)
from app.models.types import utcnow
from app.models.enums import RiskLevel, RiskSeverity
from app.services.analyzer.schemas import (
    AnalysisResult,
    ContentInfo,
    DomainInfo,
    NetworkInfo,
    Signal,
)
from app.routes import checker as checker_route_module
from app.services.auth import current_admin
from app.services.csrf import CSRF_COOKIE_NAME, create_csrf_nonce, generate_csrf_token
from app.services.user_auth import USER_COOKIE_NAME, create_user_session_token
import app.services.report_votes as report_votes_service


def documentation_ip() -> str:
    suffix = uuid4().int & ((1 << 96) - 1)
    return str(IPv6Address((0x20010DB8 << 96) | suffix))


def sqlite_rows(query: str, params: tuple = ()) -> list[tuple]:
    with sqlite3.connect(QA_DB) as connection:
        return connection.execute(query, params).fetchall()


def sqlite_scalar(query: str, params: tuple = ()):
    rows = sqlite_rows(query, params)
    return rows[0][0] if rows else None


async def seed_records() -> dict:
    now = utcnow()
    suffix = uuid4().hex[:12]
    async with async_session() as session:
        user_specs = {
            "voter1": (True, 72),
            "voter2": (True, 72),
            "voter3": (True, 72),
            "author": (True, 72),
            "unverified": (False, 72),
            "fresh": (True, 12),
            "rate": (True, 72),
            "ip1": (True, 72),
            "ip2": (True, 72),
            "ip3": (True, 72),
            "delete": (True, 72),
            # Keep a retained account above the deletion target so SQLite's
            # non-AUTOINCREMENT test PK cannot recycle that final ID on rerun.
            "sentinel": (True, 72),
        }
        users = {}
        for key, (verified, age_hours) in user_specs.items():
            users[key] = User(
                email=f"qa-vote-{key}-{suffix}@example.test",
                password_hash="not-used-by-isolated-vote-test",
                display_name=f"Synthetic vote QA {key}",
                is_active=True,
                session_version=0,
                email_verified_at=(now - timedelta(days=1)) if verified else None,
                created_at=now - timedelta(hours=age_hours),
                updated_at=now,
            )
        opportunity = Opportunity(
            name=f"Vote QA synthetic listing {suffix}",
            slug=f"qa-helpful-votes-{suffix}",
            description="Synthetic listing for isolated helpful-vote QA only.",
            official_url=f"https://example.test/qa-helpful-votes/{suffix}",
            status=OpportunityStatus.ACTIVE,
        )
        session.add_all([*users.values(), opportunity])
        await session.flush()

        reports = {}
        report_specs = [
            ("self", users["voter1"], ReportModeration.APPROVED),
            ("pending", users["author"], ReportModeration.PENDING),
            ("deletion", users["author"], ReportModeration.APPROVED),
            ("rate1", users["author"], ReportModeration.APPROVED),
            ("rate2", users["author"], ReportModeration.APPROVED),
            ("rate3", users["author"], ReportModeration.APPROVED),
            ("ip1", users["author"], ReportModeration.APPROVED),
            ("ip2", users["author"], ReportModeration.APPROVED),
            ("ip3", users["author"], ReportModeration.APPROVED),
        ]
        for key, owner, state in report_specs:
            report = CommunityReport(
                opportunity_id=opportunity.id,
                user_id=owner.id,
                report_type=ReportType.OTHER,
                body=f"Synthetic {key} report for helpful-vote QA {suffix}.",
                display_name="Synthetic QA reporter",
                moderation_state=state,
            )
            reports[key] = report
            session.add(report)

        # Insert the primary target last so it appears on the preview page.
        target = CommunityReport(
            opportunity_id=opportunity.id,
            user_id=users["author"].id,
            report_type=ReportType.WITHDRAWAL_ISSUE,
            body=f"Synthetic approved vote target report for QA {suffix}.",
            display_name="Synthetic QA reporter",
            moderation_state=ReportModeration.APPROVED,
        )
        reports["target"] = target
        session.add(target)
        await session.commit()
        ids = {
            "users": {key: int(user.id) for key, user in users.items()},
            "reports": {key: int(report.id) for key, report in reports.items()},
            "opportunity_id": int(opportunity.id),
            "slug": opportunity.slug,
            "target_body": target.body,
            "suffix": suffix,
        }

    # Seed on a separate asyncio loop from TestClient's application loop.
    await engine.dispose()
    return ids


def set_user(client: TestClient, user_id: int) -> None:
    client.cookies.set(
        USER_COOKIE_NAME,
        create_user_session_token(user_id, 0),
        path="/",
    )


def post_vote(
    client: TestClient,
    *,
    user_id: int,
    report_id: int,
    csrf: str,
    action: str = "add",
    ip: str | None = None,
    return_to: str = "/community/reports?type=withdrawal_issue&page=2&ignored=discard-me",
):
    set_user(client, user_id)
    return client.post(
        f"/api/reports/{report_id}/vote",
        data={"csrf_token": csrf, "action": action, "return_to": return_to},
        headers={"X-Forwarded-For": ip or documentation_ip()},
        follow_redirects=False,
    )


_CHECKER_FIXTURE_TIME = utcnow()


async def deterministic_checker_fixture(url: str) -> AnalysisResult:
    """Network-free, fixed Checker result for before/after behavior comparison."""
    return AnalysisResult(
        target_url=url,
        analyzed_at=_CHECKER_FIXTURE_TIME,
        duration_ms=17,
        network=NetworkInfo(https_available=True, final_url=url, redirect_chain=[]),
        domain=DomainInfo(domain="example.test", age_days=900, registrar="QA only"),
        content=ContentInfo(title="Synthetic QA page", description="No network request was made."),
        signals=[
            Signal(
                code="qa_fixture",
                label="Synthetic checker fixture",
                detail="A fixed test signal; not an assessment.",
                severity=RiskSeverity.INFO,
                weight=0,
            )
        ],
        risk_score=0,
        risk_level=RiskLevel.LOW,
        assessment="Synthetic isolated QA fixture.",
        disclaimers=["Not a real check."],
    )


def assert_source_architecture_guard() -> None:
    guarded = (
        Path("app/routes/admin.py"),
        Path("app/routes/checker.py"),
        Path("app/routes/opportunities.py"),
        Path("app/services/moderation_audit.py"),
        *Path("app/services/analyzer").glob("*.py"),
    )
    forbidden = (
        "CommunityReportVote",
        "community_report_votes",
        "report_votes",
    )
    for path in guarded:
        source = path.read_text(encoding="utf-8")
        for token in forbidden:
            assert token not in source, f"{path} must not reference vote storage/service ({token})"
    print("PASS — moderation queue, Checker, and opportunity routes cannot import/query vote storage")


def assert_vote_schema() -> None:
    with sqlite3.connect(QA_DB) as connection:
        vote_info = connection.execute("PRAGMA table_info(community_report_votes)").fetchall()
        vote_columns = [row[1] for row in vote_info]
        vote_primary_key = [row[1] for row in sorted(vote_info, key=lambda item: item[5]) if row[5]]
        suppression_columns = [row[1] for row in connection.execute("PRAGMA table_info(community_report_vote_suppressions)")]
        vote_fks = connection.execute("PRAGMA foreign_key_list(community_report_votes)").fetchall()
        delete_actions = {row[6].upper() for row in vote_fks}
    assert set(vote_columns) == {"user_id", "report_id", "created_at"}, vote_columns
    assert vote_primary_key == ["user_id", "report_id"], vote_primary_key
    assert set(suppression_columns) == {"user_id", "suppressed_at"}, suppression_columns
    assert delete_actions == {"CASCADE"}, delete_actions
    assert report_votes_service.REPORT_VOTE_MAX_PER_ACCOUNT_PER_HOUR == 30
    assert report_votes_service.REPORT_VOTE_MAX_PER_IP_PER_HOUR == 60
    print("PASS — vote rows contain only user_id/report_id/created_at and cascade on account deletion")


def card_for(html: str, body: str):
    soup = BeautifulSoup(html, "html.parser")
    for article in soup.find_all("article"):
        if body in article.get_text(" ", strip=True):
            return article
    raise AssertionError("Expected public report card was not rendered")


def main() -> None:
    enabled_env = os.environ.pop("COMMUNITY_VOTES_ENABLED", None)
    try:
        assert not Settings(_env_file=None).community_votes_enabled, "Vote feature must default off"
    finally:
        if enabled_env is not None:
            os.environ["COMMUNITY_VOTES_ENABLED"] = enabled_env
    try:
        Settings(
            _env_file=None,
            app_env="development",
            accounts_enabled=False,
            community_votes_enabled=True,
        ).validate_for_runtime()
    except RuntimeError:
        pass
    else:
        raise AssertionError("Votes must fail closed if accounts are disabled at startup")
    assert_source_architecture_guard()

    admin = AdminUser(
        id=91001,
        username="qa-vote-reviewer",
        password_hash="not-used-by-isolated-vote-test",
        is_active=True,
    )

    async def fake_admin(request: Request) -> AdminUser:
        request.state.new_submissions_count = 0
        return admin

    app.dependency_overrides[current_admin] = fake_admin

    nonce = create_csrf_nonce()
    csrf = generate_csrf_token(nonce)
    try:
        with TestClient(app) as client:
            ids = asyncio.run(seed_records())
            users = ids["users"]
            reports = ids["reports"]
            target_id = reports["target"]

            client.cookies.set(CSRF_COOKIE_NAME, nonce, path="/")
            settings.accounts_enabled = True
            settings.community_votes_enabled = False
            set_user(client, users["voter1"])

            off_page = client.get("/community")
            assert off_page.status_code == 200, off_page.text
            assert "Found this useful" not in off_page.text
            off_post = post_vote(
                client,
                user_id=users["voter1"],
                report_id=target_id,
                csrf=csrf,
            )
            assert off_post.status_code == 503, off_post.text
            assert sqlite_scalar(
                "SELECT COUNT(*) FROM community_report_votes WHERE report_id=?", (target_id,)
            ) == 0
            privacy_page = client.get("/privacy")
            assert privacy_page.status_code == 200
            assert "Voter identities are never public" in privacy_page.text
            print("PASS — votes are hidden and blocked when the separate feature flag is off; privacy disclosure is present")

            settings.community_votes_enabled = True
            settings.accounts_enabled = False
            public_only_page = client.get("/community")
            assert public_only_page.status_code == 200
            assert "Found this useful" not in public_only_page.text
            public_only_post = post_vote(
                client,
                user_id=users["voter1"],
                report_id=target_id,
                csrf=csrf,
            )
            assert public_only_post.status_code == 503, public_only_post.text
            assert sqlite_scalar(
                "SELECT COUNT(*) FROM community_report_votes WHERE report_id=?", (target_id,)
            ) == 0
            settings.accounts_enabled = True
            print("PASS — account-disabled public-only mode hides and blocks votes")

            settings.community_votes_enabled = True
            for key, report_key, expected_status in (
                ("unverified", "target", 403),
                ("fresh", "target", 403),
                ("voter1", "self", 403),
                ("voter1", "pending", 404),
            ):
                response = post_vote(
                    client,
                    user_id=users[key],
                    report_id=reports[report_key],
                    csrf=csrf,
                )
                assert response.status_code == expected_status, response.text
            no_csrf = client.post(
                f"/api/reports/{target_id}/vote",
                data={"action": "add"},
                headers={"X-Forwarded-For": documentation_ip()},
            )
            assert no_csrf.status_code == 403, no_csrf.text
            assert sqlite_scalar(
                "SELECT COUNT(*) FROM community_report_votes WHERE report_id IN (?, ?, ?)",
                (target_id, reports["self"], reports["pending"]),
            ) == 0
            print("PASS — verified email, 24-hour account age, no-self-vote, approved-only, and CSRF gates")

            original_analyzer = checker_route_module.analyze_url
            checker_route_module.analyze_url = deterministic_checker_fixture
            checker_url = "https://example.test/checker-qa-vote-independence"
            checker_before = client.post(
                "/api/checker",
                json={"url": checker_url},
                headers={"X-Forwarded-For": documentation_ip()},
            )
            assert checker_before.status_code == 200, checker_before.text
            checker_before_payload = checker_before.json()

            # A new positive vote is idempotent on retry/double-click; removal is
            # also idempotent and preserves the current community filter/page.
            first_add = post_vote(
                client,
                user_id=users["voter1"],
                report_id=target_id,
                csrf=csrf,
            )
            assert first_add.status_code == 303, f"status={first_add.status_code}; body={first_add.text}"
            assert first_add.headers["location"] == "/community/reports?type=withdrawal_issue&page=2"
            duplicate_add = post_vote(
                client,
                user_id=users["voter1"],
                report_id=target_id,
                csrf=csrf,
            )
            assert duplicate_add.status_code == 303
            assert sqlite_scalar(
                "SELECT COUNT(*) FROM community_report_votes WHERE user_id=? AND report_id=?",
                (users["voter1"], target_id),
            ) == 1
            unsafe_return = post_vote(
                client,
                user_id=users["voter1"],
                report_id=target_id,
                csrf=csrf,
                return_to="https://example.invalid/community",
            )
            assert unsafe_return.status_code == 303
            assert unsafe_return.headers["location"] == "/community"
            first_remove = post_vote(
                client,
                user_id=users["voter1"],
                report_id=target_id,
                csrf=csrf,
                action="remove",
            )
            second_remove = post_vote(
                client,
                user_id=users["voter1"],
                report_id=target_id,
                csrf=csrf,
                action="remove",
            )
            assert first_remove.status_code == second_remove.status_code == 303
            assert sqlite_scalar(
                "SELECT COUNT(*) FROM community_report_votes WHERE user_id=? AND report_id=?",
                (users["voter1"], target_id),
            ) == 0
            print("PASS — add/remove retries are idempotent, unique, and redirect only to a safe community page")

            # Counts are withheld at one and two eligible votes, then shown on
            # report cards at three. Neither Pulse nor opportunity detail gets a score.
            voters = [users["voter1"], users["voter2"], users["voter3"]]
            for expected_count, voter_id in enumerate(voters, start=1):
                added = post_vote(
                    client,
                    user_id=voter_id,
                    report_id=target_id,
                    csrf=csrf,
                )
                assert added.status_code == 303, added.text
                community = client.get("/community")
                assert community.status_code == 200, community.text
                target_card = card_for(community.text, ids["target_body"])
                if expected_count < 3:
                    assert f"{expected_count} found this useful" not in target_card.get_text(" ", strip=True)
                else:
                    assert "3 found this useful" in target_card.get_text(" ", strip=True)
                    vote_form = target_card.find("form", action=f"/api/reports/{target_id}/vote")
                    assert vote_form
                    vote_button = vote_form.find("button")
                    assert vote_button.get("aria-pressed") == "true"
                    assert vote_button.get("value") == "remove"
                    assert "@example.test" not in community.text
                    soup = BeautifulSoup(community.text, "html.parser")
                    pulse_heading = next(
                        (h for h in soup.find_all("h3") if h.get_text(" ", strip=True) == "Community pulse"),
                        None,
                    )
                    assert pulse_heading is not None
                    pulse_card = pulse_heading.find_parent("div", class_=lambda value: value and "border-radar-border" in value)
                    assert pulse_card is not None
                    assert "found this useful" not in pulse_card.get_text(" ", strip=True).lower()

                    archive = client.get("/community/reports")
                    archive_card = card_for(archive.text, ids["target_body"])
                    assert "3 found this useful" in archive_card.get_text(" ", strip=True)
                    client.cookies.delete(USER_COOKIE_NAME)
                    anonymous_page = client.get("/community")
                    anonymous_card = card_for(anonymous_page.text, ids["target_body"])
                    assert "3 found this useful" in anonymous_card.get_text(" ", strip=True)
                    for voter_key in ("voter1", "voter2", "voter3"):
                        assert f"Synthetic vote QA {voter_key}" not in anonymous_page.text
                    opportunity_page = client.get(f"/opportunities/{ids['slug']}")
                    assert opportunity_page.status_code == 200
                    assert "Found this useful" not in opportunity_page.text
            checker_after = client.post(
                "/api/checker",
                json={"url": checker_url},
                headers={"X-Forwarded-For": documentation_ip()},
            )
            assert checker_after.status_code == 200, checker_after.text
            assert checker_after.json() == checker_before_payload
            checker_route_module.analyze_url = original_analyzer
            print("PASS — only report cards show the aggregate, and only at three eligible votes; no public voter identities or Pulse/opportunity score")
            print("PASS — the same deterministic Checker response is returned before and after votes are added")

            # Account-level suppression excludes every vote from an account
            # without deleting any of its per-report history.
            extra_account_vote = post_vote(
                client,
                user_id=users["voter1"],
                report_id=reports["rate1"],
                csrf=csrf,
            )
            assert extra_account_vote.status_code == 303
            assert sqlite_scalar(
                "SELECT COUNT(*) FROM community_report_votes WHERE user_id=?",
                (users["voter1"],),
            ) == 2
            before_state = (
                sqlite_scalar("SELECT moderation_state FROM community_reports WHERE id=?", (target_id,)),
                sqlite_scalar("SELECT status FROM opportunities WHERE id=?", (ids["opportunity_id"],)),
                sqlite_scalar("SELECT COUNT(*) FROM risk_indicators WHERE opportunity_id=?", (ids["opportunity_id"],)),
            )
            integrity_page = client.get("/radar-console/report-vote-integrity")
            assert integrity_page.status_code == 200, integrity_page.text
            assert "Community vote integrity" in integrity_page.text
            suppression_reason = f"Synthetic QA suppression reason {ids['suffix']}; no real user is involved."
            suppress = client.post(
                f"/radar-console/report-vote-integrity/users/{users['voter1']}/suppress",
                data={"csrf_token": csrf, "reason": suppression_reason},
                follow_redirects=False,
            )
            assert suppress.status_code == 303, suppress.text
            assert sqlite_scalar(
                "SELECT COUNT(*) FROM community_report_votes WHERE report_id=?", (target_id,)
            ) == 3
            assert sqlite_scalar(
                "SELECT COUNT(*) FROM community_report_votes WHERE user_id=?",
                (users["voter1"],),
            ) == 2
            assert sqlite_scalar(
                "SELECT COUNT(*) FROM community_report_votes WHERE user_id=? AND report_id=?",
                (users["voter1"], reports["rate1"]),
            ) == 1
            assert sqlite_scalar(
                "SELECT COUNT(*) FROM community_report_vote_suppressions WHERE user_id=?",
                (users["voter1"],),
            ) == 1
            after_suppress_page = client.get("/community")
            after_suppress_card = card_for(after_suppress_page.text, ids["target_body"])
            after_suppress_text = after_suppress_card.get_text(" ", strip=True).lower()
            assert "2 found this useful" not in after_suppress_text
            assert "3 found this useful" not in after_suppress_text
            suppressed_add = post_vote(
                client,
                user_id=users["voter1"],
                report_id=reports["rate1"],
                csrf=csrf,
            )
            assert suppressed_add.status_code == 403, suppressed_add.text
            audit_after_suppress = sqlite_rows(
                "SELECT previous_status,new_status,reason,actor,subject_text_snapshot "
                "FROM moderation_audit_events WHERE subject_type=? AND subject_id=? AND reason=? ORDER BY id",
                (ModerationSubjectType.COMMUNITY_REPORT_VOTE_ACCOUNT.value, users["voter1"], suppression_reason),
            )
            assert len(audit_after_suppress) == 1
            assert audit_after_suppress[0][1] == "suppressed"
            assert "Synthetic QA suppression reason" in audit_after_suppress[0][2]
            assert audit_after_suppress[0][3] == "admin:qa-vote-reviewer"

            restoration_reason = f"Synthetic QA restoration after review {ids['suffix']}."
            restore = client.post(
                f"/radar-console/report-vote-integrity/users/{users['voter1']}/restore",
                data={"csrf_token": csrf, "reason": restoration_reason},
                follow_redirects=False,
            )
            assert restore.status_code == 303, restore.text
            assert sqlite_scalar(
                "SELECT COUNT(*) FROM community_report_vote_suppressions WHERE user_id=?",
                (users["voter1"],),
            ) == 0
            audit_after_restore = sqlite_rows(
                "SELECT previous_status,new_status,reason FROM moderation_audit_events "
                "WHERE subject_type=? AND subject_id=? AND reason IN (?, ?) ORDER BY id",
                (
                    ModerationSubjectType.COMMUNITY_REPORT_VOTE_ACCOUNT.value,
                    users["voter1"],
                    suppression_reason,
                    restoration_reason,
                ),
            )
            assert len(audit_after_restore) == 2
            assert (audit_after_restore[1][0], audit_after_restore[1][1]) == ("suppressed", "restored")
            restored_page = client.get("/community")
            restored_card = card_for(restored_page.text, ids["target_body"])
            assert "3 found this useful" in restored_card.get_text(" ", strip=True)
            after_state = (
                sqlite_scalar("SELECT moderation_state FROM community_reports WHERE id=?", (target_id,)),
                sqlite_scalar("SELECT status FROM opportunities WHERE id=?", (ids["opportunity_id"],)),
                sqlite_scalar("SELECT COUNT(*) FROM risk_indicators WHERE opportunity_id=?", (ids["opportunity_id"],)),
            )
            assert after_state == before_state, (before_state, after_state)
            print("PASS — soft suppression/restoration is audited, preserves vote rows, and changes no moderation/opportunity/risk state")

            # Exercise account and IP limits with small test thresholds. The
            # configured production limits above are still asserted as 30/60 per hour.
            original_account_limit = report_votes_service.REPORT_VOTE_MAX_PER_ACCOUNT_PER_HOUR
            original_ip_limit = report_votes_service.REPORT_VOTE_MAX_PER_IP_PER_HOUR
            try:
                report_votes_service.REPORT_VOTE_MAX_PER_ACCOUNT_PER_HOUR = 2
                first = post_vote(client, user_id=users["rate"], report_id=reports["rate1"], csrf=csrf)
                second = post_vote(client, user_id=users["rate"], report_id=reports["rate2"], csrf=csrf)
                third = post_vote(client, user_id=users["rate"], report_id=reports["rate3"], csrf=csrf)
                assert first.status_code == second.status_code == 303
                assert third.status_code == 429

                report_votes_service.REPORT_VOTE_MAX_PER_ACCOUNT_PER_HOUR = original_account_limit
                report_votes_service.REPORT_VOTE_MAX_PER_IP_PER_HOUR = 2
                shared_ip = documentation_ip()
                ip_responses = [
                    post_vote(client, user_id=users[f"ip{index}"], report_id=reports[f"ip{index}"], csrf=csrf, ip=shared_ip)
                    for index in (1, 2, 3)
                ]
                assert [response.status_code for response in ip_responses] == [303, 303, 429]
            finally:
                report_votes_service.REPORT_VOTE_MAX_PER_ACCOUNT_PER_HOUR = original_account_limit
                report_votes_service.REPORT_VOTE_MAX_PER_IP_PER_HOUR = original_ip_limit
            print("PASS — per-account and per-IP hourly add limits are enforced without persisting IP keys")

            # Account deletion cascades vote and suppression rows in SQLite too;
            # the append-only audit events remain for decision history.
            deletion_vote = post_vote(
                client,
                user_id=users["delete"],
                report_id=reports["deletion"],
                csrf=csrf,
            )
            assert deletion_vote.status_code == 303, deletion_vote.text
            deletion_reason = f"Synthetic deletion cascade test {ids['suffix']}."
            deletion_suppression = client.post(
                f"/radar-console/report-vote-integrity/users/{users['delete']}/suppress",
                data={"csrf_token": csrf, "reason": deletion_reason},
                follow_redirects=False,
            )
            assert deletion_suppression.status_code == 303

            async def delete_qa_user() -> tuple[int, int, int, int]:
                async with async_session() as session:
                    fk_enabled = int((await session.execute(text("PRAGMA foreign_keys"))).scalar_one())
                    user = await session.get(User, users["delete"])
                    await session.delete(user)
                    await session.commit()
                    remaining_votes = int((await session.execute(
                        text("SELECT COUNT(*) FROM community_report_votes WHERE user_id=:uid"),
                        {"uid": users["delete"]},
                    )).scalar_one())
                    remaining_suppressions = int((await session.execute(
                        text("SELECT COUNT(*) FROM community_report_vote_suppressions WHERE user_id=:uid"),
                        {"uid": users["delete"]},
                    )).scalar_one())
                    remaining_audits = int((await session.execute(
                        text("SELECT COUNT(*) FROM moderation_audit_events WHERE subject_type=:kind AND subject_id=:uid AND reason=:reason"),
                        {
                            "kind": ModerationSubjectType.COMMUNITY_REPORT_VOTE_ACCOUNT.value,
                            "uid": users["delete"],
                            "reason": deletion_reason,
                        },
                    )).scalar_one())
                    return fk_enabled, remaining_votes, remaining_suppressions, remaining_audits

            fk_enabled, remaining_votes, remaining_suppressions, remaining_audits = asyncio.run(delete_qa_user())
            assert fk_enabled == 1
            assert remaining_votes == remaining_suppressions == 0
            assert remaining_audits == 1
            print("PASS — account deletion cascades votes/suppression while retaining the separate audit trail")

            assert_vote_schema()
    finally:
        app.dependency_overrides.clear()

    print(f"All isolated helpful-vote checks passed; synthetic data retained in {QA_DB}.")


if __name__ == "__main__":
    main()
