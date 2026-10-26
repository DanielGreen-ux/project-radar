"""Isolated smoke test for the reversible public-only launch mode.

Run from the repository root with:
    python scripts/test_public_only_mode.py

This creates and retains qa_public_only_mode.db. It does not open or clean any
existing project, QA, or user database. The test registers one synthetic account,
pauses account features, and confirms the same account is still usable afterward.
"""
import os
import sqlite3
import sys
from pathlib import Path
from uuid import uuid4

# Make the repository root importable when run as `python scripts/...`.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Force this script onto a dedicated development database before importing app modules.
os.environ["APP_ENV"] = "development"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///./qa_public_only_mode.db"
os.environ["SECRET_KEY"] = "qa-only-public-mode-key-not-for-production"
os.environ["ACCOUNTS_ENABLED"] = "true"
os.environ["SMTP_HOST"] = ""
os.environ["SMTP_USERNAME"] = ""
os.environ["SMTP_PASSWORD"] = ""
os.environ["EMAIL_FROM"] = ""
os.environ["PUBLIC_BASE_URL"] = ""

from bs4 import BeautifulSoup
from fastapi.testclient import TestClient

from app.config import Settings, settings
from app.main import app


def qa_row_count(table: str) -> int:
    allowed = {"users", "account_tokens", "submissions", "community_reports", "tool_suggestions"}
    if table not in allowed:
        raise ValueError("Unexpected QA table")
    with sqlite3.connect("qa_public_only_mode.db") as connection:
        return connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def check_production_configuration() -> None:
    base = {
        "app_env": "production",
        "secret_key": "x" * 48,
        "database_url": "postgresql+asyncpg://qa:qa@localhost/qa",
        "smtp_host": "",
        "smtp_username": "",
        "smtp_password": "",
        "smtp_starttls": True,
        "email_from": "",
        "public_base_url": "",
    }
    Settings(**base, accounts_enabled=False).validate_for_runtime()
    try:
        Settings(**base, accounts_enabled=True).validate_for_runtime()
    except RuntimeError as exc:
        assert "SMTP_HOST" in str(exc)
    else:
        raise AssertionError("Account-enabled production must still require SMTP settings")


def main() -> None:
    check_production_configuration()
    print("PASS — production public-only mode permits no SMTP; account-enabled mode still requires SMTP")

    with TestClient(app) as client:
        # Register a real synthetic account while enabled, proving the record is
        # present before the mode is toggled. This QA database is isolated/retained.
        register_page = client.get("/account/register", headers={"accept": "text/html"})
        assert register_page.status_code == 200
        csrf = BeautifulSoup(register_page.text, "html.parser").find(
            "input", {"name": "csrf_token"}
        )["value"]
        email = f"qa-public-only-{uuid4().hex[:12]}@example.test"
        registered = client.post(
            "/account/register",
            data={
                "csrf_token": csrf,
                "next": "/",
                "website": "",
                "email": email,
                "display_name": "Public mode QA",
                "password": "Radar-QA-public-mode-2026!",
                "password_confirm": "Radar-QA-public-mode-2026!",
            },
            headers={"accept": "text/html"},
            follow_redirects=False,
        )
        assert registered.status_code == 303, registered.text
        assert "radar_user_session" in client.cookies
        print("PASS — account can be created while accounts are enabled")

        baseline_counts = {
            table: qa_row_count(table)
            for table in ("users", "account_tokens", "submissions", "community_reports", "tool_suggestions")
        }
        settings.accounts_enabled = False

        # Public browsing, Checker, and admin sign-in remain available; the public
        # shell no longer advertises account actions.
        home = client.get("/")
        assert home.status_code == 200
        assert "Sign-ups opening soon" in home.text
        assert "Accounts paused" not in home.text
        assert "/account/login" not in home.text
        assert "/account/register" not in home.text
        assert client.get("/checker").status_code == 200
        admin_login = client.get(f"{settings.admin_url_prefix}/login")
        assert admin_login.status_code == 200
        print("PASS — public homepage, Checker, and admin login remain available without account links")

        # Direct account URLs are blocked with a human-readable 503 page.
        for path in (
            "/account/register",
            "/account/login",
            "/account/forgot-password",
            "/account",
        ):
            response = client.get(path, headers={"accept": "text/html"})
            assert response.status_code == 503, (path, response.status_code)
            assert "Account access is temporarily paused" in response.text

        blocked_registration = client.post(
            "/account/register",
            data={"email": "blocked@example.test", "password": "not-written"},
            headers={"accept": "text/html"},
        )
        assert blocked_registration.status_code == 503
        assert client.get("/feedback/sent", headers={"accept": "text/html"}).status_code == 503

        # Public contribution UI is clear, with no dangling sign-up/login links.
        feedback = client.get("/feedback?kind=opportunity")
        assert feedback.status_code == 200
        assert "Contributions are temporarily paused" in feedback.text
        assert "/account/register" not in feedback.text
        assert "/account/login" not in feedback.text

        tools = client.get("/tools")
        assert tools.status_code == 200
        assert "Tool suggestions paused" in tools.text
        assert "/account/register" not in tools.text
        assert "/account/login" not in tools.text

        # A previously authenticated account cookie does not bypass the mode.
        blocked_feedback = client.post(
            "/feedback",
            data={"kind": "opportunity", "body": "A valid-looking test contribution."},
            headers={"accept": "text/html"},
        )
        assert blocked_feedback.status_code == 503
        assert "Account access is temporarily paused" in blocked_feedback.text

        report = client.post(
            "/api/reports",
            json={
                "opportunity_id": 1,
                "report_type": "other",
                "body": "A valid-looking community report for the QA gate.",
            },
        )
        assert report.status_code == 503, report.text

        tool_suggestion = client.post(
            "/api/tool-suggestions",
            json={"description": "A valid-looking tool suggestion for this QA gate."},
        )
        assert tool_suggestion.status_code == 503, tool_suggestion.text
        assert client.get("/").status_code == 200
        assert client.get("/checker").status_code == 200
        assert client.get(f"{settings.admin_url_prefix}/login").status_code == 200
        assert {
            table: qa_row_count(table) for table in baseline_counts
        } == baseline_counts
        print("PASS — account routes and account-required contribution writes are blocked without adding rows; public and admin surfaces remain available")

        # Re-enable without touching the database: the existing session and profile return.
        settings.accounts_enabled = True
        profile = client.get("/account", headers={"accept": "text/html"})
        assert profile.status_code == 200
        assert email in profile.text
        print("PASS — re-enabling accounts restores the existing account; no record was deleted")

    print("PASS — public-only mode checks complete; qa_public_only_mode.db was retained")


if __name__ == "__main__":
    main()
