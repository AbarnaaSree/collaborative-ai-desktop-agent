
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


# Locate the backend directory
BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    APP_NAME: str = "Collaborative AI Desktop Agent"
    APP_ENV: str = "development"

    DATABASE_URL: str = "sqlite:///./agent_platform.db"

    OPENROUTER_API_KEY: SecretStr = SecretStr("")
    OPENROUTER_MODEL: str = "openrouter/free"
    OPENROUTER_HTTP_REFERER: str = ""

    AGENT_HEARTBEAT_INTERVAL_SECONDS: int = 30
    AGENT_HEARTBEAT_TIMEOUT_SECONDS: int = 90

    HEALTH_CHECK_TIMEOUT_SECONDS: float = Field(default=2.0, gt=0, le=30)
    AGENT_MONITOR_HEALTH_MAX_AGE_SECONDS: int = Field(default=90, ge=1)
    SESSION_RECOVERY_INTERVAL_SECONDS: int = Field(default=5, ge=1)
    SESSION_RECOVERY_HEALTH_MAX_AGE_SECONDS: int = Field(default=30, ge=1)
    SHUTDOWN_GRACE_SECONDS: float = Field(default=10.0, gt=0, le=120)

    METRICS_RETENTION_DAYS: int = Field(default=90, ge=1, le=36500)
    PROCESS_SNAPSHOT_RETENTION_DAYS: int = Field(default=30, ge=1, le=36500)
    ACTIVITY_LOG_RETENTION_DAYS: int = Field(default=180, ge=1, le=36500)
    SESSION_HISTORY_RETENTION_DAYS: int = Field(default=180, ge=1, le=36500)
    WEBSITE_CHECK_RETENTION_DAYS: int = Field(default=30, ge=1, le=36500)
    RESOLVED_INCIDENT_RETENTION_DAYS: int = Field(default=365, ge=1, le=36500)
    READ_NOTIFICATION_RETENTION_DAYS: int = Field(default=90, ge=1, le=36500)

    AUTH_LOGIN_WINDOW_SECONDS: int = Field(default=900, ge=1)
    AUTH_LOGIN_ACCOUNT_MAX_FAILED_ATTEMPTS: int = Field(default=10, ge=1)
    AUTH_LOGIN_IP_MAX_FAILED_ATTEMPTS: int = Field(default=30, ge=1)
    AUTH_LOGIN_IP_ACCOUNT_MAX_FAILED_ATTEMPTS: int = Field(default=5, ge=1)
    AUTH_REGISTRATION_WINDOW_SECONDS: int = Field(default=3600, ge=1)
    AUTH_REGISTRATION_IP_MAX_ATTEMPTS: int = Field(default=5, ge=1)

    JWT_SECRET_KEY: SecretStr

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


# Shared application settings
settings = Settings()
