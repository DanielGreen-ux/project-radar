"""Isolated end-to-end QA for Phase 5 tool-suggestion review.

Run from the repository root with:
    ./.venv/bin/python scripts/test_tool_suggestion_review.py

This script uses only qa_tool_suggestions_phase5.db, applies migrations there,
and retains synthetic QA rows. It never opens, resets, or cleans project_radar.db
or any other local/production database.
"""
import asyncio
import os
import sqlite3
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

QA_DB = Path("qa_tool_suggestions_phase5.db")
os.environ["APP_ENV"] = "development"
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{QA_DB.as_posix()}"
os.environ["SECRET_KEY"] = "qa-only-tool-suggestions-key-never-use-in-production"
os.environ["ACCOUNTS_ENABLED"] = "false"
os.environ["COMMUNITY_VOTES_ENABLED"] = "false"
os.environ["SMTP_HOST"] = ""
os.environ["SMTP_USERNAME"] = ""
os.environ["SMTP_PASSWORD"] = ""
os.environ["EMAIL_FROM"] = ""
os.environ["PUBLIC_BASE_URL"] = ""

from fastapi.testclient import TestClient

from app.config import settings
from app.database import async_session, engine
from app.main import app
from app.models import AdminUser, ToolSuggestion
from app.models.types import utcnow
from app.services.auth import COOKIE_NAME, create_session_token
from app.services.csrf import CSRF_COOKIE_NAME, create_csrf_nonce, generate_csrf_token


def sqlite_rows(query: str, params: tuple = ()) -> list[tuple]:
    with sqlite3.connect(QA_DB) as connection:
        return connection.execute(query, params).fetchall()


def sqlite_scalar(query: str, params: tuple = ()):
    rows = sqlite_rows(query, params)
    return rows[0][0] if rows else None


