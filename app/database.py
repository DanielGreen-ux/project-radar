import logging

from sqlmodel import SQLModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

from app.config import settings

logger = logging.getLogger(__name__)

# Import all models so SQLModel.metadata knows about them
import app.models # noqa: F401
engine = create_async_engine(settings.database_url, echo=False, future=True)

async_session = sessionmaker(
    engine, class_=AsyncSession, expire_on_commit=False
)


async def _assert_migrations_applied() -> None:
    """Refuse to serve traffic against an unmigrated schema.

    In production the schema is owned by Alembic. create_all() is deliberately
    not used there: it would create missing tables but never alter existing
    ones, which is exactly how `verified_at` went missing from a dev database
    and had to be patched in with a stopgap ALTER.
    """
    try:
        async with engine.connect() as conn:
            current = (
                await conn.execute(text("SELECT version_num FROM alembic_version"))
            ).scalar_one_or_none()
    except Exception as exc:  # table missing, wrong database, unreachable
        raise RuntimeError(
            "The database has no Alembic version recorded, so its schema cannot be "
            "trusted. Run `alembic upgrade head` against DATABASE_URL before starting "
            "the application in production."
        ) from exc
    if not current:
        raise RuntimeError(
            "alembic_version is empty — run `alembic upgrade head` before starting."
        )
    logger.info("Database schema at Alembic revision %s", current)


async def init_db() -> None:
    """Development convenience only — production runs migrations instead."""
    if settings.is_production:
        await _assert_migrations_applied()
        return
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)


async def get_session() -> AsyncSession:
    async with async_session() as session:
        yield session
