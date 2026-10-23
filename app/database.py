from sqlmodel import SQLModel
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

from app.config import settings

# Import all models so SQLModel.metadata knows about them
import app.models # noqa: F401
engine = create_async_engine(settings.database_url, echo=False, future=True)

async_session = sessionmaker(
    engine, class_=AsyncSession, expire_on_commit=False
)


# Columns added after a table was first created. create_all() never ALTERs an
# existing table, so without this a dev database silently misses new fields.
# Stopgap only: the PostgreSQL session replaces this with Alembic.
_ADDED_COLUMNS = {
    "opportunities": {"verified_at": "DATETIME"},
}


def _apply_column_upgrades(sync_conn) -> None:
    from sqlalchemy import inspect

    inspector = inspect(sync_conn)
    for table, columns in _ADDED_COLUMNS.items():
        if not inspector.has_table(table):
            continue
        existing = {c["name"] for c in inspector.get_columns(table)}
        for name, ddl in columns.items():
            if name not in existing:
                sync_conn.exec_driver_sql(
                    f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"
                )


async def init_db() -> None:
    """Create tables for MVP. Alembic will handle migrations later."""
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
        await conn.run_sync(_apply_column_upgrades)


async def get_session() -> AsyncSession:
    async with async_session() as session:
        yield session