from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET_PLACEHOLDER = "dev-only-change-me"


class Settings(BaseSettings):
    app_name: str = "Radar"
    app_env: str = "development"
    secret_key: str = DEV_SECRET_PLACEHOLDER
    database_url: str = "sqlite+aiosqlite:///./project_radar.db"
    admin_url_prefix: str = "/radar-console"
    session_lifetime_hours: int = 12

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @field_validator("database_url")
    @classmethod
    def _normalise_database_url(cls, value: str) -> str:
        """
        Accept the URL forms hosting providers actually hand out.

        Render, Railway, Heroku and friends give you `postgres://...` or
        `postgresql://...`, neither of which SQLAlchemy's async engine accepts:
        the first is not a known dialect and the second silently picks the
        synchronous psycopg2 driver. Both become postgresql+asyncpg.
        """
        url = (value or "").strip()
        if url.startswith("postgres://"):
            url = "postgresql+asyncpg://" + url[len("postgres://"):]
        elif url.startswith("postgresql://"):
            url = "postgresql+asyncpg://" + url[len("postgresql://"):]
        return url

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() in {"production", "prod"}

    @property
    def is_postgres(self) -> bool:
        return self.database_url.startswith("postgresql")

    def validate_for_runtime(self) -> None:
        """
        Refuse to start in production with a missing or placeholder SECRET_KEY.

        SECRET_KEY signs admin session cookies. Falling back to a known default
        would let anyone forge an admin session, so this fails loudly instead.
        """
        if self.is_production and (
            not self.secret_key
            or self.secret_key == DEV_SECRET_PLACEHOLDER
            or len(self.secret_key) < 32
        ):
            raise RuntimeError(
                "SECRET_KEY is missing, still the development placeholder, or shorter "
                "than 32 characters. Set a real value before running in production:\n"
                '  python -c "import secrets; print(secrets.token_urlsafe(48))"'
            )

        # A SQLite file on a platform with an ephemeral filesystem means every
        # deploy and every restart silently empties the database. Refuse rather
        # than discover it after the fact.
        if self.is_production and self.database_url.startswith("sqlite"):
            raise RuntimeError(
                "DATABASE_URL still points at SQLite while APP_ENV is production. "
                "Most hosts discard the local filesystem, so the database would "
                "reset on every deploy. Set DATABASE_URL to a PostgreSQL URL:\n"
                "  postgresql+asyncpg://user:password@host:5432/dbname"
            )


settings = Settings()
