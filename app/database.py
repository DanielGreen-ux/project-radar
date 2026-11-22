import asyncio
import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

from app.config import settings

logger = logging.getLogger(__name__)

# Import all models so SQLModel.metadata is available to Alembic autogenerate.
import app.models  # noqa: F401

if settings.database_url.startswith("sqlite"):
    # Local file database: no server to time connections out, and the
    # SQLite test suite relies on this exact form.
    engine = create_async_engine(settings.database_url, echo=False, future=True)
else:
    # A long-running container keeps this pool alive for days. The database
    # server closes connections it considers idle, so verify one is still
    # usable before handing it to a request, and retire old ones first.
    # Without both settings the first request after an idle spell fails with
    # "connection is closed" before it reaches a single query.
    engine = create_async_engine(
        settings.database_url,
        echo=False,
        future=True,
        pool_pre_ping=True,
        pool_recycle=300,
        pool_size=5,
        max_overflow=5,
    )

if settings.database_url.startswith("sqlite"):
    @event.listens_for(engine.sync_engine, "connect")
    def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
        """Make declared ON DELETE rules work in local SQLite as in production DBs."""
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
        finally:
            cursor.close()


async_session = sessionmaker(
    engine, class_=AsyncSession, expire_on_commit=False
)


def _upgrade_development_schema() -> None:
    """Run the same versioned migrations in development as production."""
    config_path = Path(__file__).resolve().parent.parent / "alembic.ini"
    config = Config(str(config_path))
    command.upgrade(config, "head")


async def _assert_migrations_applied() -> None:
    """Refuse to serve production traffic against an unversioned schema."""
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
    """Apply Alembic migrations in development; production uses its pre-deploy step."""
    if settings.is_production:
        await _assert_migrations_applied()
        return

    # Running create_all() here used to create tables ahead of Alembic. Later
    # upgrades then failed with "table already exists", while create_all could
    # never add columns to old tables. Use the versioned migration chain instead.
    # Run it in a worker thread because Alembic's async env starts its own loop.
    await asyncio.to_thread(_upgrade_development_schema)


async def get_session() -> AsyncSession:
    async with async_session() as session:
        yield session
