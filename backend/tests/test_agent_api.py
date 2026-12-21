
import pytest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.core.database import Base, get_db
from app.models import (
    Team,
    TeamMember,
    Agent,
    AgentCapabilityAssignment,
)
from app.services.capability_registry_service import seed_capabilities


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

    def override_get_db():
        db = TestingSessionLocal()

        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    # Prevent startup recovery from accessing the development database.
    monkeypatch.setattr(
        "app.main.get_running_monitor_sessions",
        lambda: [],
    )

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
    engine.dispose()


def register_and_login(client, email):
    """Register a user and obtain an access token."""

    registration = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "full_name": "Agent API User",
            "password": "TestPassword123!",
        },
    )

    assert registration.status_code == 200

    login = client.post(
        "/api/v1/auth/login",
        json={
            "email": email,
            "password": "TestPassword123!",
        },
    )

    assert login.status_code == 200

    access_token = login.json()["access_token"]
    current_user = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert current_user.status_code == 200
    return access_token, current_user.json()["id"]


def register_agent_and_get_token(client, email):
    """Register a desktop agent and obtain its authentication token."""

    user_token, _ = register_and_login(client, email)

    response = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "Heartbeat Test Agent",
            "hostname": "TEST-PC-001",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    assert response.status_code == 201

    return response.json()["agent_token"]


def seed_test_capability_catalog():
    """Seed the capability catalog in the isolated test database."""

    db_generator = app.dependency_overrides[get_db]()
    db = next(db_generator)

    try:
        seed_capabilities(db)
    finally:
        db_generator.close()


def create_team_membership(
    creator_id,
    member_id,
    team_name="Test Team",
    role="member",
):
    """Create a team and add a specified member."""

    db_generator = app.dependency_overrides[get_db]()
    db = next(db_generator)

    try:
        team = Team(
            name=team_name,
            description="Agent API test team",
            created_by=creator_id,
        )

        db.add(team)
        db.commit()
        db.refresh(team)

        membership = TeamMember(
            team_id=team.id,
            user_id=member_id,
            role=role,
        )

        db.add(membership)
        db.commit()

        return team.id

    finally:
        db_generator.close()


def test_register_personal_agent_api(client):
    """Test registering an agent without a team."""

    token, user_id = register_and_login(
        client,
        "personalagent@example.com",
    )

    response = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": "Personal Desktop",
            "hostname": "DESKTOP-001",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )
    print("Registration response:", response.status_code, response.json())
    assert response.status_code == 201

    data = response.json()

    assert data["id"] is not None
    assert data["agent_uid"] is not None
    assert data["name"] == "Personal Desktop"
    assert data["team_id"] is None
    assert data["status"] == "offline"


def test_register_agent_with_team_api(client):
    """Team owners can register agents into their shared workspace."""

    token, user_id = register_and_login(
        client,
        "teamagent@example.com",
    )

    team_id = create_team_membership(
        creator_id=user_id,
        member_id=user_id,
        role="owner",
    )

    response = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": "Team Desktop",
            "hostname": "TEAM-PC-001",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
            "team_id": team_id,
        },
    )

    assert response.status_code == 201
    assert response.json()["team_id"] == team_id


def test_register_agent_for_non_member_api(client):
    """Reject agent registration by a non-team member."""

    _, owner_id = register_and_login(
        client,
        "teamowner@example.com",
    )

    outsider_token, outsider_id = register_and_login(
        client,
        "outsider@example.com",
    )

    team_id = create_team_membership(
        creator_id=owner_id,
        member_id=owner_id,
        team_name="Private Team",
        role="owner",
    )

    response = client.post(
        "/api/v1/agents/register",
        headers={
            "Authorization": f"Bearer {outsider_token}"
        },
        json={
            "name": "Unauthorized Agent",
            "hostname": "UNKNOWN-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
            "team_id": team_id,
        },
    )

    assert response.status_code == 403
    assert response.json()["detail"] == (
        "You do not have permission to register an agent for this team"
    )


@pytest.mark.parametrize("role", ["controller", "viewer", "member"])
def test_team_roles_without_registration_permission_are_denied_api(
    client,
    role,
):
    token, user_id = register_and_login(
        client,
        f"team-{role}-register@example.com",
    )
    owner_token, owner_id = register_and_login(
        client,
        f"team-{role}-owner@example.com",
    )
    team_id = create_team_membership(
        creator_id=owner_id,
        member_id=user_id,
        team_name=f"{role.title()} Registration Team",
        role=role,
    )

    response = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": "Unauthorized Team Agent",
            "hostname": "TEAM-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
            "team_id": team_id,
        },
    )

    assert response.status_code == 403
    assert response.json()["detail"] == (
        "You do not have permission to register an agent for this team"
    )


def test_team_admin_can_register_agent_api(client):
    token, admin_id = register_and_login(
        client,
        "team-admin-register@example.com",
    )
    _, owner_id = register_and_login(
        client,
        "team-admin-owner@example.com",
    )
    team_id = create_team_membership(
        creator_id=owner_id,
        member_id=admin_id,
        team_name="Admin Registration Team",
        role="admin",
    )

    response = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": "Admin Team Agent",
            "hostname": "ADMIN-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
            "team_id": team_id,
        },
    )

    assert response.status_code == 201
    assert response.json()["team_id"] == team_id


