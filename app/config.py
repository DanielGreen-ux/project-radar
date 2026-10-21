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

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() in {"production", "prod"}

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


settings = Settings()
