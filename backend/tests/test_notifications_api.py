
import pytest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.core.database import Base, get_db
from app.models.notification import Notification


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

    monkeypatch.setattr(
        "app.main.get_running_monitor_sessions",
        lambda: [],
    )

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
    engine.dispose()


def register_and_login(client, email):
    """Register a user and return their access token and ID."""

    registration = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "full_name": "Notification Test User",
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


def create_test_notification(user_id, message="Agent went offline"):
    """Insert a notification into the isolated test database."""

    db_generator = app.dependency_overrides[get_db]()
    db = next(db_generator)

    try:
        notification = Notification(
            user_id=user_id,
            event_type="agent_connection_lost",
            title="Agent Offline",
            message=message,
        )

        db.add(notification)
        db.commit()
        db.refresh(notification)

        return notification.id

    finally:
        db_generator.close()


def test_notifications_require_authentication(client):
    response = client.get("/api/v1/notifications")

    assert response.status_code == 401


def test_user_can_list_notifications(client):
    token, user_id = register_and_login(
        client,
        "notifications1@example.com",
    )

    create_test_notification(user_id)

    response = client.get(
        "/api/v1/notifications",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["title"] == "Agent Offline"
    assert response.json()[0]["is_read"] is False


def test_unread_notification_count(client):
    token, user_id = register_and_login(
        client,
        "notifications2@example.com",
    )

    create_test_notification(user_id, "Agent offline")
    create_test_notification(user_id, "CPU usage is high")

    response = client.get(
        "/api/v1/notifications/unread-count",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json()["unread_count"] == 2


def test_user_can_mark_notification_as_read(client):
    token, user_id = register_and_login(
        client,
        "notifications3@example.com",
    )

    notification_id = create_test_notification(user_id)

    response = client.patch(
        f"/api/v1/notifications/{notification_id}/read",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json()["is_read"] is True
    assert response.json()["read_at"] is not None


def test_user_can_mark_all_notifications_as_read(client):
    token, user_id = register_and_login(
        client,
        "notifications4@example.com",
    )

    create_test_notification(user_id)
    create_test_notification(user_id)

    response = client.patch(
        "/api/v1/notifications/read-all",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json()["updated_count"] == 2

    count_response = client.get(
        "/api/v1/notifications/unread-count",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert count_response.json()["unread_count"] == 0


def test_user_cannot_access_another_users_notification(client):
    owner_token, owner_id = register_and_login(
        client,
        "notification-owner@example.com",
    )

    other_token, _ = register_and_login(
        client,
        "notification-other@example.com",
    )

    notification_id = create_test_notification(owner_id)

    response = client.patch(
        f"/api/v1/notifications/{notification_id}/read",
        headers={"Authorization": f"Bearer {other_token}"},
    )

    assert response.status_code == 404

    owner_response = client.get(
        "/api/v1/notifications",
        headers={"Authorization": f"Bearer {owner_token}"},
    )

    assert owner_response.json()[0]["is_read"] is False


def test_unread_only_filter(client):
    token, user_id = register_and_login(
        client,
        "notifications5@example.com",
    )

    notification_id = create_test_notification(user_id)
    create_test_notification(user_id, "Second notification")

    client.patch(
        f"/api/v1/notifications/{notification_id}/read",
        headers={"Authorization": f"Bearer {token}"},
    )

    response = client.get(
        "/api/v1/notifications?unread_only=true",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["is_read"] is False
