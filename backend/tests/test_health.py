
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app import main as main_module
from app.main import app
from app.services import health_service

client = TestClient(app)


class _RunningTask:
    def __init__(self, done=False):
        self._done = done

    def done(self):
        return self._done


def _make_ready(monkeypatch):
    monkeypatch.setattr(
        main_module,
        "check_database_connection",
        lambda: True,
    )
    app.state.startup_complete = True
    app.state.health_tasks = {
        "agent_monitor": _RunningTask(),
        "session_recovery": _RunningTask(),
    }
    for name in ("agent_monitor", "session_recovery"):
        health_service.background_task_health.reset(name)
        health_service.background_task_health.mark_started(name)
        health_service.background_task_health.mark_success(name)


def test_health_check():
    response = client.get("/health")

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "healthy"
    assert data["application"] == "Collaborative AI Desktop Agent"
    assert data["environment"] == "development"


def test_live_is_independent_of_database(monkeypatch):
    def database_must_not_be_checked():
        raise AssertionError("liveness must not query the database")

    monkeypatch.setattr(
        main_module,
        "check_database_connection",
        database_must_not_be_checked,
    )
    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "alive"}


def test_ready_succeeds_when_all_components_are_healthy(monkeypatch):
    _make_ready(monkeypatch)

    response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "components": {
            "startup": True,
            "database": True,
            "agent_monitor": True,
            "session_recovery": True,
        },
    }


def test_ready_fails_when_database_is_unavailable(monkeypatch):
    _make_ready(monkeypatch)
    monkeypatch.setattr(main_module, "check_database_connection", lambda: False)

    response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json()["components"]["database"] is False


def test_ready_before_startup_returns_503(monkeypatch):
    _make_ready(monkeypatch)
    app.state.startup_complete = False

    response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json()["components"]["startup"] is False


def test_ready_database_error_is_generic_and_secret_safe(monkeypatch):
    _make_ready(monkeypatch)

    def unavailable():
        raise RuntimeError("private database connection details")

    monkeypatch.setattr(main_module, "check_database_connection", unavailable)
    response = client.get("/health/ready")

    assert response.status_code == 503
    assert "private database connection details" not in response.text
    assert "connection" not in response.text.lower()


def test_background_task_health_requires_start_and_recent_success():
    tracker = health_service.BackgroundTaskHealth()
    now = datetime.now(timezone.utc)

    assert not tracker.is_healthy(
        "worker",
        task_running=True,
        max_age_seconds=30,
        now=now,
    )

    tracker.mark_started("worker")
    assert not tracker.is_healthy(
        "worker",
        task_running=True,
        max_age_seconds=30,
        now=now,
    )
    tracker.mark_success("worker")
    assert tracker.is_healthy(
        "worker",
        task_running=True,
        max_age_seconds=30,
    )
    assert not tracker.is_healthy(
        "worker",
        task_running=False,
        max_age_seconds=30,
    )
    assert not tracker.is_healthy(
        "worker",
        task_running=True,
        max_age_seconds=30,
        now=now + timedelta(seconds=31),
    )


def test_ready_fails_for_stopped_or_unstarted_task(monkeypatch):
    _make_ready(monkeypatch)
    app.state.health_tasks["agent_monitor"] = _RunningTask(done=True)
    health_service.background_task_health.reset("session_recovery")

    response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json()["components"]["agent_monitor"] is False
    assert response.json()["components"]["session_recovery"] is False
