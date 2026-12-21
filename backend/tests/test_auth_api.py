import pytest
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.core.database import Base, get_db
from app.models import AuthRateLimitEvent, User
from app.core.security import decode_access_token
from app.core.security import create_access_token
from app.core.config import settings
from app.services.auth_rate_limit_service import begin_login_attempt

@pytest.fixture
def client(monkeypatch):
    # Use one shared in-memory SQLite database
    monkeypatch.setattr(
        "app.main.get_running_monitor_sessions",
        lambda: [],
    )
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

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
    engine.dispose()


def test_user_registration_api(client):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "apiuser@example.com",
            "full_name": "API Test User",
            "password": "TestPassword123!",
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data == {
        "message": (
            "If an account was created, sign in with the submitted password. "
            "If an account already existed, use its existing password."
        )
    }
    login = client.post(
        "/api/v1/auth/login",
        json={
            "email": "apiuser@example.com",
            "password": "TestPassword123!",
        },
    )
    assert login.status_code == 200


def test_duplicate_email_api(client):
    user_data = {
        "email": "duplicate@example.com",
        "full_name": "Test User",
        "password": "TestPassword123!",
    }

    first_response = client.post(
        "/api/v1/auth/register",
        json=user_data,
    )

    assert first_response.status_code == 200

    second_response = client.post(
        "/api/v1/auth/register",
        json={
            **user_data,
            "full_name": "Different Name",
            "password": "DifferentPassword123!",
        },
    )

    assert second_response.status_code == 200
    assert second_response.json() == first_response.json()
    assert "duplicate@example.com" not in second_response.text
    assert client.post(
        "/api/v1/auth/login",
        json={
            "email": "duplicate@example.com",
            "password": user_data["password"],
        },
    ).status_code == 200
    assert client.post(
        "/api/v1/auth/login",
        json={
            "email": "duplicate@example.com",
            "password": "DifferentPassword123!",
        },
    ).status_code == 401


def test_invalid_email_api(client):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "invalid-email",
            "full_name": "Invalid User",
            "password": "TestPassword123!",
        },
    )

    assert response.status_code == 422


def test_malformed_login_and_registration_do_not_consume_limits(client):
    malformed_registration = client.post(
        "/api/v1/auth/register",
        json={
            "email": "not-an-email",
            "full_name": "Malformed",
            "password": "TestPassword123!",
        },
    )
    malformed_login = client.post(
        "/api/v1/auth/login",
        json={"email": "not-an-email", "password": "bad"},
    )
    assert malformed_registration.status_code == 422
    assert malformed_login.status_code == 422

    db_generator = app.dependency_overrides[get_db]()
    db = next(db_generator)
    try:
        assert db.query(AuthRateLimitEvent).count() == 0
    finally:
        db_generator.close()


def test_user_login_api(client):
    # Register a user first
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "loginapi@example.com",
            "full_name": "Login API User",
            "password": "TestPassword123!",
        },
    )

    # Login using the registered credentials
    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "loginapi@example.com",
            "password": "TestPassword123!",
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["token_type"] == "bearer"
    assert data["access_token"]

    # Verify that the returned JWT is valid
    subject = decode_access_token(data["access_token"])

    assert subject is not None


def test_login_with_wrong_password_api(client):
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "wrongpassapi@example.com",
            "full_name": "Test User",
            "password": "TestPassword123!",
        },
    )

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "wrongpassapi@example.com",
            "password": "WrongPassword123!",
        },
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"


def test_login_with_unregistered_email_api(client):
    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "unknownapi@example.com",
            "password": "TestPassword123!",
        },
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"


def test_login_with_inactive_user_api(client):
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "inactiveapi@example.com",
            "full_name": "Inactive User",
            "password": "TestPassword123!",
        },
    )

    # Access the test database and deactivate the user
    db_generator = app.dependency_overrides[get_db]()
    db = next(db_generator)

    try:
        user = db.query(User).filter_by(
            email="inactiveapi@example.com"
        ).first()

        user.is_active = False
        db.commit()

    finally:
        db_generator.close()

    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "inactiveapi@example.com",
            "password": "TestPassword123!",
        },
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"


