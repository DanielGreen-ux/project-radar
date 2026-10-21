from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Radar"
    app_env: str = "development"
    secret_key: str = "dev-only-change-me"
    database_url: str = "sqlite+aiosqlite:///./project_radar.db"
    admin_url_prefix: str = "/radar-console"
    session_lifetime_hours: int = 12

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()