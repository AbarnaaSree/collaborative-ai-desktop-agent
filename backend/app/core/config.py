
import ipaddress
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# Locate the backend directory
BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    APP_NAME: str = "Collaborative AI Desktop Agent"
    APP_ENV: str = "development"
    FRONTEND_ORIGIN: str | None = None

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

    @field_validator("FRONTEND_ORIGIN", mode="before")
    @classmethod
    def validate_frontend_origin(cls, value: str | None) -> str | None:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        if not isinstance(value, str):
            raise ValueError("FRONTEND_ORIGIN must be a valid HTTP(S) origin")

        try:
            origin = value.strip()
            if "?" in origin or "#" in origin:
                raise ValueError
            parsed = urlsplit(origin)
            hostname = parsed.hostname
            # Accessing .port validates malformed and out-of-range ports.
            port = parsed.port
        except ValueError as error:
            raise ValueError("FRONTEND_ORIGIN must be a valid HTTP(S) origin") from error

        if (
            parsed.scheme not in {"http", "https"}
            or not hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
            or "*" in parsed.netloc
        ):
            raise ValueError("FRONTEND_ORIGIN must be a valid HTTP(S) origin")

        scheme = parsed.scheme.lower()
        if ":" in hostname:
            try:
                normalized_hostname = f"[{ipaddress.IPv6Address(hostname).compressed}]"
            except ipaddress.AddressValueError as error:
                raise ValueError("FRONTEND_ORIGIN must be a valid HTTP(S) origin") from error
        else:
            try:
                normalized_hostname = hostname.encode("idna").decode("ascii").lower()
            except UnicodeError as error:
                raise ValueError("FRONTEND_ORIGIN must be a valid HTTP(S) origin") from error

        default_port = 443 if scheme == "https" else 80
        port_suffix = f":{port}" if port is not None and port != default_port else ""
        return f"{scheme}://{normalized_hostname}{port_suffix}"

    @model_validator(mode="after")
    def require_frontend_origin_in_production(self):
        if self.APP_ENV.strip().lower() in {"prod", "production"} and not self.FRONTEND_ORIGIN:
            raise ValueError("FRONTEND_ORIGIN is required when APP_ENV is production")
        if (
            self.APP_ENV.strip().lower() in {"prod", "production"}
            and self.FRONTEND_ORIGIN
            and not self.FRONTEND_ORIGIN.startswith("https://")
        ):
            raise ValueError("FRONTEND_ORIGIN must use HTTPS in production")
        return self

    @property
    def cors_allowed_origins(self) -> list[str]:
        # Without this setting, local development uses Vite's same-origin proxy.
        return [self.FRONTEND_ORIGIN] if self.FRONTEND_ORIGIN else []

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


# Shared application settings
settings = Settings()