def test_register_agent_without_token_api(client):
    """Reject agent registration without authentication."""

    response = client.post(
        "/api/v1/agents/register",
        json={
            "name": "Unauthorized Desktop",
            "hostname": "UNKNOWN-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    assert response.status_code == 401


def test_register_agent_with_invalid_token_api(client):
    """Reject agent registration with an invalid JWT."""

    response = client.post(
        "/api/v1/agents/register",
        headers={
            "Authorization": "Bearer invalid-token"
        },
        json={
            "name": "Unauthorized Desktop",
            "hostname": "UNKNOWN-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    assert response.status_code == 401


def test_agent_heartbeat_success_api(client):
    """Test heartbeat creates an agent online activity."""

    user_token, _ = register_and_login(
        client,
        "heartbeat@example.com",
    )

    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "Heartbeat Test Agent",
            "hostname": "TEST-PC-001",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    assert registration.status_code == 201

    registration_data = registration.json()
    agent_id = registration_data["id"]
    agent_token = registration_data["agent_token"]

    response = client.post(
        "/api/v1/agents/heartbeat",
        headers={"Authorization": f"Bearer {agent_token}"},
    )

    assert response.status_code == 200

    data = response.json()

    assert data["agent_uid"] is not None
    assert data["status"] == "online"
    assert data["last_heartbeat"] is not None

    activity_response = client.get(
        f"/api/v1/dashboard/activity/{agent_id}?limit=10",
        headers={"Authorization": f"Bearer {user_token}"},
    )

    assert activity_response.status_code == 200

    activities = activity_response.json()

    assert any(
        activity["event_type"] == "agent_online"
        for activity in activities
    )
    # Simulate the agent going offline in the test database.
    db_generator = app.dependency_overrides[get_db]()
    db = next(db_generator)

    try:
        test_agent = db.query(Agent).filter(
            Agent.id == agent_id
        ).first()

        assert test_agent is not None

        test_agent.status = "offline"
        db.commit()
    finally:
        db_generator.close()

    # Send heartbeat again to simulate reconnecting.
    reconnect_response = client.post(
        "/api/v1/agents/heartbeat",
        headers={"Authorization": f"Bearer {agent_token}"},
    )

    assert reconnect_response.status_code == 200
    assert reconnect_response.json()["status"] == "online"

    # Verify exactly one reconnect activity was recorded.
    activity_response = client.get(
        f"/api/v1/dashboard/activity/{agent_id}?limit=20",
        headers={"Authorization": f"Bearer {user_token}"},
    )

    assert activity_response.status_code == 200

    activities = activity_response.json()

    restored_count = sum(
        activity["event_type"] == "agent_connection_restored"
        for activity in activities
    )

    assert restored_count == 1
    notification_response = client.get(
        "/api/v1/notifications",
        headers={"Authorization": f"Bearer {user_token}"},
    )

    assert notification_response.status_code == 200

    reconnect_notifications = [
        notification
        for notification in notification_response.json()
        if notification["event_type"] == "agent_connection_restored"
        and notification["agent_id"] == agent_id
    ]

    assert len(reconnect_notifications) == 1
    assert reconnect_notifications[0]["user_id"] == _

    # A normal repeated heartbeat must not create another reconnect alert.
    repeated_heartbeat = client.post(
        "/api/v1/agents/heartbeat",
        headers={"Authorization": f"Bearer {agent_token}"},
    )

    assert repeated_heartbeat.status_code == 200

    activity_response = client.get(
        f"/api/v1/dashboard/activity/{agent_id}?limit=20",
        headers={"Authorization": f"Bearer {user_token}"},
    )

    assert activity_response.status_code == 200

    activities = activity_response.json()

    restored_count_after_repeat = sum(
        activity["event_type"] == "agent_connection_restored"
        for activity in activities
    )

    assert restored_count_after_repeat == 1


def test_agent_heartbeat_without_token_api(client):
    """Reject heartbeat requests without authentication."""

    response = client.post(
        "/api/v1/agents/heartbeat",
    )

    assert response.status_code == 401

def test_agent_heartbeat_creates_online_event_despite_existing_activity(client):
    """Ensure unrelated activity does not prevent the initial online event."""

    user_token, _ = register_and_login(
        client,
        "heartbeat-existing-activity@example.com",
    )

    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "Heartbeat Existing Activity Agent",
            "hostname": "HEARTBEAT-TEST-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    assert registration.status_code == 201

    registration_data = registration.json()
    agent_id = registration_data["id"]
    agent_token = registration_data["agent_token"]

    agent_headers = {
        "Authorization": f"Bearer {agent_token}"
    }

    # Create an unrelated activity before the first heartbeat.
    metrics_response = client.post(
        "/api/v1/agents/metrics",
        headers=agent_headers,
        json=sample_metric_payload(),
    )

    assert metrics_response.status_code == 201

    # Send the first heartbeat.
    heartbeat_response = client.post(
        "/api/v1/agents/heartbeat",
        headers=agent_headers,
    )

    assert heartbeat_response.status_code == 200

    # Verify both the unrelated activity and online event exist.
    activity_response = client.get(
        f"/api/v1/dashboard/activity/{agent_id}?limit=20",
        headers={"Authorization": f"Bearer {user_token}"},
    )

    assert activity_response.status_code == 200

    activities = activity_response.json()
    event_types = [
        activity["event_type"]
        for activity in activities
    ]

    assert "metrics_update" in event_types
    assert "agent_online" in event_types

    assert event_types.count("agent_online") == 1

def test_agent_heartbeat_with_invalid_token_api(client):
    """Reject heartbeat requests with an invalid agent token."""

    response = client.post(
        "/api/v1/agents/heartbeat",
        headers={
            "Authorization": "Bearer invalid-agent-token"
        },
    )

    assert response.status_code == 401


def test_agent_connect_api(client):
    """Test creating a connection for an authenticated agent."""

    agent_token = register_agent_and_get_token(
        client,
        "connect@example.com",
    )

    response = client.post(
        "/api/v1/agents/connect",
        headers={
            "Authorization": f"Bearer {agent_token}"
        },
    )

    assert response.status_code == 201

    data = response.json()

    assert data["connection_uid"] is not None
    assert data["agent_id"] is not None
    assert data["status"] == "connected"
    assert data["connected_at"] is not None


def test_agent_disconnect_api(client):
    """Test disconnecting an agent's own connection."""

    agent_token = register_agent_and_get_token(
        client,
        "disconnect@example.com",
    )

    headers = {
        "Authorization": f"Bearer {agent_token}"
    }

    connect_response = client.post(
        "/api/v1/agents/connect",
        headers=headers,
    )

    assert connect_response.status_code == 201

    connection_uid = connect_response.json()["connection_uid"]

    disconnect_response = client.post(
        "/api/v1/agents/disconnect",
        headers=headers,
        json={
            "connection_uid": connection_uid,
            "reason": "Testing disconnection",
        },
    )

    assert disconnect_response.status_code == 200

    data = disconnect_response.json()

    assert data["connection_uid"] == connection_uid
    assert data["status"] == "disconnected"
    assert data["disconnected_at"] is not None
    assert data["disconnect_reason"] == "Testing disconnection"


def test_agent_connection_history_api(client):
    """Test retrieving connection history for an agent."""

    agent_token = register_agent_and_get_token(
        client,
        "history@example.com",
    )

    headers = {
        "Authorization": f"Bearer {agent_token}"
    }

    client.post(
        "/api/v1/agents/connect",
        headers=headers,
    )

    client.post(
        "/api/v1/agents/connect",
        headers=headers,
    )

    response = client.get(
        "/api/v1/agents/connections",
        headers=headers,
    )

    assert response.status_code == 200

    connections = response.json()

    assert len(connections) == 2
    assert all(
        connection["status"] == "connected"
        for connection in connections
    )


def test_agent_cannot_disconnect_another_agents_connection(client):
    """Prevent an agent from disconnecting another agent's session."""

    first_token = register_agent_and_get_token(
        client,
        "firstagent@example.com",
    )

    second_token = register_agent_and_get_token(
        client,
        "secondagent@example.com",
    )

    first_connection = client.post(
        "/api/v1/agents/connect",
        headers={
            "Authorization": f"Bearer {first_token}"
        },
    )

    assert first_connection.status_code == 201

    connection_uid = first_connection.json()["connection_uid"]

    response = client.post(
        "/api/v1/agents/disconnect",
        headers={
            "Authorization": f"Bearer {second_token}"
        },
        json={
            "connection_uid": connection_uid,
            "reason": "Unauthorized attempt",
        },
    )

    assert response.status_code == 404


def test_agent_connection_endpoints_require_authentication(client):
    """Reject connection requests without agent authentication."""

    connect_response = client.post(
        "/api/v1/agents/connect",
    )

    disconnect_response = client.post(
        "/api/v1/agents/disconnect",
        json={
            "connection_uid": "00000000-0000-0000-0000-000000000001",
        },
    )

    history_response = client.get(
        "/api/v1/agents/connections",
    )

    assert connect_response.status_code == 401
    assert disconnect_response.status_code == 401
    assert history_response.status_code == 401


def sample_metric_payload():
    """Return valid desktop resource metrics for API tests."""

    return {
        "cpu_usage": 45.5,
        "memory_usage": 65.0,
        "memory_total": 16_000_000_000,
        "memory_available": 5_600_000_000,
        "disk_usage": 70.0,
        "disk_total": 512_000_000_000,
        "disk_free": 153_600_000_000,
        "uptime_seconds": 86400,
    }


def test_submit_agent_metrics_api(client):
    """Test metrics submission creates a metrics activity."""

    user_token, _ = register_and_login(
        client,
        "metrics@example.com",
    )

    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "Metrics Test Agent",
            "hostname": "METRICS-PC-001",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    assert registration.status_code == 201

    registration_data = registration.json()
    agent_id = registration_data["id"]
    agent_token = registration_data["agent_token"]

    response = client.post(
        "/api/v1/agents/metrics",
        headers={"Authorization": f"Bearer {agent_token}"},
        json=sample_metric_payload(),
    )

    assert response.status_code == 201

    data = response.json()

    assert data["agent_id"] == agent_id
    assert data["cpu_usage"] == 45.5
    assert data["memory_usage"] == 65.0
    assert data["disk_usage"] == 70.0
    assert data["uptime_seconds"] == 86400
    assert data["recorded_at"] is not None

    activity_response = client.get(
        f"/api/v1/dashboard/activity/{agent_id}?limit=10",
        headers={"Authorization": f"Bearer {user_token}"},
    )

    assert activity_response.status_code == 200

    activities = activity_response.json()

    assert any(
        activity["event_type"] == "metrics_update"
        and activity["message"] == "System metrics updated"
        for activity in activities
    )


def test_get_agent_metrics_api(client):
    """Test retrieving resource metric history."""

    agent_token = register_agent_and_get_token(
        client,
        "metricshistory@example.com",
    )

    headers = {"Authorization": f"Bearer {agent_token}"}

    first_response = client.post(
        "/api/v1/agents/metrics",
        headers=headers,
        json=sample_metric_payload(),
    )

    second_payload = sample_metric_payload()
    second_payload["cpu_usage"] = 75.0

    second_response = client.post(
        "/api/v1/agents/metrics",
        headers=headers,
        json=second_payload,
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 201

    response = client.get(
        "/api/v1/agents/metrics",
        headers=headers,
    )

    assert response.status_code == 200

    metrics = response.json()

    assert len(metrics) == 2
    assert all(
        metric["agent_id"] == first_response.json()["agent_id"]
        for metric in metrics
    )


def test_agent_cannot_access_another_agents_metrics(client):
    """Ensure agents can retrieve only their own metrics."""

    first_token = register_agent_and_get_token(
        client,
        "firstmetrics@example.com",
    )

    second_token = register_agent_and_get_token(
        client,
        "secondmetrics@example.com",
    )

    first_response = client.post(
        "/api/v1/agents/metrics",
        headers={"Authorization": f"Bearer {first_token}"},
        json=sample_metric_payload(),
    )

    assert first_response.status_code == 201

    second_response = client.get(
        "/api/v1/agents/metrics",
        headers={"Authorization": f"Bearer {second_token}"},
    )

    assert second_response.status_code == 200
    assert second_response.json() == []


def test_submit_agent_metrics_without_authentication(client):
    """Reject metric submissions without agent authentication."""

    response = client.post(
        "/api/v1/agents/metrics",
        json=sample_metric_payload(),
    )

    assert response.status_code == 401


def test_get_agent_metrics_without_authentication(client):
    """Reject metric history requests without authentication."""

    response = client.get("/api/v1/agents/metrics")

    assert response.status_code == 401


def test_submit_invalid_agent_metrics_api(client):
    """Reject resource metrics containing invalid values."""

    agent_token = register_agent_and_get_token(
        client,
        "invalidmetrics@example.com",
    )

    payload = sample_metric_payload()
    payload["cpu_usage"] = 150.0

    response = client.post(
        "/api/v1/agents/metrics",
        headers={"Authorization": f"Bearer {agent_token}"},
        json=payload,
    )

    assert response.status_code == 422


def test_get_agent_metrics_rejects_invalid_limit(client):
    """Reject metric history requests with an invalid limit."""

    agent_token = register_agent_and_get_token(
        client,
        "invalidlimit@example.com",
    )

    response = client.get(
        "/api/v1/agents/metrics?limit=0",
        headers={"Authorization": f"Bearer {agent_token}"},
    )

    assert response.status_code == 422


def test_rotate_agent_token_success_api(client):
    """Test successful agent token rotation."""

    user_token, _ = register_and_login(
        client,
        "rotateagent@example.com",
    )

    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "Rotation Test Agent",
            "hostname": "ROTATION-PC",
            "operating_system": "Windows",
            "agent_version": "1.0.0",
        },
    )

    assert registration.status_code == 201

    agent_id = registration.json()["id"]

    response = client.post(
        f"/api/v1/agents/{agent_id}/rotate-token",
        headers={"Authorization": f"Bearer {user_token}"},
    )

    assert response.status_code == 200

    data = response.json()

    assert data["agent_id"] == agent_id
    assert data["agent_uid"] == registration.json()["agent_uid"]
    assert data["agent_token"]
    assert data["agent_token"] != registration.json()["agent_token"]


def test_old_agent_token_rejected_after_rotation(client):
    """Ensure the old token stops working after rotation."""

    user_token, _ = register_and_login(
        client,
        "oldtoken@example.com",
    )

    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "Old Token Test Agent",
            "hostname": "OLD-TOKEN-PC",
            "operating_system": "Windows",
            "agent_version": "1.0.0",
        },
    )

    old_token = registration.json()["agent_token"]
    agent_id = registration.json()["id"]

    rotation = client.post(
        f"/api/v1/agents/{agent_id}/rotate-token",
        headers={"Authorization": f"Bearer {user_token}"},
    )

    assert rotation.status_code == 200

    old_token_response = client.post(
        "/api/v1/agents/heartbeat",
        headers={"Authorization": f"Bearer {old_token}"},
    )

    assert old_token_response.status_code == 401


def test_new_agent_token_works_after_rotation(client):
    """Ensure the replacement token authenticates the agent."""

    user_token, _ = register_and_login(
        client,
        "newtoken@example.com",
    )

    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "New Token Test Agent",
            "hostname": "NEW-TOKEN-PC",
            "operating_system": "Windows",
            "agent_version": "1.0.0",
        },
    )

    agent_id = registration.json()["id"]

    rotation = client.post(
        f"/api/v1/agents/{agent_id}/rotate-token",
        headers={"Authorization": f"Bearer {user_token}"},
    )

    new_token = rotation.json()["agent_token"]

    response = client.post(
        "/api/v1/agents/heartbeat",
        headers={"Authorization": f"Bearer {new_token}"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "online"


def test_user_cannot_rotate_another_users_agent_token(client):
    """Prevent users from rotating agents they do not own."""

    owner_token, _ = register_and_login(
        client,
        "agentowner@example.com",
    )

    outsider_token, _ = register_and_login(
        client,
        "agentoutsider@example.com",
    )

    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={
            "name": "Owner Agent",
            "hostname": "OWNER-PC",
            "operating_system": "Windows",
            "agent_version": "1.0.0",
        },
    )

    agent_id = registration.json()["id"]

    response = client.post(
        f"/api/v1/agents/{agent_id}/rotate-token",
        headers={"Authorization": f"Bearer {outsider_token}"},
    )

    assert response.status_code == 404

def test_team_member_cannot_rotate_shared_agent_token(client):
    """Team members can access shared agents but cannot rotate their tokens."""

    owner_token, owner_id = register_and_login(
        client,
        "shared-token-owner@example.com",
    )

    member_token, member_id = register_and_login(
        client,
        "shared-token-member@example.com",
    )

    team_id = create_team_membership(
        creator_id=owner_id,
        member_id=owner_id,
        team_name="Shared Token Team",
        role="owner",
    )

    # Add the teammate to the owner's team.
    db_generator = app.dependency_overrides[get_db]()
    db = next(db_generator)

    try:
        db.add(
            TeamMember(
                team_id=team_id,
                user_id=member_id,
                role="member",
            )
        )
        db.commit()
    finally:
        db_generator.close()

    # Register an agent shared with the team.
    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={
            "name": "Shared Token Agent",
            "hostname": "SHARED-TOKEN-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
            "team_id": team_id,
        },
    )

    assert registration.status_code == 201
    agent_id = registration.json()["id"]

    # A teammate must not be allowed to rotate the owner's agent token.
    response = client.post(
        f"/api/v1/agents/{agent_id}/rotate-token",
        headers={"Authorization": f"Bearer {member_token}"},
    )

    assert response.status_code == 404