async def seed_suggestions() -> dict[str, int | str]:
    suffix = uuid4().hex[:12]
    now = utcnow()
    reviewer = AdminUser(
        username=f"qa-tool-reviewer-{suffix}",
        password_hash="not-used-by-isolated-review-test",
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    pending = ToolSuggestion(
        user_id=None,
        tool_name=f"Synthetic Phase 5 request {suffix}",
        category="developer",
        description=f"Synthetic description for isolated review QA {suffix}.",
        reason="Synthetic reason only; not a real product request.",
        reference_url="https://example.test/qa-tool-suggestion",
        email=f"qa-{suffix}@example.test",
        status="pending",
        ip_hash=f"synthetic-ip-hash-{suffix}",
        user_agent="Synthetic QA only",
        created_at=now,
    )
    under_review = ToolSuggestion(
        user_id=None,
        tool_name=f"Synthetic already-reviewed request {suffix}",
        category="conversions",
        description=f"Another synthetic request for filter QA {suffix}.",
        status="under_review",
        ip_hash=f"synthetic-ip-hash-2-{suffix}",
        user_agent="Synthetic QA only",
        created_at=now,
    )
    async with async_session() as session:
        session.add_all([reviewer, pending, under_review])
        await session.commit()
        await session.refresh(reviewer)
        await session.refresh(pending)
        await session.refresh(under_review)
        ids = {
            "pending": int(pending.id),
            "under_review": int(under_review.id),
            "reviewer_id": int(reviewer.id),
            "reviewer_username": reviewer.username,
            "suffix": suffix,
        }
    await engine.dispose()
    return ids


def assert_schema() -> None:
    columns = {row[1] for row in sqlite_rows("PRAGMA table_info(tool_suggestions)")}
    required = {"admin_note", "handled_by", "updated_at"}
    assert required.issubset(columns), f"Missing review columns: {required - columns}"


def main() -> None:
    nonce = create_csrf_nonce()
    csrf = generate_csrf_token(nonce)
    try:
        with TestClient(app) as client:
            # Development startup applies the Alembic chain to the isolated QA DB.
            ids = asyncio.run(seed_suggestions())
            assert_schema()

            unauthenticated = client.get(
                f"{settings.admin_url_prefix}/tool-suggestions",
                follow_redirects=False,
            )
            assert unauthenticated.status_code == 303
            assert unauthenticated.headers.get("location", "").endswith("/login")
            print("PASS — tool-suggestion review requires an admin session")

            client.cookies.set(
                COOKIE_NAME,
                create_session_token(ids["reviewer_id"], ids["reviewer_username"]),
                path="/",
            )
            client.cookies.set(CSRF_COOKIE_NAME, nonce, path="/")
            dashboard = client.get(f"{settings.admin_url_prefix}/")
            assert dashboard.status_code == 200, dashboard.text
            assert "Pending tool suggestions" in dashboard.text
            pending_url = f"{settings.admin_url_prefix}/tool-suggestions?status=pending"
            pending_page = client.get(pending_url)
            assert pending_page.status_code == 200, pending_page.text
            pending_name = f"Synthetic Phase 5 request {ids['suffix']}"
            assert pending_name in pending_page.text
            assert "Tool suggestions" in pending_page.text
            pending_count = sqlite_scalar("SELECT COUNT(*) FROM tool_suggestions WHERE status='pending'")
            assert f'aria-label="{pending_count} pending tool suggestions"' in pending_page.text
            assert f"{settings.admin_url_prefix}/tool-suggestions/{ids['pending']}/update" in pending_page.text
            print("PASS — admin queue renders pending items, filters, and the pending badge")

            no_csrf = client.post(
                f"{settings.admin_url_prefix}/tool-suggestions/{ids['pending']}/update",
                data={"status": "planned", "admin_note": "Synthetic note"},
                follow_redirects=False,
            )
            assert no_csrf.status_code == 403, no_csrf.text

            invalid_status = client.post(
                f"{settings.admin_url_prefix}/tool-suggestions/{ids['pending']}/update",
                data={"csrf_token": csrf, "status": "publish_automatically", "admin_note": ""},
                follow_redirects=False,
            )
            assert invalid_status.status_code == 400, invalid_status.text
            assert sqlite_scalar(
                "SELECT status FROM tool_suggestions WHERE id=?", (ids["pending"],)
            ) == "pending"
            print("PASS — state changes require CSRF and reject unknown statuses without mutation")

            too_long_note = "x" * 2001
            too_long = client.post(
                f"{settings.admin_url_prefix}/tool-suggestions/{ids['pending']}/update",
                data={
                    "csrf_token": csrf,
                    "status": "planned",
                    "admin_note": too_long_note,
                    "return_status": "pending",
                },
                follow_redirects=False,
            )
            assert too_long.status_code == 303
            assert "error=note_too_long" in too_long.headers["location"]
            assert sqlite_scalar(
                "SELECT status FROM tool_suggestions WHERE id=?", (ids["pending"],)
            ) == "pending"
            print("PASS — internal notes are bounded and rejected safely when oversized")

            updated = client.post(
                f"{settings.admin_url_prefix}/tool-suggestions/{ids['pending']}/update",
                data={
                    "csrf_token": csrf,
                    "status": "in_dev",
                    "admin_note": "Synthetic internal QA note; replaceable and not user-visible.",
                    "return_status": "pending",
                },
                follow_redirects=False,
            )
            assert updated.status_code == 303, updated.text
            assert "status=all" in updated.headers["location"]
            row = sqlite_rows(
                "SELECT status, admin_note, handled_by, updated_at FROM tool_suggestions WHERE id=?",
                (ids["pending"],),
            )[0]
            assert row[0] == "in_dev"
            assert row[1] == "Synthetic internal QA note; replaceable and not user-visible."
            assert row[2] == ids["reviewer_username"]
            assert row[3]
            print("PASS — status, internal note, reviewer, and update time persist")

            all_page = client.get(updated.headers["location"])
            assert all_page.status_code == 200
            assert "In development" in all_page.text
            assert "Synthetic internal QA note; replaceable and not user-visible." in all_page.text
            assert f"Suggestion #{ids['pending']} was updated." in all_page.text
            pending_after = client.get(pending_url)
            assert pending_name not in pending_after.text
            under_review_page = client.get(
                f"{settings.admin_url_prefix}/tool-suggestions?status=under_review"
            )
            assert f"Synthetic already-reviewed request {ids['suffix']}" in under_review_page.text
            print("PASS — status filters and update confirmation reflect the saved review")

            public_tools = client.get("/tools")
            assert public_tools.status_code == 200
            assert "Synthetic internal QA note; replaceable and not user-visible." not in public_tools.text
            assert pending_name not in public_tools.text
            assert sqlite_scalar(
                "SELECT COUNT(*) FROM tool_suggestions WHERE id=?", (ids["pending"],)
            ) == 1
            print("PASS — tool suggestions and internal review notes remain private; no automatic tool creation")

    finally:
        app.dependency_overrides.clear()

    print(f"All isolated tool-suggestion review checks passed; synthetic data retained in {QA_DB}.")


if __name__ == "__main__":
    main()
