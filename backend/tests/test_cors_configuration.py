import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware

from app.core.config import Settings
from app.core.cors import configure_cors


def make_settings(**overrides):
    values = {"_env_file": None, "JWT_SECRET_KEY": "test-secret"}
    values.update(overrides)
    return Settings(**values)


@pytest.mark.parametrize(
    "origin",
    [
        "https://frontend.example.com/path",
        "ftp://frontend.example.com",
        "*",
        "https://user:pass@example.com",
        "https://frontend.example.com?mode=1",
        "https://frontend.example.com#section",
        "https://frontend.example.com?",
        "https://frontend.example.com#",
    ],
)
def test_invalid_frontend_origins_are_rejected(origin):
    with pytest.raises(ValidationError):
        make_settings(FRONTEND_ORIGIN=origin)


def test_missing_frontend_origin_is_allowed_in_development():
    settings = make_settings(APP_ENV="development")
    assert settings.FRONTEND_ORIGIN is None
    assert settings.cors_allowed_origins == []


def test_missing_frontend_origin_is_rejected_in_production():
    with pytest.raises(ValidationError, match="FRONTEND_ORIGIN is required"):
        make_settings(APP_ENV="production")


@pytest.mark.parametrize(
    ("configured", "expected"),
    [
        ("https://FRONTEND.example.com", "https://frontend.example.com"),
        ("https://frontend.example.com:443", "https://frontend.example.com"),
        ("http://FRONTEND.example.com:80", "http://frontend.example.com"),
        ("https://frontend.example.com:8443", "https://frontend.example.com:8443"),
        ("http://frontend.example.com:8080", "http://frontend.example.com:8080"),
        ("https://[2001:0DB8:0:0:0:0:0:1]:443", "https://[2001:db8::1]"),
    ],
)
def test_frontend_origin_is_canonicalized(configured, expected):
    assert make_settings(FRONTEND_ORIGIN=configured).FRONTEND_ORIGIN == expected


def test_http_frontend_origin_is_allowed_only_in_development():
    assert (
        make_settings(APP_ENV="development", FRONTEND_ORIGIN="http://localhost:5173")
        .FRONTEND_ORIGIN
        == "http://localhost:5173"
    )
    with pytest.raises(ValidationError, match="must use HTTPS in production"):
        make_settings(APP_ENV="production", FRONTEND_ORIGIN="http://frontend.example.com")


def test_cors_allows_only_the_configured_frontend_origin():
    settings = make_settings(FRONTEND_ORIGIN="https://frontend.example.com/")
    app = FastAPI()
    configure_cors(app, settings.cors_allowed_origins)

    @app.get("/resource")
    def resource():
        return {"ok": True}

    with TestClient(app) as client:
        allowed = client.get(
            "/resource", headers={"Origin": "https://frontend.example.com"}
        )
        rejected = client.get(
            "/resource", headers={"Origin": "https://attacker.example.com"}
        )

    assert allowed.headers["access-control-allow-origin"] == "https://frontend.example.com"
    assert "access-control-allow-origin" not in rejected.headers


def test_cors_preflight_allows_bearer_authorization_header():
    app = FastAPI()
    configure_cors(app, ["https://frontend.example.com"])

    with TestClient(app) as client:
        response = client.options(
            "/resource",
            headers={
                "Origin": "https://frontend.example.com",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization",
            },
        )

    assert response.status_code == 200
    assert "authorization" in response.headers["access-control-allow-headers"].lower()


@pytest.mark.parametrize(
    ("method", "requested_headers"),
    [("PUT", "authorization"), ("GET", "x-unapproved-header")],
)
def test_cors_preflight_rejects_disallowed_method_or_header(method, requested_headers):
    app = FastAPI()
    configure_cors(app, ["https://frontend.example.com"])

    with TestClient(app) as client:
        response = client.options(
            "/resource",
            headers={
                "Origin": "https://frontend.example.com",
                "Access-Control-Request-Method": method,
                "Access-Control-Request-Headers": requested_headers,
            },
        )

    assert response.status_code == 400


def test_actual_app_cors_middleware_without_running_lifespan(monkeypatch):
    pytest.importorskip(
        "jwt", reason="application import requires the existing PyJWT dependency"
    )
    from app.main import app

    cors_middleware = next(
        middleware for middleware in app.user_middleware if middleware.cls is CORSMiddleware
    )
    old_origins = cors_middleware.kwargs["allow_origins"]
    old_stack = app.middleware_stack
    monkeypatch.setitem(
        cors_middleware.kwargs, "allow_origins", ["https://frontend.example.com"]
    )
    app.middleware_stack = None

    try:
        # Not using TestClient as a context manager avoids running app lifespan tasks.
        response = TestClient(app).get(
            "/health/live", headers={"Origin": "https://frontend.example.com"}
        )
        assert response.status_code == 200
        assert (
            response.headers["access-control-allow-origin"]
            == "https://frontend.example.com"
        )
    finally:
        cors_middleware.kwargs["allow_origins"] = old_origins
        app.middleware_stack = old_stack