def _set_login_limits(monkeypatch, *, account=10, ip=30, pair=5):
    monkeypatch.setattr(settings, "AUTH_LOGIN_ACCOUNT_MAX_FAILED_ATTEMPTS", account)
    monkeypatch.setattr(settings, "AUTH_LOGIN_IP_MAX_FAILED_ATTEMPTS", ip)
    monkeypatch.setattr(settings, "AUTH_LOGIN_IP_ACCOUNT_MAX_FAILED_ATTEMPTS", pair)
    monkeypatch.setattr(settings, "AUTH_LOGIN_WINDOW_SECONDS", 900)


def test_repeated_failed_logins_are_rate_limited_with_retry_after(
    client,
    monkeypatch,
):
    _set_login_limits(monkeypatch, account=2, ip=20, pair=20)
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "limited@example.com",
            "full_name": "Limited User",
            "password": "TestPassword123!",
        },
    )
    payload = {"email": "limited@example.com", "password": "wrong-password"}

    first = client.post("/api/v1/auth/login", json=payload)
    second = client.post("/api/v1/auth/login", json=payload)
    blocked = client.post("/api/v1/auth/login", json=payload)

    assert first.status_code == 401
    assert second.status_code == 401
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0
    assert "limited@example.com" not in blocked.text
    assert "wrong-password" not in blocked.text


def test_login_account_identifier_is_case_normalized(client, monkeypatch):
    _set_login_limits(monkeypatch, account=2, ip=20, pair=20)
    attempts = [
        client.post(
            "/api/v1/auth/login",
            json={"email": "CaseUser@example.com", "password": "wrong"},
        ),
        client.post(
            "/api/v1/auth/login",
            json={"email": "caseuser@EXAMPLE.COM", "password": "wrong"},
        ),
    ]

    assert [response.status_code for response in attempts] == [401, 401]
    blocked = client.post(
        "/api/v1/auth/login",
        json={"email": "CASEUSER@example.com", "password": "wrong"},
    )
    assert blocked.status_code == 429


def test_login_rate_limits_are_scoped_by_account_and_peer_ip(
    client,
    monkeypatch,
):
    _set_login_limits(monkeypatch, account=1, ip=1, pair=20)

    # The same peer cannot evade its cap by changing account identifiers.
    first = client.post(
        "/api/v1/auth/login",
        json={"email": "first@example.com", "password": "wrong"},
    )
    same_ip_other_account = client.post(
        "/api/v1/auth/login",
        json={"email": "second@example.com", "password": "wrong"},
    )
    assert first.status_code == 401
    assert same_ip_other_account.status_code == 429

    # A different ASGI peer has a separate IP bucket. Forwarding headers are
    # deliberately irrelevant to the peer identity.
    from starlette.testclient import TestClient

    with TestClient(app, client=("192.0.2.25", 12345)) as other_ip_client:
        other_ip = other_ip_client.post(
            "/api/v1/auth/login",
            headers={"X-Forwarded-For": "198.51.100.99"},
            json={"email": "third@example.com", "password": "wrong"},
        )
    assert other_ip.status_code == 401


def test_successful_login_does_not_clear_failed_attempts(client, monkeypatch):
    _set_login_limits(monkeypatch, account=2, ip=20, pair=20)
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "preserve-failures@example.com",
            "full_name": "Preserve Failures",
            "password": "TestPassword123!",
        },
    )
    login_data = {"email": "preserve-failures@example.com"}
    assert client.post(
        "/api/v1/auth/login",
        json={**login_data, "password": "wrong"},
    ).status_code == 401
    assert client.post(
        "/api/v1/auth/login",
        json={**login_data, "password": "TestPassword123!"},
    ).status_code == 200
    assert client.post(
        "/api/v1/auth/login",
        json={**login_data, "password": "wrong"},
    ).status_code == 401
    assert client.post(
        "/api/v1/auth/login",
        json={**login_data, "password": "wrong"},
    ).status_code == 429


