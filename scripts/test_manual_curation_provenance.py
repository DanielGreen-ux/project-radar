"""Offline coverage for manual official-source provenance and opt-in favicons.

Uses an in-memory SQLite database and a mocked favicon helper. No external
network request or production database is contacted.
"""
import asyncio
from datetime import datetime, timezone
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel

from app.config import settings
from app.database import get_session
from app.main import app
from app.models import AdminUser, Opportunity, Source, SourceType, VerificationStatus
from app.models.types import utcnow
from app.routes import admin as admin_routes
from app.services.auth import current_admin
from app.services.csrf import CSRF_COOKIE_NAME, create_csrf_nonce, generate_csrf_token


async def main() -> None:
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    sessions = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with engine.begin() as connection:
        await connection.run_sync(SQLModel.metadata.create_all)

    original_favicon_fetch = admin_routes.fetch_favicon
    favicon_calls: list[str] = []

    async def fake_fetch_favicon(url: str) -> str:
        favicon_calls.append(url)
        return "https://icons.example.test/mock-favicon.png"

    admin_routes.fetch_favicon = fake_fetch_favicon

    async def override_session():
        async with sessions() as session:
            yield session

    previous_overrides = dict(app.dependency_overrides)
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[current_admin] = lambda: AdminUser(
        id=1, username="curation-admin", password_hash="unused"
    )

    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            nonce = create_csrf_nonce()
            client.cookies.set(CSRF_COOKIE_NAME, nonce)
            csrf_token = generate_csrf_token(nonce)
            today = datetime.now(timezone.utc).date().isoformat()
            base_url = settings.admin_url_prefix

            new_form = await client.get(f"{base_url}/opportunities/new")
            assert new_form.status_code == 200, new_form.text[:500]
            assert 'name="source_name"' in new_form.text
            assert 'name="source_last_checked_date"' in new_form.text
            favicon_checkbox = new_form.text.split('name="fetch_favicon_on_save"', 1)[1].split(">", 1)[0]
            assert "checked" not in favicon_checkbox

            # Incomplete provenance is rejected before saving.
            invalid = await client.post(
                f"{base_url}/opportunities/new",
                data={
                    "csrf_token": csrf_token,
                    "name": "Incomplete source record",
                    "description": "This should not be saved.",
                    "official_url": "https://agency.gov.ng/programme",
                    "source_name": "Agency Portal",
                },
            )
            assert invalid.status_code == 400
            assert "Provide the official source name, URL, and last-checked date together" in invalid.text
            assert not favicon_calls

            # Complete source provenance creates a Source row while retaining
            # the opportunity's independent UNVERIFIED state. Favicon stays off.
            created = await client.post(
                f"{base_url}/opportunities/new",
                data={
                    "csrf_token": csrf_token,
                    "name": "Nigeria Scholarship Test",
                    "description": "A manually reviewed official announcement.",
                    "official_url": "https://agency.gov.ng/scholarship",
                    "source_name": "National Education Agency",
                    "source_last_checked_date": today,
                    "status": "needs_verification",
                    "verification_status": "unverified",
                },
            )
            assert created.status_code == 303, created.text[:500]
            edit_location = created.headers["location"]
            opportunity_id = int(edit_location.split("/opportunities/")[1].split("/")[0])

            async with sessions() as session:
                opportunity = await session.get(Opportunity, opportunity_id)
                assert opportunity is not None
                assert opportunity.verification_status == VerificationStatus.UNVERIFIED
                assert opportunity.official_url == "https://agency.gov.ng/scholarship"
                source_rows = (
                    await session.execute(
                        select(Source).where(Source.opportunity_id == opportunity_id)
                    )
                ).scalars().all()
                assert len(source_rows) == 1
                source = source_rows[0]
                assert source.source_type == SourceType.OFFICIAL
                assert source.title == "National Education Agency"
                assert source.url == opportunity.official_url
                assert source.is_verified is True
                assert source.last_checked_at is not None
                assert source.last_checked_at.date().isoformat() == today
                assert opportunity.icon_url is None

            assert not favicon_calls
            public_page = await client.get("/opportunities/nigeria-scholarship-test")
            assert public_page.status_code == 200, public_page.text[:500]
            assert "National Education Agency" in public_page.text
            assert "https://agency.gov.ng/scholarship" in public_page.text
            checked_display = datetime.now(timezone.utc).date().strftime("%b %d, %Y")
            assert f"Checked {checked_display}" in public_page.text

            # The edit form loads and updates source provenance without creating
            # a duplicate official-source row or changing the review verdict.
            edit_form = await client.get(edit_location)
            assert edit_form.status_code == 200
            assert 'value="National Education Agency"' in edit_form.text
            assert f'value="{today}"' in edit_form.text
            updated_date = today
            update = await client.post(
                f"{base_url}/opportunities/{opportunity_id}/edit",
                data={
                    "csrf_token": csrf_token,
                    "name": "Nigeria Scholarship Test",
                    "slug": "nigeria-scholarship-test",
                    "description": "A manually reviewed official announcement.",
                    "official_url": "https://agency.gov.ng/scholarship",
                    "source_name": "National Education Agency — Scholarships",
                    "source_last_checked_date": updated_date,
                    "status": "needs_verification",
                    "verification_status": "unverified",
                },
            )
            assert update.status_code == 303, update.text[:500]
            async with sessions() as session:
                source_count = int(
                    (
                        await session.execute(
                            select(func.count(Source.id)).where(
                                Source.opportunity_id == opportunity_id,
                                Source.source_type == SourceType.OFFICIAL,
                            )
                        )
                    ).scalar_one()
                )
                source = (
                    await session.execute(
                        select(Source).where(
                            Source.opportunity_id == opportunity_id,
                            Source.source_type == SourceType.OFFICIAL,
                        )
                    )
                ).scalars().one()
                opportunity = await session.get(Opportunity, opportunity_id)
                assert source_count == 1
                assert source.title == "National Education Agency — Scholarships"
                assert source.url == opportunity.official_url
                assert source.last_checked_at.date().isoformat() == updated_date
                assert opportunity.verification_status == VerificationStatus.UNVERIFIED

            assert not favicon_calls

            # A favicon request occurs only when the explicit checkbox is set.
            opt_in = await client.post(
                f"{base_url}/opportunities/new",
                data={
                    "csrf_token": csrf_token,
                    "name": "Favicon Opt-in Test",
                    "description": "A local-only form test.",
                    "official_url": "https://agency.gov.ng/another-programme",
                    "fetch_favicon_on_save": "1",
                },
            )
            assert opt_in.status_code == 303, opt_in.text[:500]
            assert favicon_calls == ["https://agency.gov.ng/another-programme"]
            second_id = int(opt_in.headers["location"].split("/opportunities/")[1].split("/")[0])
            async with sessions() as session:
                opt_in_opportunity = await session.get(Opportunity, second_id)
                assert opt_in_opportunity.icon_url == "https://icons.example.test/mock-favicon.png"

    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)
        admin_routes.fetch_favicon = original_favicon_fetch
        await engine.dispose()

    print("PASS: manual source name/URL/check-date records persist and render; opportunity review status is preserved; favicon fetch is opt-in and mocked.")


if __name__ == "__main__":
    asyncio.run(main())
