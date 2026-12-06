
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator
from urllib.parse import urlparse


class AgentSessionCreate(BaseModel):
    """Request schema for creating an agent task session."""

    name: str = Field(min_length=1, max_length=150)
    agent_type: str = Field(min_length=1, max_length=100)
    task_config: dict = Field(default_factory=dict)
    agent_id: int | None = None
    team_id: int | None = None

    @model_validator(mode="after")
    def validate_task_configuration(self):
        config = self.task_config

        if self.agent_type == "website_monitor":
            allowed_keys = {"url", "interval_seconds"}

            unknown_keys = set(config) - allowed_keys
            if unknown_keys:
                raise ValueError(
                    f"Unknown website monitor configuration: "
                    f"{', '.join(sorted(unknown_keys))}"
                )

            url = config.get("url")

            if not isinstance(url, str) or not url.strip():
                raise ValueError(
                    "Website monitor requires a valid URL"
                )

            url = url.strip()

            try:
                parsed_url = urlparse(url)
                hostname = parsed_url.hostname
                parsed_url.port  # Validate malformed port numbers.
            except ValueError as error:
                raise ValueError("Invalid website URL") from error

            if (
                parsed_url.scheme not in {"http", "https"}
                or not hostname
                or parsed_url.username
                or parsed_url.password
            ):
                raise ValueError(
                    "Website URL must use HTTP or HTTPS "
                    "and contain a valid hostname without credentials"
                )

            config["url"] = url

            interval = config.get("interval_seconds", 60)

            if isinstance(interval, bool) or not isinstance(interval, int):
                raise ValueError(
                    "interval_seconds must be an integer"
                )

            if not 5 <= interval <= 3600:
                raise ValueError(
                    "interval_seconds must be between 5 and 3600"
                )

            config["interval_seconds"] = interval

        elif self.agent_type == "process_monitor":
            if self.agent_id is None:
                raise ValueError(
                    "A desktop agent is required for process monitoring"
                )

            allowed_keys = {
                "interval_seconds",
                "monitor_cpu",
                "monitor_memory",
                "monitor_health",
                "track_new_processes",
                "track_terminated_processes",
            }

            unknown_keys = set(config) - allowed_keys
            if unknown_keys:
                raise ValueError(
                    f"Unknown process monitor configuration: "
                    f"{', '.join(sorted(unknown_keys))}"
                )

            interval = config.get("interval_seconds", 10)

            if isinstance(interval, bool) or not isinstance(interval, int):
                raise ValueError("interval_seconds must be an integer")

            if not 5 <= interval <= 3600:
                raise ValueError(
                    "interval_seconds must be between 5 and 3600"
                )

            defaults = {
                "interval_seconds": 10,
                "monitor_cpu": True,
                "monitor_memory": True,
                "monitor_health": True,
                "track_new_processes": True,
                "track_terminated_processes": True,
            }

            for key, default in defaults.items():
                value = config.get(key, default)

                if key != "interval_seconds" and not isinstance(value, bool):
                    raise ValueError(f"{key} must be a boolean")

                config[key] = value

        return self



class AgentSessionResponse(BaseModel):
    """Response schema for an agent task session."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    session_uid: str
    name: str
    agent_type: str
    task_config: dict
    result: dict | None
    owner_id: int
    team_id: int | None
    agent_id: int | None
    status: str
    created_at: datetime
    started_at: datetime | None
    last_activity_at: datetime | None
    completed_at: datetime | None

class WebsiteMonitorCheckResponse(BaseModel):
    """Response schema for an individual website monitor check."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    session_id: int
    url: str
    is_available: bool
    status_code: int | None
    response_time_ms: float | None
    error_message: str | None
    checked_at: datetime
    created_at: datetime


class ProcessMonitorEventResponse(BaseModel):
    """Response schema for an individual process-monitoring event."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    session_id: int
    event_type: str
    pid: int
    process_name: str
    process_create_time: float
    previous_data: dict | None
    current_data: dict | None
    recorded_at: datetime

class WebsiteMonitorIncidentResponse(BaseModel):
    """Response schema for a website-monitor incident."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    session_id: int
    url: str
    status: str
    detected_at: datetime
    last_failure_at: datetime
    resolved_at: datetime | None
    failure_count: int
    created_at: datetime
    updated_at: datetime