def test_rotate_agent_token_requires_authentication(client):
    """Reject token rotation without user authentication."""

    response = client.post(
        "/api/v1/agents/1/rotate-token",
    )

    assert response.status_code == 401

def sample_process_snapshot_payload():
    """Return a valid process snapshot for API tests."""

    return {
        "processes": [
            {
                "pid": 1234,
                "name": "example.exe",
                "status": "running",
                "cpu_percent": 12.5,
                "memory_rss": 64_000_000,
                "create_time": 1730000000.0,
            },
            {
                "pid": 5678,
                "name": "another.exe",
                "status": "sleeping",
                "cpu_percent": 0.0,
                "memory_rss": 32_000_000,
                "create_time": 1730000100.0,
            },
        ]
    }


def test_submit_agent_process_snapshot_api(client):
    """Test snapshot submission creates a process snapshot activity."""

    user_token, _ = register_and_login(
        client,
        "processsnapshot@example.com",
    )

    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "Heartbeat Test Agent",
            "hostname": "TEST-PC-001",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    assert registration.status_code == 201

    registration_data = registration.json()
    agent_id = registration_data["id"]
    agent_token = registration_data["agent_token"]

    response = client.post(
        "/api/v1/agents/processes",
        headers={"Authorization": f"Bearer {agent_token}"},
        json=sample_process_snapshot_payload(),
    )

    assert response.status_code == 201

    data = response.json()
    assert data["snapshot_uid"]
    assert data["process_count"] == 2
    assert data["is_complete"] is True

    partial_payload = sample_process_snapshot_payload()
    partial_payload["is_complete"] = False
    partial_response = client.post(
        "/api/v1/agents/processes",
        headers={"Authorization": f"Bearer {agent_token}"},
        json=partial_payload,
    )
    assert partial_response.status_code == 201
    assert partial_response.json()["is_complete"] is False

    latest_response = client.get(
        "/api/v1/agents/processes/latest",
        headers={"Authorization": f"Bearer {agent_token}"},
    )
    assert latest_response.status_code == 200
    assert latest_response.json()["is_complete"] is False

    overview_response = client.get(
        f"/api/v1/dashboard/overview/{agent_id}",
        headers={"Authorization": f"Bearer {user_token}"},
    )
    assert overview_response.status_code == 200
    assert overview_response.json()["process_snapshot_complete"] is False

    activity_response = client.get(
        f"/api/v1/dashboard/activity/{agent_id}?limit=10",
        headers={"Authorization": f"Bearer {user_token}"},
    )

    assert activity_response.status_code == 200

    activities = activity_response.json()

    assert any(
        activity["event_type"] == "process_snapshot"
        and activity["message"] == "Process snapshot received: 2 processes"
        for activity in activities
    )

def test_process_health_transitions_create_activity_once(client):
    """Health changes create alerts, but repeated states do not."""

    user_token, owner_id = register_and_login(
        client,
        "healthtransitions@example.com",
    )

    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "Health Transition Test Agent",
            "hostname": "HEALTH-TEST-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    assert registration.status_code == 201

    registration_data = registration.json()
    agent_id = registration_data["id"]
    agent_token = registration_data["agent_token"]

    agent_headers = {
        "Authorization": f"Bearer {registration_data['agent_token']}"
    }

    # First snapshot: healthy baseline, no health alert.
    payload = sample_process_snapshot_payload()
    payload["processes"][0]["health_status"] = "healthy"

    response = client.post(
        "/api/v1/agents/processes",
        headers=agent_headers,
        json=payload,
    )
    assert response.status_code == 201

    # Healthy -> warning: should create one warning activity.
    payload["processes"][0]["health_status"] = "warning"

    response = client.post(
        "/api/v1/agents/processes",
        headers=agent_headers,
        json=payload,
    )
    assert response.status_code == 201

    # Remain warning: should not create a duplicate warning.
    response = client.post(
        "/api/v1/agents/processes",
        headers=agent_headers,
        json=payload,
    )
    assert response.status_code == 201

    # Warning -> unhealthy: should create a critical activity.
    payload["processes"][0]["health_status"] = "unhealthy"

    response = client.post(
        "/api/v1/agents/processes",
        headers=agent_headers,
        json=payload,
    )
    assert response.status_code == 201

    # Unhealthy -> healthy: should create a recovery activity.
    payload["processes"][0]["health_status"] = "healthy"

    response = client.post(
        "/api/v1/agents/processes",
        headers=agent_headers,
        json=payload,
    )
    assert response.status_code == 201

    activity_response = client.get(
        f"/api/v1/dashboard/activity/{agent_id}?limit=100",
        headers={"Authorization": f"Bearer {user_token}"},
    )

    assert activity_response.status_code == 200

    activities = activity_response.json()
    event_types = [
        activity["event_type"]
        for activity in activities
    ]

    assert event_types.count("process_health_warning") == 1
    assert event_types.count("process_health_critical") == 1
    assert event_types.count("process_health_recovered") == 1
    notification_response = client.get(
        "/api/v1/notifications",
        headers={"Authorization": f"Bearer {user_token}"},
    )

    assert notification_response.status_code == 200

    notifications = [
        notification
        for notification in notification_response.json()
        if notification["agent_id"] == agent_id
    ]

    health_notifications = [
        notification
        for notification in notifications
        if notification["event_type"].startswith("process_health_")
    ]

    assert len(health_notifications) == 3

    assert {
        notification["event_type"]
        for notification in health_notifications
    } == {
        "process_health_warning",
        "process_health_critical",
        "process_health_recovered",
    }

    assert all(
        notification["user_id"] == owner_id
        for notification in health_notifications
    )

def test_submit_agent_process_snapshot_without_authentication(client):
    """Reject process snapshot submissions without agent authentication."""

    response = client.post(
        "/api/v1/agents/processes",
        json=sample_process_snapshot_payload(),
    )

    assert response.status_code == 401


def test_submit_invalid_agent_process_snapshot_api(client):
    """Reject process snapshots containing invalid process data."""

    agent_token = register_agent_and_get_token(
        client,
        "invalidprocesssnapshot@example.com",
    )

    payload = sample_process_snapshot_payload()
    payload["processes"][0]["pid"] = 0

    response = client.post(
        "/api/v1/agents/processes",
        headers={"Authorization": f"Bearer {agent_token}"},
        json=payload,
    )

    assert response.status_code == 422

def test_get_latest_agent_process_snapshot_api(client):
    agent_token = register_agent_and_get_token(
        client,
        "latestprocess@example.com",
    )

    submit_response = client.post(
        "/api/v1/agents/processes",
        headers={"Authorization": f"Bearer {agent_token}"},
        json=sample_process_snapshot_payload(),
    )

    assert submit_response.status_code == 201

    response = client.get(
        "/api/v1/agents/processes/latest",
        headers={"Authorization": f"Bearer {agent_token}"},
    )

    assert response.status_code == 200

    data = response.json()
    assert data["snapshot_uid"] == submit_response.json()["snapshot_uid"]
    assert data["process_count"] == 2
    assert len(data["processes"]) == 2
    assert data["processes"][0]["pid"] == 1234
    assert data["processes"][1]["pid"] == 5678


def test_get_latest_process_snapshot_without_snapshot_api(client):
    agent_token = register_agent_and_get_token(
        client,
        "nosnapshot@example.com",
    )

    response = client.get(
        "/api/v1/agents/processes/latest",
        headers={"Authorization": f"Bearer {agent_token}"},
    )

    assert response.status_code == 404


def test_get_latest_process_snapshot_without_authentication(client):
    response = client.get("/api/v1/agents/processes/latest")

    assert response.status_code == 401


