import json

import pytest

from cli.api import APIError, BackendClient
from cli import config
from cli.url_security import validate_base_url


@pytest.mark.parametrize("url", [
    "http://localhost:8000",
    "http://127.0.0.1:8000",
    "http://[::1]:8000",
    "https://api.example.com",
])
def test_secure_and_loopback_urls_are_allowed(url):
    assert validate_base_url(url) == url


@pytest.mark.parametrize("url", [
    "http://api.example.com",
    "http://192.168.1.20:8000",
    "http://example-localhost.com",
])
def test_remote_http_is_rejected(url):
    with pytest.raises(ValueError, match="HTTPS is required"):
        validate_base_url(url)


@pytest.mark.parametrize("url", [
    "ftp://localhost/file",
    "https:///missing-host",
    "http://user:password@localhost:8000",
    "http://localhost:99999",
])
def test_unsupported_or_malformed_urls_are_rejected(url):
    with pytest.raises(ValueError, match="valid HTTP or HTTPS"):
        validate_base_url(url)


def test_cli_client_rejects_remote_http_before_sending_token(monkeypatch):
    import cli.api as api
    monkeypatch.setattr(api.httpx, "request", lambda *a, **kw: pytest.fail("request must not be sent"))
    with pytest.raises(APIError, match="HTTPS is required"):
        BackendClient("http://192.168.1.20:8000", token="do-not-expose")


def test_environment_url_is_validated(monkeypatch):
    monkeypatch.setattr(config, "load_config", lambda: {})
    monkeypatch.setenv("COLLAB_AGENT_URL", "http://api.example.com")
    with pytest.raises(ValueError, match="HTTPS is required"):
        config.backend_url()


def test_persisted_url_is_validated(monkeypatch, tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"backend_url": "http://192.168.1.20:8000"}))
    monkeypatch.setattr(config, "config_path", lambda: path)
    monkeypatch.delenv("COLLAB_AGENT_URL", raising=False)
    with pytest.raises(ValueError, match="HTTPS is required"):
        config.backend_url()