def test_login_succeeds_after_failed_attempt_window_expires(client, monkeypatch):
    _set_login_limits(monkeypatch, account=1, ip=1, pair=1)
    monkeypatch.setattr(settings, "AUTH_LOGIN_WINDOW_SECONDS", 60)
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "window-user@example.com",
            "full_name": "Window User",
            "password": "TestPassword123!",
        },
    )
    login_data = {"email": "window-user@example.com", "password": "wrong"}
    assert client.post("/api/v1/auth/login", json=login_data).status_code == 401
    assert client.post("/api/v1/auth/login", json=login_data).status_code == 429

    db_generator = app.dependency_overrides[get_db]()
    db = next(db_generator)
    try:
        db.query(AuthRateLimitEvent).update(
            {AuthRateLimitEvent.created_at: datetime.now(timezone.utc) - timedelta(minutes=2)}
        )
        db.commit()
    finally:
        db_generator.close()

    successful = client.post(
        "/api/v1/auth/login",
        json={"email": "window-user@example.com", "password": "TestPassword123!"},
    )
    assert successful.status_code == 200


def test_login_rate_limit_persists_in_database_across_fresh_session(
    client,
    monkeypatch,
):
    _set_login_limits(monkeypatch, account=1, ip=20, pair=20)
    client.post(
        "/api/v1/auth/login",
        json={"email": "persist@example.com", "password": "wrong"},
    )
    db_generator = app.dependency_overrides[get_db]()
    db = next(db_generator)
    try:
        reservation = begin_login_attempt(
            db,
            "PERSIST@EXAMPLE.COM",
            "testclient",
        )
    finally:
        db_generator.close()
    assert reservation.reservation_uid is None
    assert reservation.retry_after is not None and reservation.retry_after > 0


def test_login_rate_limit_survives_application_restart(monkeypatch):
    _set_login_limits(monkeypatch, account=1, ip=20, pair=20)
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    testing_session_local = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    def override_get_db():
        db = testing_session_local()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr("app.main.get_running_monitor_sessions", lambda: [])
    app.dependency_overrides[get_db] = override_get_db
    payload = {"email": "restart@example.com", "password": "wrong"}
    try:
        from fastapi.testclient import TestClient

        with TestClient(app) as first_process:
            first = first_process.post("/api/v1/auth/login", json=payload)
        with TestClient(app) as restarted_process:
            after_restart = restarted_process.post(
                "/api/v1/auth/login",
                json=payload,
            )
        assert first.status_code == 401
        assert after_restart.status_code == 429
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_registration_rate_limit_and_valid_registration(client, monkeypatch):
    monkeypatch.setattr(settings, "AUTH_REGISTRATION_IP_MAX_ATTEMPTS", 2)
    registrations = [
        client.post(
            "/api/v1/auth/register",
            json={
                "email": f"registration-{index}@example.com",
                "full_name": "Registration User",
                "password": "TestPassword123!",
            },
        )
        for index in range(2)
    ]
    blocked = client.post(
        "/api/v1/auth/register",
        json={
            "email": "registration-blocked@example.com",
            "full_name": "Registration User",
            "password": "TestPassword123!",
        },
    )

    assert [response.status_code for response in registrations] == [200, 200]
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0


def test_login_error_does_not_reveal_account_or_password(client):
    email = "private-login-identifier@example.com"
    password = "private-login-password"
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"
    assert email not in response.text
    assert password not in response.text


def test_get_current_user_api(client):
    # Register a user
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "currentuser@example.com",
            "full_name": "Current User",
            "password": "TestPassword123!",
        },
    )

    # Log in to obtain an access token
    login_response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "currentuser@example.com",
            "password": "TestPassword123!",
        },
    )

    token = login_response.json()["access_token"]

    # Access the protected endpoint
    response = client.get(
        "/api/v1/auth/me",
        headers={
            "Authorization": f"Bearer {token}"
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["email"] == "currentuser@example.com"
    assert data["full_name"] == "Current User"
    assert data["is_active"] is True
    assert "hashed_password" not in data


def test_get_current_user_without_token_api(client):
    response = client.get("/api/v1/auth/me")

    assert response.status_code == 401


def test_get_current_user_with_invalid_token_api(client):
    response = client.get(
        "/api/v1/auth/me",
        headers={
            "Authorization": "Bearer invalid-token"
        },
    )

    assert response.status_code == 401