def test_agent_cannot_access_another_agents_process_snapshot(client):
    first_agent_token = register_agent_and_get_token(
        client,
        "firstprocessagent@example.com",
    )
    second_agent_token = register_agent_and_get_token(
        client,
        "secondprocessagent@example.com",
    )

    submit_response = client.post(
        "/api/v1/agents/processes",
        headers={"Authorization": f"Bearer {first_agent_token}"},
        json=sample_process_snapshot_payload(),
    )

    assert submit_response.status_code == 201

    response = client.get(
        "/api/v1/agents/processes/latest",
        headers={"Authorization": f"Bearer {second_agent_token}"},
    )

    assert response.status_code == 404

def test_get_agent_process_snapshot_history_api(client):
    """Return snapshot history newest first with process counts."""
    agent_token = register_agent_and_get_token(
        client,
        "processhistory@example.com",
    )
    headers = {"Authorization": f"Bearer {agent_token}"}

    first_response = client.post(
        "/api/v1/agents/processes",
        headers=headers,
        json=sample_process_snapshot_payload(),
    )
    second_response = client.post(
        "/api/v1/agents/processes",
        headers=headers,
        json=sample_process_snapshot_payload(),
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 201

    response = client.get(
        "/api/v1/agents/processes/history",
        headers=headers,
    )

    assert response.status_code == 200
    data = response.json()

    assert len(data) == 2
    assert data[0]["snapshot_uid"] == second_response.json()["snapshot_uid"]
    assert data[1]["snapshot_uid"] == first_response.json()["snapshot_uid"]
    assert all(item["process_count"] == 2 for item in data)


def test_get_agent_process_snapshot_history_limit(client):
    """Respect the requested history limit."""
    agent_token = register_agent_and_get_token(
        client,
        "processhistorylimit@example.com",
    )
    headers = {"Authorization": f"Bearer {agent_token}"}

    for _ in range(3):
        submit_response = client.post(
            "/api/v1/agents/processes",
            headers=headers,
            json=sample_process_snapshot_payload(),
        )
        assert submit_response.status_code == 201

    response = client.get(
        "/api/v1/agents/processes/history?limit=2",
        headers=headers,
    )

    assert response.status_code == 200
    assert len(response.json()) == 2


def test_get_agent_process_snapshot_history_without_authentication(client):
    """Reject history requests without agent authentication."""
    response = client.get("/api/v1/agents/processes/history")

    assert response.status_code == 401


def test_agent_process_snapshot_history_is_isolated(client):
    """Only return process history belonging to the authenticated agent."""
    first_agent_token = register_agent_and_get_token(
        client,
        "firsthistoryagent@example.com",
    )
    second_agent_token = register_agent_and_get_token(
        client,
        "secondhistoryagent@example.com",
    )

    first_headers = {"Authorization": f"Bearer {first_agent_token}"}
    second_headers = {"Authorization": f"Bearer {second_agent_token}"}

    first_submit = client.post(
        "/api/v1/agents/processes",
        headers=first_headers,
        json=sample_process_snapshot_payload(),
    )
    second_submit = client.post(
        "/api/v1/agents/processes",
        headers=second_headers,
        json=sample_process_snapshot_payload(),
    )

    assert first_submit.status_code == 201
    assert second_submit.status_code == 201

    response = client.get(
        "/api/v1/agents/processes/history",
        headers=first_headers,
    )

    assert response.status_code == 200
    data = response.json()

    assert len(data) == 1
    assert data[0]["snapshot_uid"] == first_submit.json()["snapshot_uid"]

def test_get_agent_process_snapshot_by_uid_api(client):
    """Retrieve a specific process snapshot by its UID."""
    agent_token = register_agent_and_get_token(
        client,
        "processbyuid@example.com",
    )
    headers = {"Authorization": f"Bearer {agent_token}"}

    submit_response = client.post(
        "/api/v1/agents/processes",
        headers=headers,
        json=sample_process_snapshot_payload(),
    )
    assert submit_response.status_code == 201

    snapshot_uid = submit_response.json()["snapshot_uid"]

    response = client.get(
        f"/api/v1/agents/processes/{snapshot_uid}",
        headers=headers,
    )

    assert response.status_code == 200
    data = response.json()

    assert data["snapshot_uid"] == snapshot_uid
    assert data["process_count"] == 2
    assert len(data["processes"]) == 2
    assert data["processes"][0]["pid"] == 1234
    assert data["processes"][1]["pid"] == 5678


def test_get_agent_process_snapshot_by_uid_not_found(client):
    """Return 404 when the snapshot UID does not exist."""
    agent_token = register_agent_and_get_token(
        client,
        "processbyuidnotfound@example.com",
    )
    headers = {"Authorization": f"Bearer {agent_token}"}

    response = client.get(
        "/api/v1/agents/processes/"
        "00000000-0000-0000-0000-000000000000",
        headers=headers,
    )

    assert response.status_code == 404


def test_get_agent_process_snapshot_by_uid_without_authentication(client):
    """Reject snapshot lookup without agent authentication."""
    response = client.get(
        "/api/v1/agents/processes/"
        "00000000-0000-0000-0000-000000000000"
    )

    assert response.status_code == 401


def test_agent_cannot_access_another_agents_snapshot_by_uid(client):
    """Prevent agents from retrieving another agent's snapshot."""
    first_agent_token = register_agent_and_get_token(
        client,
        "firstsnapshotuidagent@example.com",
    )
    second_agent_token = register_agent_and_get_token(
        client,
        "secondsnapshotuidagent@example.com",
    )

    first_headers = {"Authorization": f"Bearer {first_agent_token}"}
    second_headers = {"Authorization": f"Bearer {second_agent_token}"}

    submit_response = client.post(
        "/api/v1/agents/processes",
        headers=first_headers,
        json=sample_process_snapshot_payload(),
    )
    assert submit_response.status_code == 201

    snapshot_uid = submit_response.json()["snapshot_uid"]

    response = client.get(
        f"/api/v1/agents/processes/{snapshot_uid}",
        headers=second_headers,
    )

    assert response.status_code == 404

def test_compare_agent_process_snapshots_api(client):
    """Compare added, removed, changed, and unchanged processes."""

    agent_token = register_agent_and_get_token(
        client,
        "processcompare@example.com",
    )
    headers = {"Authorization": f"Bearer {agent_token}"}

    first_payload = sample_process_snapshot_payload()
    unchanged_process = {
        "pid": 7777,
        "name": "unchanged.exe",
        "status": "running",
        "cpu_percent": 5.0,
        "memory_rss": 10_000_000,
        "create_time": 1730000200.0,
    }
    first_payload["processes"].append(unchanged_process)

    first_response = client.post(
        "/api/v1/agents/processes",
        headers=headers,
        json=first_payload,
    )
    assert first_response.status_code == 201

    second_payload = sample_process_snapshot_payload()
    second_payload["processes"][0]["cpu_percent"] = 20.0
    second_payload["processes"][0]["memory_rss"] = 72_000_000
    second_payload["processes"][0]["status"] = "sleeping"

    added_process = {
        "pid": 9999,
        "name": "newprocess.exe",
        "status": "running",
        "cpu_percent": 1.0,
        "memory_rss": 8_000_000,
        "create_time": 1730000300.0,
    }

    second_payload["processes"] = [
        second_payload["processes"][0],
        added_process,
        unchanged_process,
    ]

    second_response = client.post(
        "/api/v1/agents/processes",
        headers=headers,
        json=second_payload,
    )
    assert second_response.status_code == 201

    response = client.get(
        "/api/v1/agents/processes/compare",
        headers=headers,
        params={
            "first_snapshot_uid": first_response.json()["snapshot_uid"],
            "second_snapshot_uid": second_response.json()["snapshot_uid"],
        },
    )

    assert response.status_code == 200
    data = response.json()

    assert [item["pid"] for item in data["added_processes"]] == [9999]
    assert [item["pid"] for item in data["removed_processes"]] == [5678]

    changed = data["changed_processes"]
    assert len(changed) == 1
    assert changed[0]["current"]["pid"] == 1234
    assert changed[0]["cpu_percent_delta"] == 7.5
    assert changed[0]["memory_rss_delta"] == 8_000_000
    assert changed[0]["status_changed"] is True

    unchanged = data["unchanged_processes"]
    assert len(unchanged) == 1
    assert unchanged[0]["current"]["pid"] == 7777
    assert unchanged[0]["cpu_percent_delta"] == 0.0
    assert unchanged[0]["memory_rss_delta"] == 0
    assert unchanged[0]["status_changed"] is False

def test_compare_agent_process_snapshots_not_found(client):
    token = register_agent_and_get_token(
        client,
        email="compare-not-found@example.com",
    )

    response = client.get(
        "/api/v1/agents/processes/compare",
        params={
            "first_snapshot_uid": "00000000-0000-0000-0000-000000000001",
            "second_snapshot_uid": "00000000-0000-0000-0000-000000000002",
        },
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "One or both process snapshots not found"

def test_compare_agent_process_snapshots_agent_isolation(client):
    first_token = register_agent_and_get_token(
        client,
        email="compare-agent-a@example.com",
    )
    second_token = register_agent_and_get_token(
        client,
        email="compare-agent-b@example.com",
    )

    first_headers = {
        "Authorization": f"Bearer {first_token}"
    }
    second_headers = {
        "Authorization": f"Bearer {second_token}"
    }

    snapshot_response = client.post(
        "/api/v1/agents/processes",
        headers=first_headers,
        json=sample_process_snapshot_payload(),
    )
    assert snapshot_response.status_code == 201

    snapshot_uid = snapshot_response.json()["snapshot_uid"]

    response = client.get(
        "/api/v1/agents/processes/compare",
        headers=second_headers,
        params={
            "first_snapshot_uid": snapshot_uid,
            "second_snapshot_uid": snapshot_uid,
        },
    )

    assert response.status_code == 404


def test_request_stop_process_success_api(client):
    """Queue a stop-process command for the user's own agent."""

    user_token, _ = register_and_login(
        client,
        "stopprocessowner@example.com",
    )

    agent_registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "Stop Process Test Agent",
            "hostname": "STOP-TEST-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    assert agent_registration.status_code == 201

    agent_id = agent_registration.json()["id"]

    response = client.post(
        f"/api/v1/agents/{agent_id}/commands/stop-process",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "pid": 4321,
            "create_time": 123456.0,
            "process_name": "test-process.exe",
        },
    )

    assert response.status_code == 202

    data = response.json()

    assert data["command_uid"]
    assert data["target_create_time"] == 123456.0
    assert data["command_type"] == "stop_process"
    assert data["target_pid"] == 4321
    assert data["target_process_name"] == "test-process.exe"
    assert data["status"] == "pending"


def test_agent_claims_pending_stop_process_command_api(client):
    """Verify the agent can claim a queued stop-process command."""

    user_token, _ = register_and_login(
        client,
        "claimstopcommand@example.com",
    )

    agent_registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "Claim Command Test Agent",
            "hostname": "CLAIM-TEST-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    assert agent_registration.status_code == 201
    agent_id = agent_registration.json()["id"]
    agent_token = agent_registration.json()["agent_token"]

    queued = client.post(
        f"/api/v1/agents/{agent_id}/commands/stop-process",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "pid": 9876,
            "create_time": 456789.0,
            "process_name": "claim-test.exe",
        },
    )

    assert queued.status_code == 202
    command_uid = queued.json()["command_uid"]

    response = client.get(
        "/api/v1/agents/commands/pending",
        headers={"Authorization": f"Bearer {agent_token}"},
    )

    assert response.status_code == 200

    commands = response.json()
    assert len(commands) == 1
    assert commands[0]["command_uid"] == command_uid
    assert commands[0]["status"] == "claimed"
    assert commands[0]["claimed_at"] is not None


