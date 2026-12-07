import pytest
import socket

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.core.database import Base, get_db
from app.services import session_runner
from datetime import datetime, timedelta, timezone

from app.models import (
    AgentSession,
    WebsiteMonitorCheck,
    ProcessMonitorEvent,
    WebsiteMonitorIncident,
    Team,
    TeamMember,
    User,
)
from app.api import agent_sessions as agent_sessions_api
from app.models import AgentProcessSnapshot
from app.schemas.agent_process import AgentProcessSnapshotCreate
from app.services.agent_process_service import store_process_snapshot
from app.models.agent_capability import AgentCapability
from app.models.agent_capability_assignment import AgentCapabilityAssignment
from app.services.capability_registry_service import seed_capabilities

def get_test_website_url():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    return f"http://localhost:{port}"
@pytest.fixture
def client(monkeypatch):
    """Create an isolated database and API test client."""

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    Base.metadata.create_all(bind=engine)

    TestingSessionLocal = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )
    monkeypatch.setattr(
        session_runner,
        "SessionLocal",
        TestingSessionLocal,
    )
    monkeypatch.setattr(
        agent_sessions_api.session_worker_manager,
        "start",
        lambda session_uid: None,
    )
    monkeypatch.setattr(
        agent_sessions_api.session_worker_manager,
        "stop",
        lambda session_uid: None,
    )

    def override_get_db():
        db = TestingSessionLocal()

        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        test_client.testing_session_local = TestingSessionLocal
        yield test_client

    app.dependency_overrides.clear()
    engine.dispose()

def register_and_login_session_user(client, email):
    """Register a user and return their access token."""

    registration = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "full_name": "Session Test User",
            "password": "TestPassword123!",
        },
    )
    assert registration.status_code == 201

    login = client.post(
        "/api/v1/auth/login",
        json={
            "email": email,
            "password": "TestPassword123!",
        },
    )
    assert login.status_code == 200

    return login.json()["access_token"]



def register_session_test_agent(client, user_token):
    """Register a desktop agent and enable its process snapshot capability."""

    response = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "Session Test Agent",
            "hostname": "SESSION-TEST-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    assert response.status_code == 201
    agent_id = response.json()["id"]

    db = client.testing_session_local()

    try:
        # Ensure capability definitions exist in the test database.
        seed_capabilities(db)

        capability = (
            db.query(AgentCapability)
            .filter(
                AgentCapability.capability_key == "process_snapshot"
            )
            .one()
        )

        assignment = AgentCapabilityAssignment(
            agent_id=agent_id,
            capability_id=capability.id,
            version="1.0.0",
            is_enabled=True,
        )

        db.add(assignment)
        db.commit()

    finally:
        db.close()

    return agent_id



def create_session_test_team(client, owner_email, member_roles):
    """Create a team with an owner and members having specified roles."""

    owner_token = register_and_login_session_user(
        client, owner_email
    )

    member_tokens = {}
    member_ids = {}

    db = client.testing_session_local()

    try:
        owner = (
            db.query(User)
            .filter(User.email == owner_email)
            .one()
        )

        team = Team(
            name="Shared Session Test Team",
            description="Team for shared session tests",
            created_by=owner.id,
        )
        db.add(team)
        db.flush()

        db.add(
            TeamMember(
                team_id=team.id,
                user_id=owner.id,
                role="owner",
            )
        )

        for role, email in member_roles.items():
            token = register_and_login_session_user(client, email)

            member = (
                db.query(User)
                .filter(User.email == email)
                .one()
            )

            db.add(
                TeamMember(
                    team_id=team.id,
                    user_id=member.id,
                    role=role,
                )
            )

            member_tokens[role] = token
            member_ids[role] = member.id

        db.commit()

        return team.id, owner_token, member_tokens

    finally:
        db.close()


def test_create_agent_session_api(client):
    token = register_and_login_session_user(
        client,
        "create-session@example.com",
    )

    response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": "Test Website Monitor",
            "agent_type": "website_monitor",
            "task_config": {
                "url": get_test_website_url(),
                "interval_seconds": 60,
            },
        },
    )

    assert response.status_code == 201

    data = response.json()
    assert data["session_uid"]
    assert data["name"] == "Test Website Monitor"
    assert data["agent_type"] == "website_monitor"
    assert data["task_config"]["interval_seconds"] == 60
    assert data["status"] == "created"
    assert data["agent_id"] is None
    assert data["owner_id"] > 0


@pytest.mark.parametrize(
    "task_config",
    [
        {},
        {"url": ""},
        {"url": "ftp://localhost"},
        {"url": "https://"},
        {"url": "https://user:pass@localhost"},
        {"url": get_test_website_url(), "interval_seconds": 4},
        {"url": get_test_website_url(), "interval_seconds": 3601},
        {"url": get_test_website_url(), "interval_seconds": True},
        {"url": get_test_website_url(), "unknown_option": True},
    ],
)
def test_create_website_monitor_rejects_invalid_configuration(
    client,
    task_config,
):
    token = register_and_login_session_user(
        client,
        "invalid-website-config@example.com",
    )

    response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": "Invalid Website Monitor",
            "agent_type": "website_monitor",
            "task_config": task_config,
        },
    )

    assert response.status_code == 422


def test_create_website_monitor_applies_default_interval(client):
    token = register_and_login_session_user(
        client,
        "website-default-interval@example.com",
    )

    response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": "Website Monitor Default",
            "agent_type": "website_monitor",
            "task_config": {
                "url": get_test_website_url(),
            },
        },
    )

    assert response.status_code == 201
    assert response.json()["task_config"]["interval_seconds"] == 60

