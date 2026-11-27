from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    database_url: str | None = None
    database_migration_url: str | None = None
    database_path: Path = Path("data.db")
    audit_database_path: Path = Path("audit.db")
    backup_dir: Path = Path("backups")
    backup_retention_days: int = 30
    display_timezone: str = "Asia/Kolkata"
    standard_workday_hours: float = 8.0
    session_secret: str = Field(default="development-only-change-me-32-bytes")
    allowed_email_domain: str = "pfizer.com"
    lockout_threshold: int = 10
    lockout_minutes: int = 30
    login_ip_failure_limit: int = Field(default=60, ge=1)
    login_ip_window_minutes: int = Field(default=15, ge=1)
    session_idle_timeout_minutes: int = Field(default=60, ge=1)
    activity_retention_days: int = 30
    archive_dir: Path = Path("archive")
    allowed_client_networks: str = ""
    max_request_bytes: int = 1_048_576
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