def test_agent_reports_stop_process_result_api(client):
    """Verify the agent can report a claimed command's result."""

    user_token, _ = register_and_login(
        client,
        "reportstopresult@example.com",
    )

    agent_registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "Report Result Test Agent",
            "hostname": "RESULT-TEST-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    assert agent_registration.status_code == 201
    agent_id = agent_registration.json()["id"]
    agent_token = agent_registration.json()["agent_token"]

    queued = client.post(
        f"/api/v1/agents/{agent_id}/commands/stop-process",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "pid": 6543,
            "create_time": 789123.0,
            "process_name": "result-test.exe",
        },
    )

    assert queued.status_code == 202
    command_uid = queued.json()["command_uid"]

    claimed = client.get(
        "/api/v1/agents/commands/pending",
        headers={"Authorization": f"Bearer {agent_token}"},
    )

    assert claimed.status_code == 200
    assert claimed.json()[0]["status"] == "claimed"

    response = client.post(
        f"/api/v1/agents/commands/{command_uid}/result",
        headers={"Authorization": f"Bearer {agent_token}"},
        json={
            "status": "succeeded",
            "result_message": "Process stopped successfully.",
        },
    )

    assert response.status_code == 200

    data = response.json()
    assert data["command_uid"] == command_uid
    assert data["status"] == "succeeded"
    assert data["result_message"] == "Process stopped successfully."
    assert data["completed_at"] is not None


def test_agent_can_reclaim_expired_command_claim(client):
    """An expired command claim becomes available again."""

    from datetime import datetime, timedelta, timezone

    from app.models import AgentCommand
    from app.core.database import get_db

    user_token, _ = register_and_login(
        client,
        "expiredclaim@example.com",
    )

    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "Expired Claim Agent",
            "hostname": "EXPIRED-CLAIM-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    agent_token = registration.json()["agent_token"]

    queued = client.post(
        f"/api/v1/agents/{registration.json()['id']}/commands/stop-process",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "pid": 9876,
            "create_time": 456789.0,
            "process_name": "expired-test.exe",
        },
    )

    command_uid = queued.json()["command_uid"]

    first_claim = client.get(
        "/api/v1/agents/commands/pending",
        headers={"Authorization": f"Bearer {agent_token}"},
    )

    assert first_claim.status_code == 200
    assert len(first_claim.json()) == 1

    db_generator = app.dependency_overrides[get_db]()
    db = next(db_generator)

    try:
        command = (
            db.query(AgentCommand)
            .filter(AgentCommand.command_uid == command_uid)
            .first()
        )
        command.claimed_at = datetime.now(timezone.utc) - timedelta(minutes=6)
        db.commit()
    finally:
        db_generator.close()

    second_claim = client.get(
        "/api/v1/agents/commands/pending",
        headers={"Authorization": f"Bearer {agent_token}"},
    )

    assert second_claim.status_code == 200
    assert len(second_claim.json()) == 1
    assert second_claim.json()[0]["command_uid"] == command_uid
    assert second_claim.json()[0]["status"] == "claimed"


def test_agent_can_retry_identical_command_result(client):
    """Identical result retries are accepted after successful persistence."""

    user_token, _ = register_and_login(
        client,
        "retryresult@example.com",
    )

    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "Retry Result Agent",
            "hostname": "RETRY-RESULT-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    agent_token = registration.json()["agent_token"]
    agent_id = registration.json()["id"]

    queued = client.post(
        f"/api/v1/agents/{agent_id}/commands/stop-process",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "pid": 6543,
            "create_time": 789123.0,
            "process_name": "retry-test.exe",
        },
    )

    command_uid = queued.json()["command_uid"]

    client.get(
        "/api/v1/agents/commands/pending",
        headers={"Authorization": f"Bearer {agent_token}"},
    )

    payload = {
        "status": "succeeded",
        "result_message": "Process stopped successfully.",
    }

    first = client.post(
        f"/api/v1/agents/commands/{command_uid}/result",
        headers={"Authorization": f"Bearer {agent_token}"},
        json=payload,
    )

    second = client.post(
        f"/api/v1/agents/commands/{command_uid}/result",
        headers={"Authorization": f"Bearer {agent_token}"},
        json=payload,
    )

    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["status"] == "succeeded"
    assert second.json()["result_message"] == payload["result_message"]


def test_agent_cannot_overwrite_recorded_command_result(client):
    """A conflicting retry cannot overwrite the original result."""

    user_token, _ = register_and_login(
        client,
        "conflictingresult@example.com",
    )

    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "Conflict Result Agent",
            "hostname": "CONFLICT-RESULT-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    agent_token = registration.json()["agent_token"]
    agent_id = registration.json()["id"]

    queued = client.post(
        f"/api/v1/agents/{agent_id}/commands/stop-process",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "pid": 7654,
            "create_time": 789456.0,
            "process_name": "conflict-test.exe",
        },
    )

    command_uid = queued.json()["command_uid"]

    client.get(
        "/api/v1/agents/commands/pending",
        headers={"Authorization": f"Bearer {agent_token}"},
    )

    endpoint = (
        f"/api/v1/agents/commands/{command_uid}/result"
    )
    headers = {"Authorization": f"Bearer {agent_token}"}

    first = client.post(
        endpoint,
        headers=headers,
        json={
            "status": "succeeded",
            "result_message": "Process stopped successfully.",
        },
    )

    conflicting = client.post(
        endpoint,
        headers=headers,
        json={
            "status": "failed",
            "result_message": "Conflicting result.",
        },
    )

    assert first.status_code == 200
    assert conflicting.status_code == 409

