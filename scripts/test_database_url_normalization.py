"""Offline checks for provider PostgreSQL URL normalization."""
import asyncio
import unittest

from sqlalchemy.ext.asyncio import create_async_engine

from app.config import Settings


class DatabaseURLNormalizationTests(unittest.TestCase):
    def test_postgres_scheme_uses_async_psycopg_and_preserves_neon_options(self):
        raw = (
            "postgresql://radar_user:fake_password@db.example.invalid/radar_staging"
            "?sslmode=require&channel_binding=require"
        )
        expected = (
            "postgresql+psycopg://radar_user:fake_password@db.example.invalid/radar_staging"
            "?sslmode=require&channel_binding=require"
        )
        self.assertEqual(Settings(database_url=raw).database_url, expected)

        engine = create_async_engine(expected)
        try:
            self.assertTrue(engine.sync_engine.dialect.is_async)
            self.assertEqual(engine.sync_engine.dialect.driver, "psycopg")
            self.assertEqual(engine.sync_engine.url.query["sslmode"], "require")
            self.assertEqual(engine.sync_engine.url.query["channel_binding"], "require")
        finally:
            asyncio.run(engine.dispose())

    def test_legacy_postgres_scheme_uses_async_psycopg(self):
        self.assertEqual(
            Settings(database_url="postgres://user:pass@db.example.invalid/radar").database_url,
            "postgresql+psycopg://user:pass@db.example.invalid/radar",
        )

    def test_sqlite_url_remains_unchanged(self):
        local_url = "sqlite+aiosqlite:///./project_radar.db"
        self.assertEqual(Settings(database_url=local_url).database_url, local_url)

    def test_explicit_driver_url_is_left_unchanged(self):
        explicit_url = "postgresql+asyncpg://user:pass@db.example.invalid/radar"
        self.assertEqual(Settings(database_url=explicit_url).database_url, explicit_url)


if __name__ == "__main__":
    unittest.main()
