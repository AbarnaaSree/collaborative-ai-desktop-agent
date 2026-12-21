
import pytest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.core.database import Base, get_db
from app.models import AgentShare, AgentCommand


@pytest.fixture
def client(monkeypatch):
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

    monkeypatch.setattr(
        "app.main.get_running_monitor_sessions",
        lambda: [],
    )

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
    engine.dispose()


def register_and_login(client, email):
    registration = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "full_name": "Approval API User",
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


def register_agent(client, owner_token):
    response = client.post(
        "/api/v1/agents/register",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={
            "name": "Approval API Agent",
            "hostname": "APPROVAL-API-PC",
            "operating_system": "Windows 11",
            "agent_version": "1.0.0",
        },
    )

    assert response.status_code == 201

    return response.json()


def create_agent_share(agent_id, owner_id, viewer_id):
    db_generator = app.dependency_overrides[get_db]()
    db = next(db_generator)

    try:
        share = AgentShare(
            agent_id=agent_id,
            shared_with_user_id=viewer_id,
            granted_by_user_id=owner_id,
            permission="view",
        )

        db.add(share)
        db.commit()
    finally:
        db_generator.close()


def authorization(token):
    return {"Authorization": f"Bearer {token}"}


def approval_payload():
    return {
        "pid": 4321,
        "create_time": 123456.0,
        "process_name": "test-process.exe",
        "reason": "Process is not responding",
    }


def test_viewer_requests_approval_and_owner_approves(client):
    owner_token, owner_id = register_and_login(
        client, "approval-api-owner@example.com"
    )
    viewer_token, viewer_id = register_and_login(
        client, "approval-api-viewer@example.com"
    )

    agent = register_agent(client, owner_token)
    agent_id = agent["id"]
    agent_token = agent["agent_token"]

    create_agent_share(agent_id, owner_id, viewer_id)

    # Viewer cannot directly queue a command.
    direct_response = client.post(
        f"/api/v1/agents/{agent_id}/commands/stop-process",
        headers=authorization(viewer_token),
        json=approval_payload(),
    )

    assert direct_response.status_code == 404

    # Viewer can submit an approval request.
    request_response = client.post(
        f"/api/v1/approvals/agents/{agent_id}/stop-process",
        headers=authorization(viewer_token),
        json=approval_payload(),
    )

    assert request_response.status_code == 202

    approval = request_response.json()

    assert approval["status"] == "pending"
    assert approval["requested_by_user_id"] == viewer_id
    assert approval["command_id"] is None

    # Requester can see their own request.
    mine_response = client.get(
        "/api/v1/approvals/mine",
        headers=authorization(viewer_token),
    )

    assert mine_response.status_code == 200
    assert len(mine_response.json()) == 1

    # Owner can see the request in the approval inbox.
    inbox_response = client.get(
        "/api/v1/approvals/inbox",
        headers=authorization(owner_token),
    )

    assert inbox_response.status_code == 200
    assert len(inbox_response.json()) == 1

    # Owner approves the request.
    approve_response = client.post(
        f"/api/v1/approvals/{approval['approval_uid']}/approve",
        headers=authorization(owner_token),
        json={"decision_reason": "Approved"},
    )

    assert approve_response.status_code == 200

    approved = approve_response.json()

    assert approved["status"] == "approved"
    assert approved["approver_user_id"] == owner_id
    assert approved["command_id"] is not None

    # The desktop agent can now claim the command.
    pending_response = client.get(
        "/api/v1/agents/commands/pending",
        headers=authorization(agent_token),
    )

    assert pending_response.status_code == 200
    assert len(pending_response.json()) == 1

    command = pending_response.json()[0]

    assert command["command_type"] == "stop_process"
    assert command["target_pid"] == 4321
    assert command["status"] == "claimed"


def test_rejected_approval_does_not_queue_command(client):
    owner_token, owner_id = register_and_login(
        client, "approval-reject-owner@example.com"
    )
    viewer_token, viewer_id = register_and_login(
        client, "approval-reject-viewer@example.com"
    )

    agent = register_agent(client, owner_token)

    create_agent_share(
        agent["id"],
        owner_id,
        viewer_id,
    )

    request_response = client.post(
        f"/api/v1/approvals/agents/{agent['id']}/stop-process",
        headers=authorization(viewer_token),
        json=approval_payload(),
    )

    assert request_response.status_code == 202

    approval_uid = request_response.json()["approval_uid"]

    reject_response = client.post(
        f"/api/v1/approvals/{approval_uid}/reject",
        headers=authorization(owner_token),
        json={"decision_reason": "Not approved"},
    )

    assert reject_response.status_code == 200
    assert reject_response.json()["status"] == "rejected"
    assert reject_response.json()["command_id"] is None

    pending_response = client.get(
        "/api/v1/agents/commands/pending",
        headers=authorization(agent["agent_token"]),
    )

    assert pending_response.status_code == 200
    assert pending_response.json() == []


def test_unshared_user_cannot_request_approval(client):
    owner_token, owner_id = register_and_login(
        client, "approval-outsider-owner@example.com"
    )
    outsider_token, _ = register_and_login(
        client, "approval-outsider@example.com"
    )

    agent = register_agent(client, owner_token)

    response = client.post(
        f"/api/v1/approvals/agents/{agent['id']}/stop-process",
        headers=authorization(outsider_token),
        json=approval_payload(),
    )

    assert response.status_code == 403


def test_viewer_cannot_see_owner_approval_inbox(client):
    owner_token, owner_id = register_and_login(
        client, "approval-inbox-owner@example.com"
    )
    viewer_token, viewer_id = register_and_login(
        client, "approval-inbox-viewer@example.com"
    )

    agent = register_agent(client, owner_token)

    create_agent_share(
        agent["id"],
        owner_id,
        viewer_id,
    )

    request_response = client.post(
        f"/api/v1/approvals/agents/{agent['id']}/stop-process",
        headers=authorization(viewer_token),
        json=approval_payload(),
    )

    assert request_response.status_code == 202

    inbox_response = client.get(
        "/api/v1/approvals/inbox",
        headers=authorization(viewer_token),
    )

    assert inbox_response.status_code == 200
    assert inbox_response.json() == []