def test_metrics_activity_is_throttled(client):
    """Test repeated metrics submissions do not create duplicate activity."""

    user_token, _ = register_and_login(
        client,
        "metrics-throttle@example.com",
    )

    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "Metrics Throttle Agent",
            "hostname": "METRICS-THROTTLE-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    assert registration.status_code == 201

    registration_data = registration.json()
    agent_id = registration_data["id"]
    agent_token = registration_data["agent_token"]

    headers = {"Authorization": f"Bearer {agent_token}"}

    first_response = client.post(
        "/api/v1/agents/metrics",
        headers=headers,
        json=sample_metric_payload(),
    )
    second_response = client.post(
        "/api/v1/agents/metrics",
        headers=headers,
        json=sample_metric_payload(),
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 201

    activity_response = client.get(
        f"/api/v1/dashboard/activity/{agent_id}?limit=10",
        headers={"Authorization": f"Bearer {user_token}"},
    )

    assert activity_response.status_code == 200

    metrics_activities = [
        activity
        for activity in activity_response.json()
        if activity["event_type"] == "metrics_update"
    ]

    assert len(metrics_activities) == 1

def test_cpu_threshold_alerts_only_on_transition(client):
    """Create one CPU warning and one recovery alert without duplicates."""

    user_token, owner_id = register_and_login(
        client,
        "cpu-alert@example.com",
    )

    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "CPU Alert Test Agent",
            "hostname": "CPU-ALERT-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    assert registration.status_code == 201

    registration_data = registration.json()
    agent_id = registration_data["id"]
    agent_token = registration_data["agent_token"]

    headers = {"Authorization": f"Bearer {agent_token}"}

    # Baseline: CPU usage is normal.
    baseline = sample_metric_payload()
    client.post(
        "/api/v1/agents/metrics",
        headers=headers,
        json=baseline,
    )

    # CPU crosses the warning threshold.
    high_cpu = sample_metric_payload()
    high_cpu["cpu_usage"] = 90.0

    first_high_response = client.post(
        "/api/v1/agents/metrics",
        headers=headers,
        json=high_cpu,
    )

    # CPU remains high; this should not create another alert.
    second_high_response = client.post(
        "/api/v1/agents/metrics",
        headers=headers,
        json=high_cpu,
    )

    # CPU returns to normal; create a recovery alert.
    recovered_cpu = sample_metric_payload()
    recovered_cpu["cpu_usage"] = 40.0

    recovery_response = client.post(
        "/api/v1/agents/metrics",
        headers=headers,
        json=recovered_cpu,
    )

    assert first_high_response.status_code == 201
    assert second_high_response.status_code == 201
    assert recovery_response.status_code == 201

    activity_response = client.get(
        f"/api/v1/dashboard/activity/{agent_id}?limit=20",
        headers={"Authorization": f"Bearer {user_token}"},
    )

    assert activity_response.status_code == 200

    activities = activity_response.json()

    cpu_warning_activities = [
        activity
        for activity in activities
        if activity["event_type"] == "resource_threshold_warning"
        and "CPU" in activity["message"]
    ]

    cpu_recovery_activities = [
        activity
        for activity in activities
        if activity["event_type"] == "resource_threshold_recovered"
        and "CPU" in activity["message"]
    ]

    assert len(cpu_warning_activities) == 1
    assert len(cpu_recovery_activities) == 1
    notification_response = client.get(
        "/api/v1/notifications",
        headers={"Authorization": f"Bearer {user_token}"},
    )

    assert notification_response.status_code == 200

    notifications = notification_response.json()

    cpu_notifications = [
        notification
        for notification in notifications
        if notification["agent_id"] == agent_id
        and "CPU" in notification["message"]
    ]

    assert len(cpu_notifications) == 2

    event_types = {
        notification["event_type"]
        for notification in cpu_notifications
    }

    assert event_types == {
        "resource_threshold_warning",
        "resource_threshold_recovered",
    }

    assert all(
        notification["user_id"] == owner_id
        for notification in cpu_notifications
    )

def test_memory_and_disk_threshold_alerts_only_on_transition(client):
    """Create memory and disk alerts only when their status changes."""

    user_token, _ = register_and_login(
        client,
        "resource-alerts@example.com",
    )

    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "Resource Alert Test Agent",
            "hostname": "RESOURCE-ALERT-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    assert registration.status_code == 201

    registration_data = registration.json()
    agent_id = registration_data["id"]
    agent_token = registration_data["agent_token"]

    headers = {"Authorization": f"Bearer {agent_token}"}

    # Establish a normal baseline.
    baseline = sample_metric_payload()
    client.post(
        "/api/v1/agents/metrics",
        headers=headers,
        json=baseline,
    )

    # Both memory and disk cross their thresholds.
    high_resources = sample_metric_payload()
    high_resources["memory_usage"] = 90.0
    high_resources["disk_usage"] = 95.0

    client.post(
        "/api/v1/agents/metrics",
        headers=headers,
        json=high_resources,
    )

    # Both remain high; no duplicate warnings should be created.
    client.post(
        "/api/v1/agents/metrics",
        headers=headers,
        json=high_resources,
    )

    # Both recover.
    recovered_resources = sample_metric_payload()
    recovered_resources["memory_usage"] = 60.0
    recovered_resources["disk_usage"] = 70.0

    client.post(
        "/api/v1/agents/metrics",
        headers=headers,
        json=recovered_resources,
    )

    activity_response = client.get(
        f"/api/v1/dashboard/activity/{agent_id}?limit=20",
        headers={"Authorization": f"Bearer {user_token}"},
    )

    assert activity_response.status_code == 200

    activities = activity_response.json()

    for resource_name in ("Memory", "Disk"):
        warnings = [
            activity
            for activity in activities
            if activity["event_type"] == "resource_threshold_warning"
            and resource_name in activity["message"]
        ]

        recoveries = [
            activity
            for activity in activities
            if activity["event_type"] == "resource_threshold_recovered"
            and resource_name in activity["message"]
        ]

        assert len(warnings) == 1
        assert len(recoveries) == 1

def test_dashboard_team_member_can_view_shared_agent_api(client):
    """Team members can view shared agents; outsiders cannot."""

    owner_token, owner_id = register_and_login(
        client,
        "dashboard-owner@example.com",
    )
    member_token, member_id = register_and_login(
        client,
        "dashboard-member@example.com",
    )
    outsider_token, _ = register_and_login(
        client,
        "dashboard-outsider@example.com",
    )
    controller_token, controller_id = register_and_login(
        client,
        "dashboard-controller@example.com",
    )

    viewer_token, viewer_id = register_and_login(
        client,
        "dashboard-viewer@example.com",
    )

    team_id = create_team_membership(
        creator_id=owner_id,
        member_id=owner_id,
        team_name="Dashboard Shared Team",
        role="owner",
    )

    # Add the teammate to the owner's team.
    db_generator = app.dependency_overrides[get_db]()
    db = next(db_generator)

    try:
        db.add_all([
            TeamMember(
                team_id=team_id,
                user_id=member_id,
                role="member",
            ),
            TeamMember(
                team_id=team_id,
                user_id=controller_id,
                role="controller",
            ),
            TeamMember(
                team_id=team_id,
                user_id=viewer_id,
                role="viewer",
            ),
        ])
        db.commit()
    finally:
        db_generator.close()

    # Register an agent shared with the team.
    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={
            "name": "Shared Dashboard Agent",
            "hostname": "SHARED-DASHBOARD-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
            "team_id": team_id,
        },
    )

    assert registration.status_code == 201
    agent_id = registration.json()["id"]

    # Team member should see the shared agent.
    member_response = client.get(
        "/api/v1/dashboard/agents",
        headers={"Authorization": f"Bearer {member_token}"},
    )

    assert member_response.status_code == 200
    assert any(
        agent["id"] == agent_id
        for agent in member_response.json()
    )
    # Viewer should also see the shared agent.
    viewer_response = client.get(
        "/api/v1/dashboard/agents",
        headers={"Authorization": f"Bearer {viewer_token}"},
    )

    assert viewer_response.status_code == 200
    assert any(
        agent["id"] == agent_id
        for agent in viewer_response.json()
    )

    # Outsider should not see the shared agent.
    outsider_response = client.get(
        "/api/v1/dashboard/agents",
        headers={"Authorization": f"Bearer {outsider_token}"},
    )

    assert outsider_response.status_code == 200
    assert all(
        agent["id"] != agent_id
        for agent in outsider_response.json()
    )
    # Team member can request stopping a process on the shared agent.
    member_stop_response = client.post(
        f"/api/v1/agents/{agent_id}/commands/stop-process",
        headers={"Authorization": f"Bearer {member_token}"},
        json={
            "pid": 4321,
            "create_time": 123456.0,
            "process_name": "test-process.exe",
        },
    )

    assert member_stop_response.status_code == 202
    # Controller can stop a process on the shared agent.
    controller_stop_response = client.post(
        f"/api/v1/agents/{agent_id}/commands/stop-process",
        headers={"Authorization": f"Bearer {controller_token}"},
        json={
            "pid": 4322,
            "create_time": 123456.0,
            "process_name": "controller-test.exe",
        },
    )

    assert controller_stop_response.status_code == 202

    # Outsider cannot stop a process on the shared agent.
    outsider_stop_response = client.post(
        f"/api/v1/agents/{agent_id}/commands/stop-process",
        headers={"Authorization": f"Bearer {outsider_token}"},
        json={
            "pid": 4321,
            "create_time": 123456.0,
            "process_name": "test-process.exe",
        },
    )

    assert outsider_stop_response.status_code == 404
    # Viewer cannot stop a process on the shared agent.
    viewer_stop_response = client.post(
        f"/api/v1/agents/{agent_id}/commands/stop-process",
        headers={"Authorization": f"Bearer {viewer_token}"},
        json={
            "pid": 4323,
            "create_time": 123456.0,
            "process_name": "viewer-test.exe",
        },
    )

    assert viewer_stop_response.status_code == 404


def test_user_can_create_and_list_team(client):
    """A user can create a team and see it in their team list."""

    token, user_id = register_and_login(
        client,
        "team-owner@example.com",
    )
    headers = {"Authorization": f"Bearer {token}"}

    create_response = client.post(
        "/api/v1/teams",
        headers=headers,
        json={
            "name": "Development Team",
            "description": "Team API test",
        },
    )

    assert create_response.status_code == 201

    created_team = create_response.json()
    assert created_team["name"] == "Development Team"
    assert created_team["created_by"] == user_id
    assert len(created_team["members"]) == 1
    assert created_team["members"][0]["user_id"] == user_id
    assert created_team["members"][0]["role"] == "owner"

    list_response = client.get(
        "/api/v1/teams",
        headers=headers,
    )

    assert list_response.status_code == 200

    teams = list_response.json()
    assert len(teams) == 1
    assert teams[0]["id"] == created_team["id"]

def test_team_owner_can_manage_team_members(client):
    """Team owner can add, update, and remove a team member."""

    owner_token, owner_id = register_and_login(
        client,
        "team-manager@example.com",
    )
    member_token, member_id = register_and_login(
        client,
        "team-member@example.com",
    )

    owner_headers = {
        "Authorization": f"Bearer {owner_token}",
    }

    create_response = client.post(
        "/api/v1/teams",
        headers=owner_headers,
        json={"name": "Member Management Team"},
    )

    assert create_response.status_code == 201
    team_id = create_response.json()["id"]

    add_response = client.post(
        f"/api/v1/teams/{team_id}/members",
        headers=owner_headers,
        json={
            "user_id": member_id,
            "role": "member",
        },
    )

    assert add_response.status_code == 201
    assert add_response.json()["role"] == "member"

    update_response = client.patch(
        f"/api/v1/teams/{team_id}/members/{member_id}",
        headers=owner_headers,
        json={"role": "admin"},
    )

    assert update_response.status_code == 200
    assert update_response.json()["role"] == "admin"

    delete_response = client.delete(
        f"/api/v1/teams/{team_id}/members/{member_id}",
        headers=owner_headers,
    )

    assert delete_response.status_code == 200

    list_response = client.get(
        "/api/v1/teams",
        headers=owner_headers,
    )

    assert list_response.status_code == 200
    assert len(list_response.json()[0]["members"]) == 1
    assert list_response.json()[0]["members"][0]["user_id"] == owner_id

def test_team_member_cannot_add_another_member(client):
    owner_token, owner_id = register_and_login(
        client, "permission-owner@example.com"
    )
    member_token, member_id = register_and_login(
        client, "permission-member@example.com"
    )
    new_user_token, new_user_id = register_and_login(
        client, "permission-new@example.com"
    )

    owner_headers = {"Authorization": f"Bearer {owner_token}"}
    member_headers = {"Authorization": f"Bearer {member_token}"}

    team_response = client.post(
        "/api/v1/teams",
        json={"name": "Permission Test Team"},
        headers=owner_headers,
    )
    assert team_response.status_code == 201
    team_id = team_response.json()["id"]

    add_member_response = client.post(
        f"/api/v1/teams/{team_id}/members",
        json={"user_id": member_id, "role": "member"},
        headers=owner_headers,
    )
    assert add_member_response.status_code == 201

    denied_response = client.post(
        f"/api/v1/teams/{team_id}/members",
        json={"user_id": new_user_id, "role": "member"},
        headers=member_headers,
    )

    assert denied_response.status_code == 403

