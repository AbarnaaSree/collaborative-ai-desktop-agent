
import pytest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.core.database import Base, get_db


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


def register_user(client, email):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "full_name": "Team Test User",
            "password": "TestPassword123!",
        },
    )
    assert response.status_code == 201

    login = client.post(
        "/api/v1/auth/login",
        json={
            "email": email,
            "password": "TestPassword123!",
        },
    )
    assert login.status_code == 200

    return login.json()["access_token"], response.json()["id"]


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def create_team(client, owner_token):
    response = client.post(
        "/api/v1/teams",
        headers=auth(owner_token),
        json={
            "name": "Permission Test Team",
            "description": "Testing team authorization",
        },
    )
    assert response.status_code == 201
    return response.json()["id"]


def add_member(client, token, team_id, user_id, role):
    return client.post(
        f"/api/v1/teams/{team_id}/members",
        headers=auth(token),
        json={"user_id": user_id, "role": role},
    )


def test_owner_can_add_team_members(client):
    owner_token, owner_id = register_user(
        client, "team-owner@test.com"
    )
    viewer_token, viewer_id = register_user(
        client, "team-viewer@test.com"
    )

    team_id = create_team(client, owner_token)

    response = add_member(
        client, owner_token, team_id, viewer_id, "viewer"
    )

    assert response.status_code == 201
    assert response.json()["role"] == "viewer"


def test_admin_cannot_add_another_admin(client):
    owner_token, _ = register_user(
        client, "admin-owner@test.com"
    )
    admin_token, admin_id = register_user(
        client, "admin-user@test.com"
    )
    another_admin_token, another_admin_id = register_user(
        client, "another-admin@test.com"
    )

    team_id = create_team(client, owner_token)

    assert add_member(
        client, owner_token, team_id, admin_id, "admin"
    ).status_code == 201

    response = add_member(
        client, admin_token, team_id, another_admin_id, "admin"
    )

    assert response.status_code == 403


def test_only_owner_can_change_member_roles(client):
    owner_token, _ = register_user(
        client, "role-owner@test.com"
    )
    admin_token, admin_id = register_user(
        client, "role-admin@test.com"
    )
    viewer_token, viewer_id = register_user(
        client, "role-viewer@test.com"
    )

    team_id = create_team(client, owner_token)

    assert add_member(
        client, owner_token, team_id, admin_id, "admin"
    ).status_code == 201

    assert add_member(
        client, owner_token, team_id, viewer_id, "viewer"
    ).status_code == 201

    response = client.patch(
        f"/api/v1/teams/{team_id}/members/{viewer_id}",
        headers=auth(admin_token),
        json={"role": "controller"},
    )

    assert response.status_code == 403

    owner_response = client.patch(
        f"/api/v1/teams/{team_id}/members/{viewer_id}",
        headers=auth(owner_token),
        json={"role": "controller"},
    )

    assert owner_response.status_code == 200
    assert owner_response.json()["role"] == "controller"


def test_non_member_cannot_access_team_members(client):
    owner_token, _ = register_user(
        client, "access-owner@test.com"
    )
    outsider_token, _ = register_user(
        client, "access-outsider@test.com"
    )

    team_id = create_team(client, owner_token)

    response = client.get(
        f"/api/v1/teams/{team_id}/members",
        headers=auth(outsider_token),
    )

    assert response.status_code == 403


def test_admin_cannot_remove_another_admin(client):
    owner_token, _ = register_user(
        client, "remove-owner@test.com"
    )
    admin_token, admin_id = register_user(
        client, "remove-admin@test.com"
    )
    another_admin_token, another_admin_id = register_user(
        client, "remove-another-admin@test.com"
    )

    team_id = create_team(client, owner_token)

    assert add_member(
        client, owner_token, team_id, admin_id, "admin"
    ).status_code == 201

    assert add_member(
        client, owner_token, team_id, another_admin_id, "admin"
    ).status_code == 201

    response = client.delete(
        f"/api/v1/teams/{team_id}/members/{another_admin_id}",
        headers=auth(admin_token),
    )

    assert response.status_code == 403
