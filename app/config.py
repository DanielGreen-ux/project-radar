from email.utils import parseaddr
from urllib.parse import urlsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET_PLACEHOLDER = "dev-only-change-me"


class Settings(BaseSettings):
    app_name: str = "Radar"
    app_env: str = "development"
    secret_key: str = DEV_SECRET_PLACEHOLDER
    database_url: str = "sqlite+aiosqlite:///./project_radar.db"
    admin_url_prefix: str = "/radar-console"
    session_lifetime_hours: int = 12
    user_session_lifetime_hours: int = 12
    # Explicit public-only launch mode: public pages and the Checker remain live,
    # while ordinary-user accounts and account-required contributions are paused.
    accounts_enabled: bool = True
    # Separate, default-off gate for the positive-only community helpful-vote feature.
    # Voting is unavailable unless ordinary accounts are also enabled.
    community_votes_enabled: bool = False

    # SMTP is provider-neutral. Production account recovery requires a verified
    # sender and a stable public URL when ordinary-user accounts are enabled.
    smtp_host: str = ""
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_starttls: bool = True
    email_from: str = ""
    public_base_url: str = ""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @field_validator("database_url")
    @classmethod
    def _normalise_database_url(cls, value: str) -> str:
        """
        Accept the URL forms hosting providers actually hand out.

        Hosting providers commonly give you `postgres://...` or
        `postgresql://...`. Use SQLAlchemy's psycopg 3 dialect for both; with
        `create_async_engine`, SQLAlchemy selects its async implementation and
        preserves libpq options such as Neon TLS and channel-binding settings.
        """
        url = (value or "").strip()
        if url.startswith("postgres://"):
            url = "postgresql+psycopg://" + url[len("postgres://"):]
        elif url.startswith("postgresql://"):
            url = "postgresql+psycopg://" + url[len("postgresql://"):]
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

        SECRET_KEY signs admin/user sessions and CSRF tokens and salts stored IP
        hashes. Falling back to a known default would let anyone forge sessions.
        """
        if self.community_votes_enabled and not self.accounts_enabled:
            raise RuntimeError(
                "COMMUNITY_VOTES_ENABLED requires ACCOUNTS_ENABLED=true. "
                "Keep the votes flag false while accounts are disabled."
            )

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
                "  postgresql+psycopg://user:password@host:5432/dbname"
            )

        # User account email is required only when ordinary-user accounts are enabled.
        # The explicit public-only mode leaves admin security, PostgreSQL, and the
        # production SECRET_KEY requirements unchanged.
        if self.is_production and self.accounts_enabled:
            missing_mail = [
                name for name, value in (
                    ("SMTP_HOST", self.smtp_host),
                    ("SMTP_USERNAME", self.smtp_username),
                    ("SMTP_PASSWORD", self.smtp_password),
                    ("EMAIL_FROM", self.email_from),
                    ("PUBLIC_BASE_URL", self.public_base_url),
                ) if not value.strip()
            ]
            if missing_mail:
                raise RuntimeError(
                    "Account recovery email is part of the production account feature. "
                    "Configure these settings before production startup: "
                    + ", ".join(missing_mail)
                )
            public_url = urlsplit(self.public_base_url.strip())
            try:
                public_url.port
            except ValueError as exc:
                raise RuntimeError("PUBLIC_BASE_URL has an invalid port.") from exc
            if (
                public_url.scheme.lower() != "https"
                or not public_url.hostname
                or public_url.username
                or public_url.password
                or public_url.path not in {"", "/"}
                or public_url.query
                or public_url.fragment
            ):
                raise RuntimeError(
                    "PUBLIC_BASE_URL must be an HTTPS origin without credentials, path, "
                    "query, or fragment (for example, https://radar.example)."
                )
            email_from = self.email_from.strip()
            sender_address = parseaddr(email_from)[1]
            local_part, separator, domain = sender_address.rpartition("@")
            if (
                any(char in email_from for char in "\r\n")
                or not separator
                or not local_part
                or "." not in domain
                or any(char.isspace() for char in sender_address)
            ):
                raise RuntimeError("EMAIL_FROM must be a valid email address or display-name address.")
            if not self.smtp_starttls:
                raise RuntimeError(
                    "SMTP_STARTTLS must be enabled in production to protect account-email credentials."
                )


settings = Settings()
