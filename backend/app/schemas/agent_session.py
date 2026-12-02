
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AgentSessionCreate(BaseModel):
    """Request schema for creating an agent task session."""

    name: str = Field(min_length=1, max_length=150)
    agent_type: str = Field(min_length=1, max_length=100)
    task_config: dict = Field(default_factory=dict)
    agent_id: int | None = None

    @model_validator(mode="after")
    def validate_process_monitor(self):
        if self.agent_type != "process_monitor":
            return self

        if self.agent_id is None:
            raise ValueError(
                "A desktop agent is required for process monitoring"
            )

        config = self.task_config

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
                f"Unknown process monitor configuration: {', '.join(sorted(unknown_keys))}"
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