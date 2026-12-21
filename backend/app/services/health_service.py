"""Small, secret-free health checks and periodic-task health tracking."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import ceil
from threading import Lock

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.core.database import engine


@dataclass
class _TaskState:
    started: bool = False
    last_success: datetime | None = None


class BackgroundTaskHealth:
    """Track periodic task progress without exposing exception details."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._states: dict[str, _TaskState] = {}

    def reset(self, name: str) -> None:
        with self._lock:
            self._states[name] = _TaskState()

    def mark_started(self, name: str) -> None:
        with self._lock:
            self._states.setdefault(name, _TaskState()).started = True

    def mark_success(self, name: str) -> None:
        with self._lock:
            state = self._states.setdefault(name, _TaskState())
            state.started = True
            state.last_success = datetime.now(timezone.utc)

    def is_healthy(
        self,
        name: str,
        *,
        task_running: bool,
        max_age_seconds: int,
        now: datetime | None = None,
    ) -> bool:
        current = now or datetime.now(timezone.utc)
        with self._lock:
            state = self._states.get(name)
            if state is None or not state.started or not task_running:
                return False
            last_success = state.last_success

        return (
            last_success is not None
            and current - last_success <= timedelta(seconds=max_age_seconds)
        )


background_task_health = BackgroundTaskHealth()


def check_database_connection() -> bool:
    """Run a read-only connectivity query using a short-lived connection."""

    try:
        with engine.connect() as connection:
            if connection.dialect.name == "postgresql":
                # Bound this probe's statement time without changing the
                # pooled connection's session-level settings.
                with connection.begin():
                    connection.exec_driver_sql(
                        "SET LOCAL statement_timeout = "
                        f"'{ceil(settings.HEALTH_CHECK_TIMEOUT_SECONDS * 1000)}ms'"
                    )
                    return connection.execute(text("SELECT 1")).scalar_one() == 1
            return connection.execute(text("SELECT 1")).scalar_one() == 1
    except (SQLAlchemyError, OSError, TimeoutError):
        return False