def test_team_admin_cannot_change_member_role(client):
    owner_token, owner_id = register_and_login(
        client, "role-owner@example.com"
    )
    admin_token, admin_id = register_and_login(
        client, "role-admin@example.com"
    )
    member_token, member_id = register_and_login(
        client, "role-member@example.com"
    )

    owner_headers = {"Authorization": f"Bearer {owner_token}"}
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    team_response = client.post(
        "/api/v1/teams",
        json={"name": "Admin Role Test Team"},
        headers=owner_headers,
    )
    assert team_response.status_code == 201
    team_id = team_response.json()["id"]

    # Owner adds the admin.
    response = client.post(
        f"/api/v1/teams/{team_id}/members",
        json={"user_id": admin_id, "role": "admin"},
        headers=owner_headers,
    )
    assert response.status_code == 201

    # Owner adds an ordinary member.
    response = client.post(
        f"/api/v1/teams/{team_id}/members",
        json={"user_id": member_id, "role": "member"},
        headers=owner_headers,
    )
    assert response.status_code == 201

    # Admin tries to promote the member to admin.
    denied_response = client.patch(
        f"/api/v1/teams/{team_id}/members/{member_id}",
        json={"role": "admin"},
        headers=admin_headers,
    )

    assert denied_response.status_code == 403

def test_team_admin_cannot_add_another_admin(client):
    owner_token, owner_id = register_and_login(
        client, "add-admin-owner@example.com"
    )
    admin_token, admin_id = register_and_login(
        client, "add-admin-admin@example.com"
    )
    new_user_token, new_user_id = register_and_login(
        client, "add-admin-new@example.com"
    )

    owner_headers = {"Authorization": f"Bearer {owner_token}"}
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    team_response = client.post(
        "/api/v1/teams",
        json={"name": "Admin Add Test Team"},
        headers=owner_headers,
    )
    assert team_response.status_code == 201
    team_id = team_response.json()["id"]

    response = client.post(
        f"/api/v1/teams/{team_id}/members",
        json={"user_id": admin_id, "role": "admin"},
        headers=owner_headers,
    )
    assert response.status_code == 201

    denied_response = client.post(
        f"/api/v1/teams/{team_id}/members",
        json={"user_id": new_user_id, "role": "admin"},
        headers=admin_headers,
    )

    assert denied_response.status_code == 403

def test_team_admin_cannot_remove_another_admin(client):
    owner_token, owner_id = register_and_login(
        client, "remove-admin-owner@example.com"
    )
    admin_token, admin_id = register_and_login(
        client, "remove-admin-admin@example.com"
    )
    another_admin_token, another_admin_id = register_and_login(
        client, "remove-admin-target@example.com"
    )

    owner_headers = {"Authorization": f"Bearer {owner_token}"}
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    team_response = client.post(
        "/api/v1/teams",
        json={"name": "Admin Remove Test Team"},
        headers=owner_headers,
    )
    assert team_response.status_code == 201
    team_id = team_response.json()["id"]

    response = client.post(
        f"/api/v1/teams/{team_id}/members",
        json={"user_id": admin_id, "role": "admin"},
        headers=owner_headers,
    )
    assert response.status_code == 201

    response = client.post(
        f"/api/v1/teams/{team_id}/members",
        json={"user_id": another_admin_id, "role": "admin"},
        headers=owner_headers,
    )
    assert response.status_code == 201

    denied_response = client.delete(
        f"/api/v1/teams/{team_id}/members/{another_admin_id}",
        headers=admin_headers,
    )

    assert denied_response.status_code == 403

def test_team_owner_cannot_remove_themselves(client):
    owner_token, owner_id = register_and_login(
        client, "self-remove-owner@example.com"
    )

    owner_headers = {"Authorization": f"Bearer {owner_token}"}

    team_response = client.post(
        "/api/v1/teams",
        json={"name": "Owner Self Remove Test"},
        headers=owner_headers,
    )
    assert team_response.status_code == 201
    team_id = team_response.json()["id"]

    denied_response = client.delete(
        f"/api/v1/teams/{team_id}/members/{owner_id}",
        headers=owner_headers,
    )

    assert denied_response.status_code == 400

def test_team_member_can_list_members_but_nonmember_is_denied(client):
    owner_token, owner_id = register_and_login(
        client, "list-team-owner@example.com"
    )
    member_token, member_id = register_and_login(
        client, "list-team-member@example.com"
    )
    outsider_token, outsider_id = register_and_login(
        client, "list-team-outsider@example.com"
    )

    owner_headers = {"Authorization": f"Bearer {owner_token}"}
    member_headers = {"Authorization": f"Bearer {member_token}"}
    outsider_headers = {"Authorization": f"Bearer {outsider_token}"}

    team_response = client.post(
        "/api/v1/teams",
        json={"name": "Member Listing Test Team"},
        headers=owner_headers,
    )
    assert team_response.status_code == 201
    team_id = team_response.json()["id"]

    add_response = client.post(
        f"/api/v1/teams/{team_id}/members",
        json={"user_id": member_id, "role": "member"},
        headers=owner_headers,
    )
    assert add_response.status_code == 201

    # A team member can view the member list.
    list_response = client.get(
        f"/api/v1/teams/{team_id}/members",
        headers=member_headers,
    )
    assert list_response.status_code == 200

    listed_user_ids = {
        item["user_id"] for item in list_response.json()
    }
    assert owner_id in listed_user_ids
    assert member_id in listed_user_ids
    assert outsider_id not in listed_user_ids

    # A nonmember cannot view the team member list.
    denied_response = client.get(
        f"/api/v1/teams/{team_id}/members",
        headers=outsider_headers,
    )
    assert denied_response.status_code == 403


def test_create_team_rejects_whitespace_only_name(client):
    """Reject team names that contain only whitespace."""

    token, _ = register_and_login(
        client,
        "whitespace-team-name@example.com",
    )

    response = client.post(
        "/api/v1/teams",
        headers={"Authorization": f"Bearer {token}"},
        json={"name": "   "},
    )

    assert response.status_code == 422

def test_dashboard_resource_report_api(client):
    """Test dashboard returns a resource report for an owned agent."""

    user_token, _ = register_and_login(
        client,
        "resource-report@example.com",
    )

    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "Resource Report Agent",
            "hostname": "RESOURCE-REPORT-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    assert registration.status_code == 201

    registration_data = registration.json()
    agent_id = registration_data["id"]
    agent_token = registration_data["agent_token"]

    metrics_response = client.post(
        "/api/v1/agents/metrics",
        headers={"Authorization": f"Bearer {agent_token}"},
        json=sample_metric_payload(),
    )

    assert metrics_response.status_code == 201

    report_response = client.get(
        f"/api/v1/dashboard/resource-report/{agent_id}",
        headers={"Authorization": f"Bearer {user_token}"},
    )

    assert report_response.status_code == 200

    report = report_response.json()

    assert report["agent_id"] == agent_id
    assert report["sample_count"] == 1

    assert report["cpu_usage"]["average"] == 45.5
    assert report["cpu_usage"]["maximum"] == 45.5

    assert report["memory_usage"]["average"] == 65.0
    assert report["memory_usage"]["maximum"] == 65.0

    assert report["disk_usage"]["average"] == 70.0
    assert report["disk_usage"]["maximum"] == 70.0

    assert report["latest_uptime_seconds"] == 86400
    assert report["period_start"] is not None
    assert report["period_end"] is not None


def test_dashboard_resource_report_returns_404_without_metrics(client):
    """Test dashboard returns 404 when an agent has no metrics."""

    user_token, _ = register_and_login(
        client,
        "resource-report-empty@example.com",
    )

    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "Agent Without Metrics",
            "hostname": "EMPTY-RESOURCE-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    assert registration.status_code == 201

    agent_id = registration.json()["id"]

    report_response = client.get(
        f"/api/v1/dashboard/resource-report/{agent_id}",
        headers={"Authorization": f"Bearer {user_token}"},
    )

    assert report_response.status_code == 404
    assert report_response.json()["detail"] == (
        "No resource metrics available for this agent"
    )


