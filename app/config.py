from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration, read from env vars prefixed with PULSEWATCH_."""

    model_config = SettingsConfigDict(env_file=".env", env_prefix="PULSEWATCH_", extra="ignore")

    database_url: str = "sqlite:///./pulsewatch.db"
    secret_key: str = "dev-only-secret-change-me-in-production-0000"
    access_token_minutes: int = 60 * 24

    scheduler_enabled: bool = True
    scheduler_tick_seconds: float = 5.0
    max_concurrent_checks: int = 20
    result_retention_days: int = 90

    max_monitors_per_user: int = 25
    allow_private_targets: bool = False


settings = Settings()