def test_list_agent_sessions_api(client):
    token = register_and_login_session_user(
        client,
        "list-sessions@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}

    for name in ["Monitor One", "Monitor Two"]:
        response = client.post(
            "/api/v1/sessions",
            headers=headers,
            json={
                "name": name,
                "agent_type": "website_monitor",
                "task_config": {"url": get_test_website_url()},
            },
        )
        assert response.status_code == 201

    response = client.get(
        "/api/v1/sessions",
        headers=headers,
    )

    assert response.status_code == 200
    assert len(response.json()) == 2
    assert {item["name"] for item in response.json()} == {
        "Monitor One",
        "Monitor Two",
    }


def test_get_agent_session_by_uid_api(client):
    token = register_and_login_session_user(
        client,
        "get-session@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}

    create_response = client.post(
        "/api/v1/sessions",
        headers=headers,
        json={
            "name": "Retrieve Session",
            "agent_type": "website_monitor",
            "task_config": {"url": get_test_website_url()},
        },
    )
    assert create_response.status_code == 201

    session_uid = create_response.json()["session_uid"]

    response = client.get(
        f"/api/v1/sessions/{session_uid}",
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["session_uid"] == session_uid


def test_user_cannot_access_another_users_session(client):
    first_token = register_and_login_session_user(
        client,
        "session-owner@example.com",
    )
    second_token = register_and_login_session_user(
        client,
        "session-other-user@example.com",
    )

    create_response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {first_token}"},
        json={
            "name": "Private Session",
            "agent_type": "website_monitor",
            "task_config": {"url": get_test_website_url()},
        },
    )
    assert create_response.status_code == 201

    session_uid = create_response.json()["session_uid"]

    response = client.get(
        f"/api/v1/sessions/{session_uid}",
        headers={"Authorization": f"Bearer {second_token}"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Session not found"


def test_agent_sessions_require_authentication(client):
    response = client.get("/api/v1/sessions")
    assert response.status_code == 401

    response = client.post(
        "/api/v1/sessions",
        json={
            "name": "Unauthenticated Session",
            "agent_type": "website_monitor",
            "task_config": {},
        },
    )
    assert response.status_code == 401

def create_test_session(client, token, name="Lifecycle Test Session"):
    """Create a session and return its UID."""

    response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": name,
            "agent_type": "website_monitor",
            "task_config": {"url": get_test_website_url()},
        },
    )

    assert response.status_code == 201
    return response.json()["session_uid"]

def test_get_running_monitor_sessions(client):
    token = register_and_login_session_user(
        client,
        "recovery-test@example.com",
    )

    running_uid = create_test_session(
        client,
        token,
        name="Running Monitor",
    )
    process_session = create_process_monitor_test_session(
        client,
        token,
        name="Running Process Monitor",
    )

    process_running_uid = process_session["session_uid"]

    response = client.post(
        f"/api/v1/sessions/{process_running_uid}/start",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200

    created_uid = create_test_session(
        client,
        token,
        name="Created Monitor",
    )

    headers = {"Authorization": f"Bearer {token}"}

    response = client.post(
        f"/api/v1/sessions/{running_uid}/start",
        headers=headers,
    )

    assert response.status_code == 200
    # Pause another session and stop a running session.
    paused_uid = create_test_session(
        client,
        token,
        name="Paused Monitor",
    )

    response = client.post(
        f"/api/v1/sessions/{paused_uid}/start",
        headers=headers,
    )
    assert response.status_code == 200

    response = client.post(
        f"/api/v1/sessions/{paused_uid}/pause",
        headers=headers,
    )
    assert response.status_code == 200

    stopped_uid = create_test_session(
        client,
        token,
        name="Stopped Monitor",
    )

    response = client.post(
        f"/api/v1/sessions/{stopped_uid}/start",
        headers=headers,
    )
    assert response.status_code == 200

    response = client.post(
        f"/api/v1/sessions/{stopped_uid}/stop",
        headers=headers,
    )
    assert response.status_code == 200

    running_sessions = session_runner.get_running_monitor_sessions()
    assert process_running_uid in running_sessions
    assert running_uid in running_sessions
    assert created_uid not in running_sessions
    assert paused_uid not in running_sessions
    assert stopped_uid not in running_sessions

def test_agent_session_lifecycle(client):
    token = register_and_login_session_user(
        client,
        "lifecycle-session@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}

    session_uid = create_test_session(client, token)

    # Start: created -> running
    response = client.post(
        f"/api/v1/sessions/{session_uid}/start",
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["status"] == "running"
    assert response.json()["started_at"] is not None

    # Pause: running -> paused
    response = client.post(
        f"/api/v1/sessions/{session_uid}/pause",
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["status"] == "paused"

    # Resume: paused -> running
    response = client.post(
        f"/api/v1/sessions/{session_uid}/resume",
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["status"] == "running"

    # Stop: running -> stopped
    response = client.post(
        f"/api/v1/sessions/{session_uid}/stop",
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["status"] == "stopped"
    assert response.json()["completed_at"] is not None


def test_cannot_start_session_twice(client):
    token = register_and_login_session_user(
        client,
        "start-twice@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}

    session_uid = create_test_session(client, token)

    first_response = client.post(
        f"/api/v1/sessions/{session_uid}/start",
        headers=headers,
    )
    assert first_response.status_code == 200

    second_response = client.post(
        f"/api/v1/sessions/{session_uid}/start",
        headers=headers,
    )

    assert second_response.status_code == 409


def test_cannot_pause_created_session(client):
    token = register_and_login_session_user(
        client,
        "pause-created@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}

    session_uid = create_test_session(client, token)

    response = client.post(
        f"/api/v1/sessions/{session_uid}/pause",
        headers=headers,
    )

    assert response.status_code == 409


def test_stopped_session_cannot_be_resumed(client):
    token = register_and_login_session_user(
        client,
        "resume-stopped@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}

    session_uid = create_test_session(client, token)

    stop_response = client.post(
        f"/api/v1/sessions/{session_uid}/stop",
        headers=headers,
    )
    assert stop_response.status_code == 200

    resume_response = client.post(
        f"/api/v1/sessions/{session_uid}/resume",
        headers=headers,
    )

    assert resume_response.status_code == 409


def test_other_user_cannot_control_session(client):
    owner_token = register_and_login_session_user(
        client,
        "lifecycle-owner@example.com",
    )
    other_token = register_and_login_session_user(
        client,
        "lifecycle-other@example.com",
    )

    session_uid = create_test_session(client, owner_token)

    response = client.post(
        f"/api/v1/sessions/{session_uid}/start",
        headers={"Authorization": f"Bearer {other_token}"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Session not found"


def test_website_monitor_session_saves_result(client, monkeypatch):
    token = register_and_login_session_user(
        client,
        "runner-test@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}
    website_url = get_test_website_url()

    create_response = client.post(
        "/api/v1/sessions",
        headers=headers,
        json={
            "name": "Runner Website Test",
            "agent_type": "website_monitor",
            "task_config": {"url": website_url},
        },
    )
    assert create_response.status_code == 201

    session_uid = create_response.json()["session_uid"]

    start_response = client.post(
        f"/api/v1/sessions/{session_uid}/start",
        headers=headers,
    )
    assert start_response.status_code == 200

    async def fake_check_website(url):
        return {
            "url": url,
            "is_available": True,
            "status_code": 200,
            "response_time_ms": 123.45,
            "error_message": None,
            "checked_at": datetime.now(timezone.utc),
        }

    monkeypatch.setattr(
        session_runner,
        "check_website",
        fake_check_website,
    )

    saved = session_runner.execute_website_monitor_check(
        session_uid,
        website_url,
    )
    assert saved is True

    response = client.get(
        f"/api/v1/sessions/{session_uid}",
        headers=headers,
    )

    assert response.status_code == 200

    data = response.json()
    assert data["status"] == "running"
    assert data["result"]["url"] == website_url
    assert data["result"]["is_available"] is True
    assert data["result"]["status_code"] == 200
    assert data["result"]["response_time_ms"] == 123.45
    assert data["result"]["checked_at"] is not None
    assert data["completed_at"] is None
    assert data["last_activity_at"] is not None


    db = session_runner.SessionLocal()

    try:
        history = (
            db.query(WebsiteMonitorCheck)
            .filter(
                WebsiteMonitorCheck.session_id
                == data["id"]
            )
            .all()
        )

        assert len(history) == 1
        assert history[0].url == website_url
        assert history[0].is_available is True
        assert history[0].status_code == 200
        assert history[0].response_time_ms == 123.45
        assert history[0].error_message is None
    finally:
        db.close()



@pytest.mark.parametrize(
    ("config", "expected"),
    [
        ({}, 60),
        ({"interval_seconds": 5}, 5),
        ({"interval_seconds": 60}, 60),
        ({"interval_seconds": 3600}, 3600),
    ],
)
def test_get_monitor_interval_valid(config, expected):
    assert session_runner.get_monitor_interval(config) == expected


@pytest.mark.parametrize(
    "config",
    [
        {"interval_seconds": 4},
        {"interval_seconds": 3601},
        {"interval_seconds": 1.5},
        {"interval_seconds": "60"},
        {"interval_seconds": True},
    ],
)
def test_get_monitor_interval_invalid(config):
    with pytest.raises(ValueError):
        session_runner.get_monitor_interval(config)

def test_get_website_monitor_history_returns_newest_first(client):
    token = register_and_login_session_user(
        client,
        "history-test@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}
    website_url = get_test_website_url()

    create_response = client.post(
        "/api/v1/sessions",
        headers=headers,
        json={
            "name": "History Test",
            "agent_type": "website_monitor",
            "task_config": {"url": website_url},
        },
    )
    assert create_response.status_code == 201

    session_uid = create_response.json()["session_uid"]
    session_id = create_response.json()["id"]

    first_time = datetime.now(timezone.utc)
    second_time = first_time.replace(
        microsecond=0
    ) + timedelta(seconds=10)

    db = session_runner.SessionLocal()

    try:
        db.add_all(
            [
                WebsiteMonitorCheck(
                    session_id=session_id,
                    url=website_url,
                    is_available=True,
                    status_code=200,
                    response_time_ms=120.0,
                    error_message=None,
                    checked_at=first_time,
                ),
                WebsiteMonitorCheck(
                    session_id=session_id,
                    url=website_url,
                    is_available=False,
                    status_code=503,
                    response_time_ms=250.0,
                    error_message="Website returned 503",
                    checked_at=second_time,
                ),
            ]
        )
        db.commit()
    finally:
        db.close()

    response = client.get(
        f"/api/v1/sessions/{session_uid}/history",
        headers=headers,
    )

    assert response.status_code == 200

    history = response.json()

    assert len(history) == 2
    assert history[0]["status_code"] == 503
    assert history[0]["is_available"] is False
    assert history[1]["status_code"] == 200
    assert history[1]["is_available"] is True



def test_get_website_monitor_analytics(client):
    token = register_and_login_session_user(
        client,
        "analytics-test@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}
    website_url = get_test_website_url()
    create_response = client.post(
        "/api/v1/sessions",
        headers=headers,
        json={
            "name": "Analytics Test",
            "agent_type": "website_monitor",
            "task_config": {
                "url": website_url,
                "interval_seconds": 60,
            },
        },
    )
    assert create_response.status_code == 201

    session_uid = create_response.json()["session_uid"]
    session_id = create_response.json()["id"]

    now = datetime.now(timezone.utc)

    db = session_runner.SessionLocal()

    try:
        db.add_all([
            WebsiteMonitorCheck(
                session_id=session_id,
                url=website_url,
                is_available=True,
                status_code=200,
                response_time_ms=100.0,
                checked_at=now - timedelta(minutes=3),
            ),
            WebsiteMonitorCheck(
                session_id=session_id,
                url=website_url,
                is_available=False,
                status_code=503,
                response_time_ms=500.0,
                error_message="Server error",
                checked_at=now - timedelta(minutes=2),
            ),
            WebsiteMonitorCheck(
                session_id=session_id,
                url=website_url,
                is_available=True,
                status_code=200,
                response_time_ms=200.0,
                checked_at=now - timedelta(minutes=1),
            ),
        ])
        db.commit()
    finally:
        db.close()

    response = client.get(
        f"/api/v1/sessions/{session_uid}/analytics?period_hours=24",
        headers=headers,
    )

    assert response.status_code == 200

    data = response.json()

    assert data["period_hours"] == 24
    assert data["total_checks"] == 3
    assert data["available_checks"] == 2
    assert data["failed_checks"] == 1
    assert data["availability_percentage"] == pytest.approx(66.67, abs=0.01)
    assert data["average_response_time_ms"] == 150.0
    assert data["minimum_response_time_ms"] == 100.0
    assert data["maximum_response_time_ms"] == 200.0
    assert data["estimated_downtime_seconds"] == 60


def test_other_user_cannot_access_website_monitor_history(client):
    owner_token = register_and_login_session_user(
        client,
        "history-owner@example.com",
    )
    other_token = register_and_login_session_user(
        client,
        "history-other@example.com",
    )
    website_url = get_test_website_url()

    create_response = client.post(
        "/api/v1/sessions",
        headers={
            "Authorization": f"Bearer {owner_token}",
        },
        json={
            "name": "Private History",
            "agent_type": "website_monitor",
            "task_config": {"url": website_url},
        },
    )
    assert create_response.status_code == 201

    session_uid = create_response.json()["session_uid"]

    response = client.get(
        f"/api/v1/sessions/{session_uid}/history",
        headers={
            "Authorization": f"Bearer {other_token}",
        },
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Session not found"

def test_failed_session_can_be_restarted(client):
    token = register_and_login_session_user(
        client,
        "restart-failed@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}

    session_uid = create_test_session(
        client,
        token,
        name="Restart Failed Session",
    )

    # Simulate a session that previously failed.
    db = session_runner.SessionLocal()

    try:
        session = (
            db.query(AgentSession)
            .filter(AgentSession.session_uid == session_uid)
            .first()
        )

        session.status = "failed"
        session.completed_at = datetime.now(timezone.utc)
        db.commit()
    finally:
        db.close()

    # Restart: failed -> running
    response = client.post(
        f"/api/v1/sessions/{session_uid}/start",
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["status"] == "running"
    assert response.json()["started_at"] is not None
    assert response.json()["completed_at"] is None

def test_execute_website_monitor_check_saves_dns_failure(
    client,
    monkeypatch,
):
    token = register_and_login_session_user(
        client,
        "dns-failure@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}
    website_url = get_test_website_url()

    create_response = client.post(
        "/api/v1/sessions",
        headers=headers,
        json={
            "name": "DNS Failure Test",
            "agent_type": "website_monitor",
            "task_config": {"url": website_url},
        },
    )
    assert create_response.status_code == 201

    session_uid = create_response.json()["session_uid"]

    client.post(
        f"/api/v1/sessions/{session_uid}/start",
        headers=headers,
    )

    async def fake_check_website(url):
        return {
            "url": url,
            "is_available": False,
            "status_code": None,
            "response_time_ms": None,
            "error_message": "Temporary DNS failure",
            "checked_at": datetime.now(timezone.utc),
        }

    monkeypatch.setattr(
        session_runner,
        "check_website",
        fake_check_website,
    )

    saved = session_runner.execute_website_monitor_check(
        session_uid,
        website_url,
    )
    assert saved is True

    response = client.get(
        f"/api/v1/sessions/{session_uid}",
        headers=headers,
    )
    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "running"
    assert data["result"]["is_available"] is False
    assert data["result"]["status_code"] is None
    assert data["result"]["error_message"] == "Temporary DNS failure"
    assert data["last_activity_at"] is not None

    history_response = client.get(
        f"/api/v1/sessions/{session_uid}/history",
        headers=headers,
    )
    assert history_response.status_code == 200

    history = history_response.json()

    assert len(history) == 1
    assert history[0]["is_available"] is False
    assert history[0]["status_code"] is None
    assert history[0]["error_message"] == "Temporary DNS failure"


def test_create_process_monitor_session_api(client):
    token = register_and_login_session_user(
        client, "process-monitor@example.com"
    )
    agent_id = register_session_test_agent(client, token)

    response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": "Process Monitor",
            "agent_type": "process_monitor",
            "agent_id": agent_id,
            "task_config": {},
        },
    )

    assert response.status_code == 201
    data = response.json()

    assert data["agent_type"] == "process_monitor"
    assert data["agent_id"] == agent_id
    assert data["task_config"] == {
        "interval_seconds": 10,
        "monitor_cpu": True,
        "monitor_memory": True,
        "monitor_health": True,
        "track_new_processes": True,
        "track_terminated_processes": True,
    }
    assert data["status"] == "created"


def test_process_monitor_requires_agent_id_api(client):
    token = register_and_login_session_user(
        client, "process-no-agent@example.com"
    )

    response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": "Process Monitor",
            "agent_type": "process_monitor",
            "task_config": {},
        },
    )

    assert response.status_code == 422


def test_process_monitor_rejects_invalid_interval_api(client):
    token = register_and_login_session_user(
        client, "process-invalid-interval@example.com"
    )
    agent_id = register_session_test_agent(client, token)

    response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": "Invalid Interval",
            "agent_type": "process_monitor",
            "agent_id": agent_id,
            "task_config": {"interval_seconds": 2},
        },
    )

    assert response.status_code == 422


def test_process_monitor_rejects_invalid_boolean_api(client):
    token = register_and_login_session_user(
        client, "process-invalid-boolean@example.com"
    )
    agent_id = register_session_test_agent(client, token)

    response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": "Invalid Boolean",
            "agent_type": "process_monitor",
            "agent_id": agent_id,
            "task_config": {"monitor_cpu": "yes"},
        },
    )

    assert response.status_code == 422


def test_process_monitor_rejects_unknown_config_key_api(client):
    token = register_and_login_session_user(
        client, "process-unknown-config@example.com"
    )
    agent_id = register_session_test_agent(client, token)

    response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": "Unknown Config",
            "agent_type": "process_monitor",
            "agent_id": agent_id,
            "task_config": {"unknown_option": True},
        },
    )

    assert response.status_code == 422


def create_process_monitor_test_session(client, token, name="Process Monitor API Test"):
    """Create a process-monitor session for API tests."""

    agent_id = register_session_test_agent(client, token)

    response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": name,
            "agent_type": "process_monitor",
            "agent_id": agent_id,
            "task_config": {},
        },
    )

    assert response.status_code == 201
    return response.json()


def test_process_monitor_events_returns_empty_list(client):
    token = register_and_login_session_user(
        client, "process-events-empty@example.com"
    )

    session = create_process_monitor_test_session(client, token)
    start_response = client.post(
        f"/api/v1/sessions/{session['session_uid']}/start",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert start_response.status_code == 200

    response = client.get(
        f"/api/v1/sessions/{session['session_uid']}/process-events",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json() == []


def test_process_monitor_events_returns_newest_first(client):
    token = register_and_login_session_user(
        client, "process-events-order@example.com"
    )

    session = create_process_monitor_test_session(client, token)
    session_id = session["id"]

    now = datetime.now(timezone.utc)

    db = session_runner.SessionLocal()

    try:
        db.add_all([
            ProcessMonitorEvent(
                session_id=session_id,
                event_type="process_started",
                pid=1001,
                process_name="first.exe",
                process_create_time=100.0,
                previous_data=None,
                current_data={"cpu_percent": 5.0},
                recorded_at=now - timedelta(seconds=20),
            ),
            ProcessMonitorEvent(
                session_id=session_id,
                event_type="process_changed",
                pid=1002,
                process_name="second.exe",
                process_create_time=200.0,
                previous_data={"cpu_percent": 5.0},
                current_data={"cpu_percent": 15.0},
                recorded_at=now - timedelta(seconds=10),
            ),
            ProcessMonitorEvent(
                session_id=session_id,
                event_type="process_terminated",
                pid=1003,
                process_name="third.exe",
                process_create_time=300.0,
                previous_data={"cpu_percent": 10.0},
                current_data=None,
                recorded_at=now,
            ),
        ])

        db.commit()
    finally:
        db.close()

    response = client.get(
        f"/api/v1/sessions/{session['session_uid']}/process-events",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200

    events = response.json()

    assert len(events) == 3
    assert events[0]["event_type"] == "process_terminated"
    assert events[1]["event_type"] == "process_changed"
    assert events[2]["event_type"] == "process_started"


def test_process_monitor_events_support_pagination(client):
    token = register_and_login_session_user(
        client, "process-events-pagination@example.com"
    )

    session = create_process_monitor_test_session(client, token)
    session_id = session["id"]

    now = datetime.now(timezone.utc)

    db = session_runner.SessionLocal()

    try:
        for index in range(3):
            db.add(
                ProcessMonitorEvent(
                    session_id=session_id,
                    event_type="process_started",
                    pid=2000 + index,
                    process_name=f"process{index}.exe",
                    process_create_time=400.0 + index,
                    previous_data=None,
                    current_data={"cpu_percent": 5.0},
                    recorded_at=now + timedelta(seconds=index),
                )
            )

        db.commit()
    finally:
        db.close()

    response = client.get(
        f"/api/v1/sessions/{session['session_uid']}/process-events"
        "?limit=2&offset=1",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200

    events = response.json()

    assert len(events) == 2
    assert events[0]["pid"] == 2001
    assert events[1]["pid"] == 2000


def test_website_monitor_cannot_access_process_events(client):
    token = register_and_login_session_user(
        client, "wrong-process-event-type@example.com"
    )

    session = create_test_session(
        client,
        token,
        name="Website Monitor",
    )

    response = client.get(
        f"/api/v1/sessions/{session}/process-events",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 400


def test_other_user_cannot_access_process_monitor_events(client):
    owner_token = register_and_login_session_user(
        client, "process-event-owner@example.com"
    )

    other_token = register_and_login_session_user(
        client, "process-event-other@example.com"
    )

    session = create_process_monitor_test_session(
        client,
        owner_token,
    )

    response = client.get(
        f"/api/v1/sessions/{session['session_uid']}/process-events",
        headers={"Authorization": f"Bearer {other_token}"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Session not found"

def test_process_monitor_establishes_baseline_without_events(client):
    token = register_and_login_session_user(
        client,
        "process-baseline@example.com",
    )
    session = create_process_monitor_test_session(client, token)
    start_response = client.post(
        f"/api/v1/sessions/{session['session_uid']}/start",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert start_response.status_code == 200

    TestingSessionLocal = client.testing_session_local
    db = TestingSessionLocal()

    try:
        snapshot = AgentProcessSnapshotCreate(
            processes=[
                {
                    "pid": 101,
                    "name": "python.exe",
                    "status": "running",
                    "cpu_percent": 10.0,
                    "memory_rss": 1024,
                    "create_time": 1000.0,
                    "health_status": "healthy",
                    "health_reasons": [],
                }
            ]
        )

        snapshot_uid, process_count = store_process_snapshot(
            db,
            session["agent_id"],
            snapshot,
        )

        snapshot_record = (
            db.query(AgentProcessSnapshot)
            .filter(
                AgentProcessSnapshot.snapshot_uid == snapshot_uid
            )
            .first()
        )

    finally:
        db.close()

    assert process_count == 1
    assert session_runner.establish_process_monitor_baseline(
        session["session_uid"],
        snapshot_record,
    )

    db = TestingSessionLocal()

    try:
        saved_session = (
            db.query(AgentSession)
            .filter(
                AgentSession.session_uid == session["session_uid"]
            )
            .first()
        )

        assert saved_session.result["baseline_snapshot_uid"] == snapshot_uid
        assert saved_session.result["last_snapshot_id"] == snapshot_record.id
        assert saved_session.result["total_events"] == 0

        events = (
            db.query(ProcessMonitorEvent)
            .filter(
                ProcessMonitorEvent.session_id == saved_session.id
            )
            .all()
        )

        assert events == []

    finally:
        db.close()

def test_process_monitor_persists_snapshot_events(client):
    token = register_and_login_session_user(
        client,
        "process-events-flow@example.com",
    )
    session = create_process_monitor_test_session(client, token)

    start_response = client.post(
        f"/api/v1/sessions/{session['session_uid']}/start",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert start_response.status_code == 200

    TestingSessionLocal = client.testing_session_local
    db = TestingSessionLocal()

    try:
        # First snapshot: establish the baseline.
        baseline = AgentProcessSnapshotCreate(
            processes=[
                {
                    "pid": 101,
                    "name": "python.exe",
                    "status": "running",
                    "cpu_percent": 10.0,
                    "memory_rss": 1024,
                    "create_time": 1000.0,
                },
                {
                    "pid": 102,
                    "name": "node.exe",
                    "status": "running",
                    "cpu_percent": 5.0,
                    "memory_rss": 2048,
                    "create_time": 2000.0,
                },
            ]
        )

        store_process_snapshot(db, session["agent_id"], baseline)

        assert session_runner.execute_process_monitor_poll(
            session["session_uid"]
        )

        # Second snapshot: process 102 terminates,
        # process 103 starts, and process 101 changes.
        current = AgentProcessSnapshotCreate(
            processes=[
                {
                    "pid": 101,
                    "name": "python.exe",
                    "status": "running",
                    "cpu_percent": 30.0,
                    "memory_rss": 4096,
                    "create_time": 1000.0,
                },
                {
                    "pid": 103,
                    "name": "java.exe",
                    "status": "running",
                    "cpu_percent": 15.0,
                    "memory_rss": 3072,
                    "create_time": 3000.0,
                },
            ]
        )

        store_process_snapshot(db, session["agent_id"], current)

    finally:
        db.close()

    assert session_runner.execute_process_monitor_poll(
        session["session_uid"]
    )

    db = TestingSessionLocal()

    try:
        saved_session = (
            db.query(AgentSession)
            .filter(
                AgentSession.session_uid == session["session_uid"]
            )
            .first()
        )

        events = (
            db.query(ProcessMonitorEvent)
            .filter(
                ProcessMonitorEvent.session_id == saved_session.id
            )
            .all()
        )

        event_types = {event.event_type for event in events}

        assert event_types == {
            "process_started",
            "process_terminated",
            "process_changed",
        }

        assert saved_session.result["total_events"] == 3
        assert saved_session.result["current_process_count"] == 2
        assert saved_session.result["total_snapshots"] == 1

    finally:
        db.close()

def test_process_monitor_detects_all_processes_terminated(client):
    token = register_and_login_session_user(
        client,
        "process-empty-snapshot@example.com",
    )
    session = create_process_monitor_test_session(client, token)

    start_response = client.post(
        f"/api/v1/sessions/{session['session_uid']}/start",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert start_response.status_code == 200

    TestingSessionLocal = client.testing_session_local
    db = TestingSessionLocal()

    try:
        baseline = AgentProcessSnapshotCreate(
            processes=[
                {
                    "pid": 101,
                    "name": "python.exe",
                    "status": "running",
                    "cpu_percent": 10.0,
                    "memory_rss": 1024,
                    "create_time": 1000.0,
                },
                {
                    "pid": 102,
                    "name": "node.exe",
                    "status": "running",
                    "cpu_percent": 5.0,
                    "memory_rss": 2048,
                    "create_time": 2000.0,
                },
            ]
        )

        store_process_snapshot(db, session["agent_id"], baseline)

        assert session_runner.execute_process_monitor_poll(
            session["session_uid"]
        )

        # The next snapshot contains zero processes.
        empty_snapshot = AgentProcessSnapshotCreate(processes=[])

        snapshot_uid, process_count = store_process_snapshot(
            db,
            session["agent_id"],
            empty_snapshot,
        )

        assert process_count == 0

    finally:
        db.close()

    assert session_runner.execute_process_monitor_poll(
        session["session_uid"]
    )

    db = TestingSessionLocal()

    try:
        saved_session = (
            db.query(AgentSession)
            .filter(
                AgentSession.session_uid == session["session_uid"]
            )
            .first()
        )

        events = (
            db.query(ProcessMonitorEvent)
            .filter(
                ProcessMonitorEvent.session_id == saved_session.id
            )
            .all()
        )

        terminated = [
            event for event in events
            if event.event_type == "process_terminated"
        ]

        assert len(terminated) == 2
        assert {event.pid for event in terminated} == {101, 102}
        assert saved_session.result["current_process_count"] == 0
        assert saved_session.result["total_events"] == 2
        assert saved_session.result["last_snapshot_uid"] == snapshot_uid

    finally:
        db.close()

def test_process_monitor_does_not_duplicate_processed_events(client):
    token = register_and_login_session_user(
        client,
        "process-no-duplicates@example.com",
    )
    session = create_process_monitor_test_session(client, token)

    start_response = client.post(
        f"/api/v1/sessions/{session['session_uid']}/start",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert start_response.status_code == 200

    TestingSessionLocal = client.testing_session_local
    db = TestingSessionLocal()

    try:
        baseline = AgentProcessSnapshotCreate(
            processes=[
                {
                    "pid": 101,
                    "name": "python.exe",
                    "status": "running",
                    "cpu_percent": 10.0,
                    "memory_rss": 1024,
                    "create_time": 1000.0,
                }
            ]
        )

        store_process_snapshot(db, session["agent_id"], baseline)

        assert session_runner.execute_process_monitor_poll(
            session["session_uid"]
        )

        current = AgentProcessSnapshotCreate(processes=[])

        store_process_snapshot(db, session["agent_id"], current)

    finally:
        db.close()

    assert session_runner.execute_process_monitor_poll(
        session["session_uid"]
    )

    # Poll again without creating another snapshot.
    assert session_runner.execute_process_monitor_poll(
        session["session_uid"]
    )

    db = TestingSessionLocal()

    try:
        saved_session = (
            db.query(AgentSession)
            .filter(
                AgentSession.session_uid == session["session_uid"]
            )
            .first()
        )

        events = (
            db.query(ProcessMonitorEvent)
            .filter(
                ProcessMonitorEvent.session_id == saved_session.id
            )
            .all()
        )

        assert len(events) == 1
        assert events[0].event_type == "process_terminated"
        assert saved_session.result["total_events"] == 1
        assert saved_session.result["total_snapshots"] == 1

    finally:
        db.close()

def test_process_monitor_processes_multiple_snapshots_in_order(client):
    token = register_and_login_session_user(
        client,
        "process-multiple-snapshots@example.com",
    )
    session = create_process_monitor_test_session(client, token)

    headers = {"Authorization": f"Bearer {token}"}
    response = client.post(
        f"/api/v1/sessions/{session['session_uid']}/start",
        headers=headers,
    )
    assert response.status_code == 200

    TestingSessionLocal = client.testing_session_local
    db = TestingSessionLocal()

    try:
        def save_snapshot(pids):
            snapshot = AgentProcessSnapshotCreate(
                processes=[
                    {
                        "pid": pid,
                        "name": f"process-{pid}.exe",
                        "status": "running",
                        "cpu_percent": 10.0,
                        "memory_rss": 1024,
                        "create_time": float(pid * 1000),
                    }
                    for pid in pids
                ]
            )
            return store_process_snapshot(
                db, session["agent_id"], snapshot
            )[0]

        # Establish baseline.
        save_snapshot([101])
        assert session_runner.execute_process_monitor_poll(
            session["session_uid"]
        )

        # Upload two snapshots without polling between them.
        save_snapshot([101, 102])
        latest_uid = save_snapshot([101, 102, 103])

    finally:
        db.close()

    assert session_runner.execute_process_monitor_poll(
        session["session_uid"]
    )

    db = TestingSessionLocal()

    try:
        saved_session = (
            db.query(AgentSession)
            .filter(
                AgentSession.session_uid == session["session_uid"]
            )
            .first()
        )

        events = (
            db.query(ProcessMonitorEvent)
            .filter(
                ProcessMonitorEvent.session_id == saved_session.id
            )
            .order_by(ProcessMonitorEvent.id.asc())
            .all()
        )

        assert [event.pid for event in events] == [102, 103]
        assert saved_session.result["total_snapshots"] == 2
        assert saved_session.result["total_events"] == 2
        assert saved_session.result["last_snapshot_uid"] == latest_uid

    finally:
        db.close()


def test_website_monitor_analytics_with_empty_history(client):
    token = register_and_login_session_user(
        client,
        "analytics-empty@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}
    website_url = get_test_website_url()
    create_response = client.post(
        "/api/v1/sessions",
        headers=headers,
        json={
            "name": "Empty Analytics",
            "agent_type": "website_monitor",
            "task_config": {
                "url": website_url,
                "interval_seconds": 60,
            },
        },
    )
    assert create_response.status_code == 201

    session_uid = create_response.json()["session_uid"]

    response = client.get(
        f"/api/v1/sessions/{session_uid}/analytics",
        headers=headers,
    )

    assert response.status_code == 200

    data = response.json()

    assert data["total_checks"] == 0
    assert data["available_checks"] == 0
    assert data["failed_checks"] == 0
    assert data["availability_percentage"] is None
    assert data["average_response_time_ms"] is None
    assert data["minimum_response_time_ms"] is None
    assert data["maximum_response_time_ms"] is None
    assert data["estimated_downtime_seconds"] == 0


@pytest.mark.parametrize("period_hours", [0, 2, 25, 721, -1])
def test_website_monitor_analytics_rejects_invalid_period(
    client,
    period_hours,
):
    token = register_and_login_session_user(
        client,
        f"analytics-period-{period_hours}@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}
    website_url = get_test_website_url()

    create_response = client.post(
        "/api/v1/sessions",
        headers=headers,
        json={
            "name": "Invalid Period Test",
            "agent_type": "website_monitor",
            "task_config": {"url": website_url},
        },
    )
    assert create_response.status_code == 201

    session_uid = create_response.json()["session_uid"]

    response = client.get(
        f"/api/v1/sessions/{session_uid}/analytics",
        params={"period_hours": period_hours},
        headers=headers,
    )

    assert response.status_code == 422


def test_website_monitor_analytics_requires_authentication(client):
    response = client.get(
        "/api/v1/sessions/nonexistent-session/analytics"
    )

    assert response.status_code == 401


def test_other_user_cannot_access_website_monitor_analytics(client):
    owner_token = register_and_login_session_user(
        client,
        "analytics-owner@example.com",
    )
    other_token = register_and_login_session_user(
        client,
        "analytics-other@example.com",
    )
    website_url = get_test_website_url()
    create_response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={
            "name": "Private Analytics",
            "agent_type": "website_monitor",
            "task_config": {"url": website_url},
        },
    )
    assert create_response.status_code == 201

    session_uid = create_response.json()["session_uid"]

    response = client.get(
        f"/api/v1/sessions/{session_uid}/analytics",
        headers={"Authorization": f"Bearer {other_token}"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Session not found"


def test_website_monitor_analytics_rejects_process_monitor_session(client):
    token = register_and_login_session_user(
        client,
        "analytics-process@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}

    agent_id = register_session_test_agent(client, token)

    create_response = client.post(
        "/api/v1/sessions",
        headers=headers,
        json={
            "name": "Process Monitor Test",
            "agent_type": "process_monitor",
            "agent_id": agent_id,
            "task_config": {},
        },
    )
    assert create_response.status_code == 201

    session_uid = create_response.json()["session_uid"]

    response = client.get(
        f"/api/v1/sessions/{session_uid}/analytics",
        headers=headers,
    )

    assert response.status_code == 400
    assert response.json()["detail"] == (
        "Analytics are only available for website-monitor sessions"
    )

def test_website_monitor_failure_creates_incident(client, monkeypatch):
    from app.services import session_runner

    token = register_and_login_session_user(
        client,
        "incident-test@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}
    website_url = get_test_website_url()

    create_response = client.post(
        "/api/v1/sessions",
        headers=headers,
        json={
            "name": "Incident Test",
            "agent_type": "website_monitor",
            "task_config": {"url":  website_url },
        },
    )
    assert create_response.status_code == 201

    session_uid = create_response.json()["session_uid"]

    start_response = client.post(
        f"/api/v1/sessions/{session_uid}/start",
        headers=headers,
    )
    assert start_response.status_code == 200

    async def fake_check_website(url):
        return {
            "url": url,
            "is_available": False,
            "status_code": 503,
            "response_time_ms": None,
            "error_message": "Service unavailable",
            "checked_at": datetime.now(timezone.utc),
        }

    monkeypatch.setattr(
        session_runner,
        "check_website",
        fake_check_website,
    )

    saved = session_runner.execute_website_monitor_check(
        session_uid,
        website_url,
    )
    assert saved is True

    db = session_runner.SessionLocal()

    try:
        session = (
            db.query(AgentSession)
            .filter(AgentSession.session_uid == session_uid)
            .one()
        )

        incidents = (
            db.query(WebsiteMonitorIncident)
            .filter(WebsiteMonitorIncident.session_id == session.id)
            .all()
        )

        assert len(incidents) == 1

        incident = incidents[0]
        assert incident.url ==  website_url
        assert incident.status == "open"
        assert incident.failure_count == 1
        assert incident.detected_at is not None
        assert incident.last_failure_at is not None
        assert incident.resolved_at is None
    finally:
        db.close()

def test_consecutive_website_failures_update_same_incident(
    client,
    monkeypatch,
):
    from app.services import session_runner

    token = register_and_login_session_user(
        client,
        "consecutive-incidents@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}
    website_url = get_test_website_url()

    create_response = client.post(
        "/api/v1/sessions",
        headers=headers,
        json={
            "name": "Consecutive Failure Test",
            "agent_type": "website_monitor",
            "task_config": {"url": website_url},
        },
    )
    assert create_response.status_code == 201

    session_uid = create_response.json()["session_uid"]

    start_response = client.post(
        f"/api/v1/sessions/{session_uid}/start",
        headers=headers,
    )
    assert start_response.status_code == 200

    async def fake_check_website(url):
        return {
            "url": url,
            "is_available": False,
            "status_code": 503,
            "response_time_ms": None,
            "error_message": "Service unavailable",
            "checked_at": datetime.now(timezone.utc),
        }

    monkeypatch.setattr(
        session_runner,
        "check_website",
        fake_check_website,
    )

    for _ in range(3):
        assert session_runner.execute_website_monitor_check(
            session_uid,
            website_url,
        ) is True

    db = session_runner.SessionLocal()

    try:
        session = (
            db.query(AgentSession)
            .filter(AgentSession.session_uid == session_uid)
            .one()
        )

        incidents = (
            db.query(WebsiteMonitorIncident)
            .filter(WebsiteMonitorIncident.session_id == session.id)
            .all()
        )

        assert len(incidents) == 1
        assert incidents[0].status == "open"
        assert incidents[0].failure_count == 3
        assert incidents[0].resolved_at is None
    finally:
        db.close()

def test_website_monitor_success_resolves_incident(client, monkeypatch):
    from app.services import session_runner

    token = register_and_login_session_user(
        client,
        "incident-recovery@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}
    website_url = get_test_website_url()

    create_response = client.post(
        "/api/v1/sessions",
        headers=headers,
        json={
            "name": "Incident Recovery Test",
            "agent_type": "website_monitor",
            "task_config": {"url": website_url},
        },
    )
    assert create_response.status_code == 201

    session_uid = create_response.json()["session_uid"]

    start_response = client.post(
        f"/api/v1/sessions/{session_uid}/start",
        headers=headers,
    )
    assert start_response.status_code == 200

    check_results = [
        {
            "is_available": False,
            "status_code": 503,
            "response_time_ms": None,
            "error_message": "Service unavailable",
        },
        {
            "is_available": True,
            "status_code": 200,
            "response_time_ms": 125.0,
            "error_message": None,
        },
    ]

    async def fake_check_website(url):
        result = check_results.pop(0)
        return {
            "url": url,
            **result,
            "checked_at": datetime.now(timezone.utc),
        }

    monkeypatch.setattr(
        session_runner,
        "check_website",
        fake_check_website,
    )

    assert session_runner.execute_website_monitor_check(
        session_uid,
        website_url,
    ) is True

    assert session_runner.execute_website_monitor_check(
        session_uid,
        website_url,
    ) is True

    db = session_runner.SessionLocal()

    try:
        session = (
            db.query(AgentSession)
            .filter(AgentSession.session_uid == session_uid)
            .one()
        )

        incidents = (
            db.query(WebsiteMonitorIncident)
            .filter(WebsiteMonitorIncident.session_id == session.id)
            .all()
        )

        assert len(incidents) == 1
        assert incidents[0].status == "resolved"
        assert incidents[0].failure_count == 1
        assert incidents[0].resolved_at is not None
        assert incidents[0].last_failure_at is not None
    finally:
        db.close()

def test_new_failure_after_recovery_creates_new_incident(
    client,
    monkeypatch,
):
    from app.services import session_runner

    token = register_and_login_session_user(
        client,
        "repeated-outage@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}
    website_url = get_test_website_url()

    response = client.post(
        "/api/v1/sessions",
        headers=headers,
        json={
            "name": "Repeated Outage Test",
            "agent_type": "website_monitor",
            "task_config": {"url": website_url},
        },
    )
    assert response.status_code == 201
    session_uid = response.json()["session_uid"]

    start_response = client.post(
        f"/api/v1/sessions/{session_uid}/start",
        headers=headers,
    )
    assert start_response.status_code == 200

    results = [
        (False, 503),
        (True, 200),
        (False, 503),
    ]

    async def fake_check_website(url):
        available, status_code = results.pop(0)
        return {
            "url": url,
            "is_available": available,
            "status_code": status_code,
            "response_time_ms": 100 if available else None,
            "error_message": None if available else "Service unavailable",
            "checked_at": datetime.now(timezone.utc),
        }

    monkeypatch.setattr(
        session_runner,
        "check_website",
        fake_check_website,
    )

    for _ in range(3):
        assert session_runner.execute_website_monitor_check(
            session_uid,
            website_url,
        ) is True

    db = session_runner.SessionLocal()

    try:
        session = (
            db.query(AgentSession)
            .filter(AgentSession.session_uid == session_uid)
            .one()
        )

        incidents = (
            db.query(WebsiteMonitorIncident)
            .filter(WebsiteMonitorIncident.session_id == session.id)
            .order_by(WebsiteMonitorIncident.detected_at)
            .all()
        )

        assert len(incidents) == 2

        assert incidents[0].status == "resolved"
        assert incidents[0].failure_count == 1
        assert incidents[0].resolved_at is not None

        assert incidents[1].status == "open"
        assert incidents[1].failure_count == 1
        assert incidents[1].resolved_at is None
    finally:
        db.close()


def test_website_monitor_incidents_are_isolated_by_session(
    client,
    monkeypatch,
):
    from app.services import session_runner

    token = register_and_login_session_user(
        client,
        "incident-isolation@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}

    session_uids = []

    website_urls = [
        get_test_website_url(),
        get_test_website_url(),
    ]

    for name, url in zip(
        ["Monitor One", "Monitor Two"],
        website_urls,
    ):
        response = client.post(
            "/api/v1/sessions",
            headers=headers,
            json={
                "name": name,
                "agent_type": "website_monitor",
                "task_config": {"url": url},
            },
        )
        assert response.status_code == 201

        session_uid = response.json()["session_uid"]
        session_uids.append(session_uid)

        start_response = client.post(
            f"/api/v1/sessions/{session_uid}/start",
            headers=headers,
        )
        assert start_response.status_code == 200

    async def fake_check_website(url):
        return {
            "url": url,
            "is_available": False,
            "status_code": 503,
            "response_time_ms": None,
            "error_message": "Service unavailable",
            "checked_at": datetime.now(timezone.utc),
        }

    monkeypatch.setattr(
        session_runner,
        "check_website",
        fake_check_website,
    )

    for session_uid, url in zip(
        session_uids,
        website_urls,
    ):
        assert session_runner.execute_website_monitor_check(
            session_uid,
            url,
        ) is True

    db = session_runner.SessionLocal()

    try:
        sessions = (
            db.query(AgentSession)
            .filter(AgentSession.session_uid.in_(session_uids))
            .all()
        )

        assert len(sessions) == 2

        for session in sessions:
            incidents = (
                db.query(WebsiteMonitorIncident)
                .filter(
                    WebsiteMonitorIncident.session_id == session.id
                )
                .all()
            )

            assert len(incidents) == 1
            assert incidents[0].status == "open"
            assert incidents[0].failure_count == 1
    finally:
        db.close()


def test_website_monitor_incidents_returns_newest_first_with_pagination(client):
    from app.services import session_runner

    token = register_and_login_session_user(
        client,
        "incident-api-test@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}
    website_url = get_test_website_url()

    response = client.post(
        "/api/v1/sessions",
        headers=headers,
        json={
            "name": "Incident API Test",
            "agent_type": "website_monitor",
            "task_config": {"url": website_url},
        },
    )
    assert response.status_code == 201
    session_uid = response.json()["session_uid"]

    db = session_runner.SessionLocal()

    try:
        session = (
            db.query(AgentSession)
            .filter(AgentSession.session_uid == session_uid)
            .one()
        )

        base_time = datetime.now(timezone.utc)

        for index in range(5):
            detected_at = base_time + timedelta(minutes=index)

            db.add(
                WebsiteMonitorIncident(
                    session_id=session.id,
                    url=website_url,
                    status="resolved",
                    detected_at=detected_at,
                    last_failure_at=detected_at,
                    resolved_at=detected_at + timedelta(minutes=1),
                    failure_count=index + 1,
                )
            )

        db.commit()
    finally:
        db.close()

    first_page = client.get(
        f"/api/v1/sessions/{session_uid}/incidents?limit=2&offset=0",
        headers=headers,
    )

    assert first_page.status_code == 200
    first_data = first_page.json()
    assert len(first_data) == 2
    assert first_data[0]["failure_count"] == 5
    assert first_data[1]["failure_count"] == 4

    second_page = client.get(
        f"/api/v1/sessions/{session_uid}/incidents?limit=2&offset=2",
        headers=headers,
    )

    assert second_page.status_code == 200
    second_data = second_page.json()
    assert len(second_data) == 2
    assert second_data[0]["failure_count"] == 3
    assert second_data[1]["failure_count"] == 2


def test_website_monitor_incidents_returns_empty_list(client):
    token = register_and_login_session_user(
        client,
        "empty-incidents@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}

    website_url = get_test_website_url()

    response = client.post(
        "/api/v1/sessions",
        headers=headers,
        json={
            "name": "Empty Incident Test",
            "agent_type": "website_monitor",
            "task_config": {"url": website_url},
        },
    )

    assert response.status_code == 201
    session_uid = response.json()["session_uid"]

    incidents_response = client.get(
        f"/api/v1/sessions/{session_uid}/incidents",
        headers=headers,
    )

    assert incidents_response.status_code == 200
    assert incidents_response.json() == []

def test_other_user_cannot_access_website_monitor_incidents(client):
    owner_token = register_and_login_session_user(
        client,
        "incident-owner@example.com",
    )
    other_token = register_and_login_session_user(
        client,
        "incident-other@example.com",
    )
    website_url = get_test_website_url()

    create_response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={
            "name": "Private Incident Session",
            "agent_type": "website_monitor",
            "task_config": {"url": website_url},
        },
    )


    assert create_response.status_code == 201
    session_uid = create_response.json()["session_uid"]

    response = client.get(
        f"/api/v1/sessions/{session_uid}/incidents",
        headers={"Authorization": f"Bearer {other_token}"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Session not found"

def test_website_monitor_incidents_require_authentication(client):
    token = register_and_login_session_user(
        client,
        "incident-auth@example.com",
    )
    website_url = get_test_website_url()

    create_response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": "Incident Authentication Test",
            "agent_type": "website_monitor",
            "task_config": {"url": website_url},
        },
    )

    assert create_response.status_code == 201
    session_uid = create_response.json()["session_uid"]

    response = client.get(
        f"/api/v1/sessions/{session_uid}/incidents",
    )

    assert response.status_code == 401

def test_website_monitor_incidents_reject_process_monitor_session(client):
    token = register_and_login_session_user(
        client,
        "incident-process-test@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}

    agent_id = register_session_test_agent(client, token)

    response = client.post(
        "/api/v1/sessions",
        headers=headers,
        json={
            "name": "Process Monitor Incident Test",
            "agent_type": "process_monitor",
            "agent_id": agent_id,
            "task_config": {},
        },
    )

    assert response.status_code == 201
    session_uid = response.json()["session_uid"]

    incidents_response = client.get(
        f"/api/v1/sessions/{session_uid}/incidents",
        headers=headers,
    )

    assert incidents_response.status_code == 400
    assert incidents_response.json()["detail"] == (
        "Incidents are only available for website-monitor sessions"
    )

@pytest.mark.parametrize(
    ("query", "expected_status"),
    [
        ("limit=0", 422),
        ("limit=501", 422),
        ("offset=-1", 422),
    ],
)
def test_website_monitor_incidents_validate_pagination(
    client,
    query,
    expected_status,
):
    token = register_and_login_session_user(
        client,
        "incident-pagination-validation@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}
    website_url = get_test_website_url()

    create_response = client.post(
        "/api/v1/sessions",
        headers=headers,
        json={
            "name": "Pagination Validation Test",
            "agent_type": "website_monitor",
            "task_config": {"url": website_url},
        },
    )

    assert create_response.status_code == 201
    session_uid = create_response.json()["session_uid"]

    response = client.get(
        f"/api/v1/sessions/{session_uid}/incidents?{query}",
        headers=headers,
    )

    assert response.status_code == expected_status

def test_website_monitor_incident_summary_with_empty_history(client):
    token = register_and_login_session_user(
        client,
        "empty-incident-summary@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}
    website_url = get_test_website_url()

    create_response = client.post(
        "/api/v1/sessions",
        headers=headers,
        json={
            "name": "Empty Incident Summary",
            "agent_type": "website_monitor",
            "task_config": {"url": website_url},
        },
    )

    assert create_response.status_code == 201
    session_uid = create_response.json()["session_uid"]

    response = client.get(
        f"/api/v1/sessions/{session_uid}/incident-summary",
        headers=headers,
    )

    assert response.status_code == 200

    data = response.json()

    assert data["total_incidents"] == 0
    assert data["open_incidents"] == 0
    assert data["resolved_incidents"] == 0
    assert data["total_failures"] == 0
    assert data["latest_detected_at"] is None
    assert data["latest_resolved_at"] is None

def test_website_monitor_incident_summary_with_mixed_incidents(client):
    from app.services import session_runner

    token = register_and_login_session_user(
        client,
        "mixed-incident-summary@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}

    website_url = get_test_website_url()

    create_response = client.post(
        "/api/v1/sessions",
        headers=headers,
        json={
            "name": "Mixed Incident Summary",
            "agent_type": "website_monitor",
            "task_config": {"url": website_url},
        },
    )

    assert create_response.status_code == 201
    session_uid = create_response.json()["session_uid"]

    db = session_runner.SessionLocal()

    try:
        session = (
            db.query(AgentSession)
            .filter(AgentSession.session_uid == session_uid)
            .one()
        )

        base_time = datetime.now(timezone.utc)

        incidents = [
            WebsiteMonitorIncident(
                session_id=session.id,
                url=website_url,
                status="resolved",
                detected_at=base_time - timedelta(hours=3),
                last_failure_at=base_time - timedelta(hours=2),
                resolved_at=base_time - timedelta(hours=2),
                failure_count=2,
            ),
            WebsiteMonitorIncident(
                session_id=session.id,
                url=website_url,
                status="resolved",
                detected_at=base_time - timedelta(hours=1),
                last_failure_at=base_time - timedelta(minutes=40),
                resolved_at=base_time - timedelta(minutes=30),
                failure_count=3,
            ),
            WebsiteMonitorIncident(
                session_id=session.id,
                url=website_url,
                status="open",
                detected_at=base_time - timedelta(minutes=10),
                last_failure_at=base_time,
                resolved_at=None,
                failure_count=4,
            ),
        ]

        db.add_all(incidents)
        db.commit()
    finally:
        db.close()

    response = client.get(
        f"/api/v1/sessions/{session_uid}/incident-summary",
        headers=headers,
    )

    assert response.status_code == 200

    data = response.json()

    assert data["total_incidents"] == 3
    assert data["open_incidents"] == 1
    assert data["resolved_incidents"] == 2
    assert data["total_failures"] == 9
    assert data["latest_detected_at"] is not None
    assert data["latest_resolved_at"] is not None

def test_other_user_cannot_access_website_monitor_incident_summary(client):
    owner_token = register_and_login_session_user(
        client,
        "summary-owner@example.com",
    )
    other_token = register_and_login_session_user(
        client,
        "summary-other@example.com",
    )
    website_url = get_test_website_url()

    create_response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={
            "name": "Private Incident Summary",
            "agent_type": "website_monitor",
            "task_config": {"url": website_url},
        },
    )

    assert create_response.status_code == 201
    session_uid = create_response.json()["session_uid"]

    response = client.get(
        f"/api/v1/sessions/{session_uid}/incident-summary",
        headers={"Authorization": f"Bearer {other_token}"},
    )

    assert response.status_code == 404

def test_website_monitor_incident_summary_requires_authentication(client):
    token = register_and_login_session_user(
        client,
        "summary-auth@example.com",
    )
    website_url = get_test_website_url()
    create_response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": "Summary Authentication Test",
            "agent_type": "website_monitor",
            "task_config": {"url": website_url},
        },
    )

    assert create_response.status_code == 201
    session_uid = create_response.json()["session_uid"]

    response = client.get(
        f"/api/v1/sessions/{session_uid}/incident-summary",
    )

    assert response.status_code == 401

def test_website_monitor_incident_summary_rejects_process_monitor_session(client):
    token = register_and_login_session_user(
        client,
        "summary-process@example.com",
    )
    website_url = get_test_website_url()
    agent_id = register_session_test_agent(client, token)

    create_response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": "Process Monitor Summary Test",
            "agent_type": "process_monitor",
            "agent_id": agent_id,
            "task_config": {},
        },
    )

    assert create_response.status_code == 201
    session_uid = create_response.json()["session_uid"]

    response = client.get(
        f"/api/v1/sessions/{session_uid}/incident-summary",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 400


def test_team_member_can_view_shared_session_api(client):
    team_id, owner_token, members = create_session_test_team(
        client,
        "shared-session-owner@example.com",
        {
            "controller": "shared-session-controller@example.com",
            "viewer": "shared-session-viewer@example.com",
        },
    )

    owner_headers = {
        "Authorization": f"Bearer {owner_token}"
    }
    controller_headers = {
        "Authorization": f"Bearer {members['controller']}"
    }
    viewer_headers = {
        "Authorization": f"Bearer {members['viewer']}"
    }

    create_response = client.post(
        "/api/v1/sessions",
        headers=owner_headers,
        json={
            "name": "Shared Website Monitor",
            "agent_type": "website_monitor",
            "team_id": team_id,
            "task_config": {
                "url": get_test_website_url(),
                "interval_seconds": 60,
            },
        },
    )

    assert create_response.status_code == 201

    data = create_response.json()
    session_uid = data["session_uid"]

    assert data["team_id"] == team_id

    # Controller can view the shared session.
    controller_response = client.get(
        f"/api/v1/sessions/{session_uid}",
        headers=controller_headers,
    )
    assert controller_response.status_code == 200

    # Viewer can view the shared session.
    viewer_response = client.get(
        f"/api/v1/sessions/{session_uid}",
        headers=viewer_headers,
    )
    assert viewer_response.status_code == 200

    # Shared session appears in team members' session lists.
    viewer_list = client.get(
        "/api/v1/sessions",
        headers=viewer_headers,
    )

    assert viewer_list.status_code == 200
    assert any(
        item["session_uid"] == session_uid
        for item in viewer_list.json()
    )


def test_viewer_cannot_control_shared_session_api(client):
    team_id, owner_token, members = create_session_test_team(
        client,
        "viewer-control-owner@example.com",
        {
            "viewer": "viewer-control-member@example.com",
        },
    )

    create_response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={
            "name": "Viewer Permission Test",
            "agent_type": "website_monitor",
            "team_id": team_id,
            "task_config": {
                "url": get_test_website_url(),
            },
        },
    )

    assert create_response.status_code == 201
    session_uid = create_response.json()["session_uid"]

    response = client.post(
        f"/api/v1/sessions/{session_uid}/start",
        headers={
            "Authorization": f"Bearer {members['viewer']}"
        },
    )

    assert response.status_code == 403


def test_controller_can_control_shared_session_api(client):
    team_id, owner_token, members = create_session_test_team(
        client,
        "controller-owner@example.com",
        {
            "controller": "controller-member@example.com",
        },
    )

    create_response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={
            "name": "Controller Permission Test",
            "agent_type": "website_monitor",
            "team_id": team_id,
            "task_config": {
                "url": get_test_website_url(),
            },
        },
    )

    assert create_response.status_code == 201
    session_uid = create_response.json()["session_uid"]

    response = client.post(
        f"/api/v1/sessions/{session_uid}/start",
        headers={
            "Authorization": f"Bearer {members['controller']}"
        },
    )

    assert response.status_code == 200
    assert response.json()["status"] == "running"


def test_outsider_cannot_access_shared_session_api(client):
    team_id, owner_token, _ = create_session_test_team(
        client,
        "outsider-test-owner@example.com",
        {},
    )

    create_response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={
            "name": "Private Team Session",
            "agent_type": "website_monitor",
            "team_id": team_id,
            "task_config": {
                "url": get_test_website_url(),
            },
        },
    )

    assert create_response.status_code == 201
    session_uid = create_response.json()["session_uid"]

    outsider_token = register_and_login_session_user(
        client,
        "shared-session-outsider@example.com",
    )

    response = client.get(
        f"/api/v1/sessions/{session_uid}",
        headers={"Authorization": f"Bearer {outsider_token}"},
    )

    assert response.status_code == 404

def test_admin_can_control_shared_session_api(client):
    team_id, owner_token, members = create_session_test_team(
        client,
        "admin-session-owner@example.com",
        {"admin": "admin-session-member@example.com"},
    )

    create_response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={
            "name": "Admin Permission Test",
            "agent_type": "website_monitor",
            "team_id": team_id,
            "task_config": {"url": get_test_website_url()},
        },
    )

    assert create_response.status_code == 201
    session_uid = create_response.json()["session_uid"]

    response = client.post(
        f"/api/v1/sessions/{session_uid}/start",
        headers={"Authorization": f"Bearer {members['admin']}"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "running"

def test_viewer_cannot_create_team_session_api(client):
    team_id, _, members = create_session_test_team(
        client,
        "viewer-create-owner@example.com",
        {"viewer": "viewer-create-member@example.com"},
    )

    response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {members['viewer']}"},
        json={
            "name": "Viewer Created Session",
            "agent_type": "website_monitor",
            "team_id": team_id,
            "task_config": {"url": get_test_website_url()},
        },
    )

    assert response.status_code == 403

def test_personal_session_remains_private_api(client):
    owner_token = register_and_login_session_user(
        client, "personal-session-owner@example.com"
    )
    outsider_token = register_and_login_session_user(
        client, "personal-session-outsider@example.com"
    )

    create_response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={
            "name": "Personal Session",
            "agent_type": "website_monitor",
            "task_config": {"url": get_test_website_url()},
        },
    )

    assert create_response.status_code == 201
    session_uid = create_response.json()["session_uid"]

    response = client.get(
        f"/api/v1/sessions/{session_uid}",
        headers={"Authorization": f"Bearer {outsider_token}"},
    )

    assert response.status_code == 404

def test_removed_team_member_loses_shared_session_access(client):
    team_id, owner_token, members = create_session_test_team(
        client,
        "removed-member-owner@example.com",
        {"controller": "removed-session-member@example.com"},
    )

    create_response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={
            "name": "Membership Removal Test",
            "agent_type": "website_monitor",
            "team_id": team_id,
            "task_config": {"url": get_test_website_url()},
        },
    )

    assert create_response.status_code == 201
    session_uid = create_response.json()["session_uid"]

    # Verify the member initially has access.
    headers = {
        "Authorization": f"Bearer {members['controller']}"
    }

    assert client.get(
        f"/api/v1/sessions/{session_uid}",
        headers=headers,
    ).status_code == 200

    # Remove the member from the team.
    db = client.testing_session_local()

    try:
        from app.services.team_service import remove_team_member

        member = (
            db.query(User)
            .filter(
                User.email == "removed-session-member@example.com"
            )
            .one()
        )

        remove_team_member(db, team_id, member.id)

    finally:
        db.close()

    # The removed member must lose access immediately.
    response = client.get(
        f"/api/v1/sessions/{session_uid}",
        headers=headers,
    )

    assert response.status_code == 404

def test_controller_can_create_session_with_team_agent_api(client):
    team_id, owner_token, members = create_session_test_team(
        client,
        "team-agent-session-owner@example.com",
        {"controller": "team-agent-session-controller@example.com"},
    )

    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={
            "name": "Shared Session Agent",
            "hostname": "SHARED-SESSION-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
            "team_id": team_id,
        },
    )

    assert registration.status_code == 201
    agent_id = registration.json()["id"]
    db = client.testing_session_local()

    try:
        seed_capabilities(db)

        capability = (
            db.query(AgentCapability)
            .filter(
                AgentCapability.capability_key == "process_snapshot"
            )
            .one()
        )

        db.add(
            AgentCapabilityAssignment(
                agent_id=agent_id,
                capability_id=capability.id,
                version="1.0.0",
                is_enabled=True,
            )
        )
        db.commit()
    finally:
        db.close()

    response = client.post(
        "/api/v1/sessions",
        headers={
            "Authorization": f"Bearer {members['controller']}"
        },
        json={
            "name": "Shared Process Monitor",
            "agent_type": "process_monitor",
            "agent_id": agent_id,
            "task_config": {},
        },
    )

    assert response.status_code == 201
    assert response.json()["team_id"] == team_id
    assert response.json()["agent_id"] == agent_id

def test_viewer_cannot_create_session_with_team_agent_api(client):
    team_id, owner_token, members = create_session_test_team(
        client,
        "team-agent-viewer-owner@example.com",
        {"viewer": "team-agent-viewer@example.com"},
    )

    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={
            "name": "Viewer Restricted Agent",
            "hostname": "VIEWER-TEST-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
            "team_id": team_id,
        },
    )

    assert registration.status_code == 201
    agent_id = registration.json()["id"]

    response = client.post(
        "/api/v1/sessions",
        headers={
            "Authorization": f"Bearer {members['viewer']}"
        },
        json={
            "name": "Viewer Process Monitor",
            "agent_type": "process_monitor",
            "agent_id": agent_id,
            "task_config": {},
        },
    )

    assert response.status_code == 403


def create_individually_shared_agent_session(
    client,
    owner_email,
    recipient_email,
    permission=None,
):
    from app.models import AgentShare

    owner_token = register_and_login_session_user(
        client, owner_email
    )
    recipient_token = register_and_login_session_user(
        client, recipient_email
    )

    # Register a personal desktop agent.
    agent_id = register_session_test_agent(client, owner_token)

    # Create a session associated with that agent.
    response = client.post(
        "/api/v1/sessions",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={
            "name": "Individually Shared Agent Session",
            "agent_type": "process_monitor",
            "agent_id": agent_id,
            "task_config": {},
        },
    )

    assert response.status_code == 201
    session_uid = response.json()["session_uid"]

    # Grant individual access directly in the test database.
    db = client.testing_session_local()

    try:
        owner = (
            db.query(User)
            .filter(User.email == owner_email)
            .one()
        )
        recipient = (
            db.query(User)
            .filter(User.email == recipient_email)
            .one()
        )

        if permission is not None:
            db.add(
                AgentShare(
                    agent_id=agent_id,
                    shared_with_user_id=recipient.id,
                    granted_by_user_id=owner.id,
                    permission=permission,
                )
            )
            db.commit()
    finally:
        db.close()

    return owner_token, recipient_token, agent_id, session_uid


def test_individual_view_share_can_view_agent_session_api(client):
    _, recipient_token, _, session_uid = (
        create_individually_shared_agent_session(
            client,
            "individual-view-owner@example.com",
            "individual-view-recipient@example.com",
            "view",
        )
    )

    headers = {
        "Authorization": f"Bearer {recipient_token}"
    }

    # Can view the shared session.
    response = client.get(
        f"/api/v1/sessions/{session_uid}",
        headers=headers,
    )
    assert response.status_code == 200

    # Shared session appears in the session list.
    list_response = client.get(
        "/api/v1/sessions",
        headers=headers,
    )
    assert list_response.status_code == 200
    assert any(
        item["session_uid"] == session_uid
        for item in list_response.json()
    )

    # View permission must not allow lifecycle control.
    control_response = client.post(
        f"/api/v1/sessions/{session_uid}/start",
        headers=headers,
    )
    assert control_response.status_code == 403


def test_individual_control_share_can_control_agent_session_api(client):
    _, recipient_token, _, session_uid = (
        create_individually_shared_agent_session(
            client,
            "individual-control-owner@example.com",
            "individual-control-recipient@example.com",
            "control",
        )
    )

    headers = {
        "Authorization": f"Bearer {recipient_token}"
    }

    # Can view the shared session.
    view_response = client.get(
        f"/api/v1/sessions/{session_uid}",
        headers=headers,
    )
    assert view_response.status_code == 200

    # Control permission allows starting the session.
    control_response = client.post(
        f"/api/v1/sessions/{session_uid}/start",
        headers=headers,
    )

    assert control_response.status_code == 200
    assert control_response.json()["status"] == "running"


def test_unshared_user_cannot_access_agent_session_api(client):
    _, recipient_token, _, session_uid = (
        create_individually_shared_agent_session(
            client,
            "unshared-agent-owner@example.com",
            "unshared-agent-recipient@example.com",
            None,
        )
    )

    headers = {
        "Authorization": f"Bearer {recipient_token}"
    }

    # No individual share means no access.
    response = client.get(
        f"/api/v1/sessions/{session_uid}",
        headers=headers,
    )
    assert response.status_code == 404

    # The session must not appear in the user's session list.
    list_response = client.get(
        "/api/v1/sessions",
        headers=headers,
    )
    assert list_response.status_code == 200
    assert all(
        item["session_uid"] != session_uid
        for item in list_response.json()
    )