def test_dashboard_resource_report_rejects_agent_owned_by_another_user(client):
    """Test users cannot view another user's resource report."""

    owner_token, _ = register_and_login(
        client,
        "resource-report-owner@example.com",
    )

    outsider_token, _ = register_and_login(
        client,
        "resource-report-outsider@example.com",
    )

    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={
            "name": "Private Resource Agent",
            "hostname": "PRIVATE-RESOURCE-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    assert registration.status_code == 201

    agent_id = registration.json()["id"]

    report_response = client.get(
        f"/api/v1/dashboard/resource-report/{agent_id}",
        headers={"Authorization": f"Bearer {outsider_token}"},
    )

    assert report_response.status_code == 404
    assert report_response.json()["detail"] == "Agent not found"


def test_dashboard_metrics_history_api(client):
    """Test dashboard returns resource metrics history for an owned agent."""

    user_token, _ = register_and_login(
        client,
        "metrics-history@example.com",
    )

    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "Metrics History Agent",
            "hostname": "METRICS-HISTORY-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    assert registration.status_code == 201

    registration_data = registration.json()
    agent_id = registration_data["id"]
    agent_token = registration_data["agent_token"]

    metrics_response = client.post(
        "/api/v1/agents/metrics",
        headers={"Authorization": f"Bearer {agent_token}"},
        json=sample_metric_payload(),
    )

    assert metrics_response.status_code == 201

    history_response = client.get(
        f"/api/v1/dashboard/metrics-history/{agent_id}?limit=10",
        headers={"Authorization": f"Bearer {user_token}"},
    )

    assert history_response.status_code == 200

    history = history_response.json()

    assert len(history) == 1
    assert history[0]["agent_id"] == agent_id
    assert history[0]["cpu_usage"] == 45.5
    assert history[0]["memory_usage"] == 65.0
    assert history[0]["disk_usage"] == 70.0
    assert history[0]["uptime_seconds"] == 86400
    assert history[0]["recorded_at"] is not None


def test_dashboard_metrics_history_rejects_invalid_limit(client):
    """Test dashboard metrics history rejects limits outside 1-1000."""

    user_token, _ = register_and_login(
        client,
        "metrics-history-limit@example.com",
    )

    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "Metrics Limit Agent",
            "hostname": "METRICS-LIMIT-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    assert registration.status_code == 201

    agent_id = registration.json()["id"]

    for invalid_limit in (0, 1001):
        response = client.get(
            f"/api/v1/dashboard/metrics-history/{agent_id}"
            f"?limit={invalid_limit}",
            headers={"Authorization": f"Bearer {user_token}"},
        )

        assert response.status_code == 422


def test_dashboard_metrics_history_rejects_agent_owned_by_another_user(client):
    """Test users cannot view another user's metrics history."""

    owner_token, _ = register_and_login(
        client,
        "metrics-history-owner@example.com",
    )

    outsider_token, _ = register_and_login(
        client,
        "metrics-history-outsider@example.com",
    )

    registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={
            "name": "Private Metrics Agent",
            "hostname": "PRIVATE-METRICS-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    assert registration.status_code == 201

    agent_id = registration.json()["id"]

    response = client.get(
        f"/api/v1/dashboard/metrics-history/{agent_id}",
        headers={"Authorization": f"Bearer {outsider_token}"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Agent not found"


def test_user_can_only_get_their_own_command_status(client):
    """A user can read their command status but not another user's."""

    user_token, _ = register_and_login(
        client,
        "commandstatusowner@example.com",
    )

    agent_registration = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "name": "Command Status Test Agent",
            "hostname": "COMMAND-STATUS-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    assert agent_registration.status_code == 201
    agent_id = agent_registration.json()["id"]

    queued = client.post(
        f"/api/v1/agents/{agent_id}/commands/stop-process",
        headers={"Authorization": f"Bearer {user_token}"},
        json={
            "pid": 4321,
            "create_time": 123456.0,
            "process_name": "status-test.exe",
        },
    )

    assert queued.status_code == 202
    command_uid = queued.json()["command_uid"]

    # The command owner can retrieve the status.
    own_response = client.get(
        f"/api/v1/agents/commands/{command_uid}",
        headers={"Authorization": f"Bearer {user_token}"},
    )

    assert own_response.status_code == 200
    assert own_response.json()["command_uid"] == command_uid
    assert own_response.json()["status"] == "pending"

    # A different user cannot retrieve this command.
    other_user_token, _ = register_and_login(
        client,
        "commandstatusother@example.com",
    )

    other_response = client.get(
        f"/api/v1/agents/commands/{command_uid}",
        headers={"Authorization": f"Bearer {other_user_token}"},
    )

    assert other_response.status_code == 404


def test_submit_empty_process_snapshot_api(client):
    """Allow submitting and retrieving an empty process snapshot."""

    agent_token = register_agent_and_get_token(
        client,
        "emptyprocess@example.com",
    )
    headers = {"Authorization": f"Bearer {agent_token}"}

    response = client.post(
        "/api/v1/agents/processes",
        headers=headers,
        json={"processes": []},
    )

    assert response.status_code == 201
    data = response.json()
    assert data["snapshot_uid"]
    assert data["process_count"] == 0

    latest = client.get(
        "/api/v1/agents/processes/latest",
        headers=headers,
    )

    assert latest.status_code == 200
    latest_data = latest.json()
    assert latest_data["snapshot_uid"] == data["snapshot_uid"]
    assert latest_data["process_count"] == 0
    assert latest_data["processes"] == []


def test_get_empty_process_snapshot_by_uid_api(client):
    """Retrieve an existing empty snapshot by its UID."""

    agent_token = register_agent_and_get_token(
        client,
        "emptyprocessuid@example.com",
    )
    headers = {"Authorization": f"Bearer {agent_token}"}

    submission = client.post(
        "/api/v1/agents/processes",
        headers=headers,
        json={"processes": []},
    )

    assert submission.status_code == 201
    snapshot_uid = submission.json()["snapshot_uid"]

    response = client.get(
        f"/api/v1/agents/processes/{snapshot_uid}",
        headers=headers,
    )

    assert response.status_code == 200
    data = response.json()
    assert data["snapshot_uid"] == snapshot_uid
    assert data["process_count"] == 0
    assert data["processes"] == []


def test_empty_process_snapshot_is_included_in_history(client):
    """Include empty snapshots in process snapshot history."""

    agent_token = register_agent_and_get_token(
        client,
        "emptyprocesshistory@example.com",
    )
    headers = {"Authorization": f"Bearer {agent_token}"}

    populated = client.post(
        "/api/v1/agents/processes",
        headers=headers,
        json=sample_process_snapshot_payload(),
    )

    empty = client.post(
        "/api/v1/agents/processes",
        headers=headers,
        json={"processes": []},
    )

    assert populated.status_code == 201
    assert empty.status_code == 201

    response = client.get(
        "/api/v1/agents/processes/history",
        headers=headers,
    )

    assert response.status_code == 200
    history = response.json()

    assert len(history) == 2
    assert history[0]["snapshot_uid"] == empty.json()["snapshot_uid"]
    assert history[0]["process_count"] == 0
    assert history[1]["snapshot_uid"] == populated.json()["snapshot_uid"]
    assert history[1]["process_count"] == 2


def test_compare_populated_snapshot_with_empty_snapshot(client):
    """Identify all processes as terminated when comparing with an empty snapshot."""

    agent_token = register_agent_and_get_token(
        client,
        "emptyprocesscompare@example.com",
    )
    headers = {"Authorization": f"Bearer {agent_token}"}

    populated = client.post(
        "/api/v1/agents/processes",
        headers=headers,
        json=sample_process_snapshot_payload(),
    )

    empty = client.post(
        "/api/v1/agents/processes",
        headers=headers,
        json={"processes": []},
    )

    assert populated.status_code == 201
    assert empty.status_code == 201

    response = client.get(
        "/api/v1/agents/processes/compare",
        headers=headers,
        params={
            "first_snapshot_uid": populated.json()["snapshot_uid"],
            "second_snapshot_uid": empty.json()["snapshot_uid"],
        },
    )

    assert response.status_code == 200
    data = response.json()

    assert data["added_processes"] == []
    assert sorted(
        process["pid"] for process in data["removed_processes"]
    ) == [1234, 5678]
    assert data["changed_processes"] == []
    assert data["unchanged_processes"] == []


def test_compare_empty_snapshot_with_populated_snapshot(client):
    """Identify all processes as added when comparing from an empty snapshot."""

    agent_token = register_agent_and_get_token(
        client,
        "emptyprocesscompareadded@example.com",
    )
    headers = {"Authorization": f"Bearer {agent_token}"}

    empty = client.post(
        "/api/v1/agents/processes",
        headers=headers,
        json={"processes": []},
    )

    populated = client.post(
        "/api/v1/agents/processes",
        headers=headers,
        json=sample_process_snapshot_payload(),
    )

    assert empty.status_code == 201
    assert populated.status_code == 201

    response = client.get(
        "/api/v1/agents/processes/compare",
        headers=headers,
        params={
            "first_snapshot_uid": empty.json()["snapshot_uid"],
            "second_snapshot_uid": populated.json()["snapshot_uid"],
        },
    )

    assert response.status_code == 200
    data = response.json()

    assert sorted(
        process["pid"] for process in data["added_processes"]
    ) == [1234, 5678]
    assert data["removed_processes"] == []
    assert data["changed_processes"] == []
    assert data["unchanged_processes"] == []


def test_agent_reports_capabilities_api(client):
    """Test successful capability reporting."""

    seed_test_capability_catalog()

    agent_token = register_agent_and_get_token(
        client,
        "capability-report@example.com",
    )

    response = client.post(
        "/api/v1/agents/capabilities",
        headers={"Authorization": f"Bearer {agent_token}"},
        json={
            "capabilities": [
                {"capability_key": "process_monitoring", "version": "1.0.0"},
                {"capability_key": "system_metrics", "version": "1.2.0"},
            ],
        },
    )

    assert response.status_code == 200

    data = response.json()
    assert data["message"] == "Agent capabilities reported successfully"
    assert len(data["capabilities"]) == 2
    assert all(item["is_enabled"] for item in data["capabilities"])


def test_agent_capability_report_updates_existing_assignment(client):
    """Ensure repeated reports update rather than duplicate assignments."""

    seed_test_capability_catalog()

    agent_token = register_agent_and_get_token(
        client,
        "capability-update@example.com",
    )
    headers = {"Authorization": f"Bearer {agent_token}"}

    first_response = client.post(
        "/api/v1/agents/capabilities",
        headers=headers,
        json={
            "capabilities": [
                {"capability_key": "process_monitoring", "version": "1.0.0"},
            ],
        },
    )

    second_response = client.post(
        "/api/v1/agents/capabilities",
        headers=headers,
        json={
            "capabilities": [
                {"capability_key": "process_monitoring", "version": "2.0.0"},
            ],
        },
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    assert second_response.json()["capabilities"][0]["version"] == "2.0.0"

    db_generator = app.dependency_overrides[get_db]()
    db = next(db_generator)

    try:
        assignments = db.query(AgentCapabilityAssignment).all()
        assert len(assignments) == 1
        assert assignments[0].version == "2.0.0"
    finally:
        db_generator.close()


def test_agent_cannot_report_unknown_capability(client):
    """Reject unknown capabilities without saving partial assignments."""

    seed_test_capability_catalog()

    agent_token = register_agent_and_get_token(
        client,
        "unknown-capability@example.com",
    )

    response = client.post(
        "/api/v1/agents/capabilities",
        headers={"Authorization": f"Bearer {agent_token}"},
        json={
            "capabilities": [
                {"capability_key": "process_monitoring", "version": "1.0.0"},
                {"capability_key": "unknown_capability", "version": "1.0.0"},
            ],
        },
    )

    assert response.status_code == 422
    assert "Unknown or inactive capability" in response.json()["detail"]

    db_generator = app.dependency_overrides[get_db]()
    db = next(db_generator)

    try:
        assert db.query(AgentCapabilityAssignment).count() == 0
    finally:
        db_generator.close()


def test_agent_capability_reporting_requires_authentication(client):
    """Reject capability reports without agent authentication."""

    response = client.post(
        "/api/v1/agents/capabilities",
        json={
            "capabilities": [
                {"capability_key": "process_monitoring", "version": "1.0.0"},
            ],
        },
    )

    assert response.status_code == 401
