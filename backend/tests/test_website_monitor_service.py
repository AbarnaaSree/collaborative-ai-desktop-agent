
import httpx
import pytest
import asyncio

from app.services import website_monitor_service
from app.services.website_monitor_service import (
    check_website,
    validate_website_url,
)


def test_validate_website_url():
    assert (
        validate_website_url(" https://example.com ")
        == "https://example.com"
    )


def test_validate_website_url_rejects_invalid_scheme():
    with pytest.raises(ValueError):
        validate_website_url("ftp://example.com")


def test_validate_website_url_rejects_missing_hostname():
    with pytest.raises(ValueError):
        validate_website_url("https://")


def test_validate_website_url_rejects_localhost():
    with pytest.raises(ValueError):
        validate_website_url("http://localhost")


def test_validate_website_url_rejects_private_ip():
    with pytest.raises(ValueError):
        validate_website_url("http://192.168.1.10")


def test_validate_website_url_rejects_credentials():
    with pytest.raises(ValueError):
        validate_website_url("https://user:pass@example.com")


@pytest.mark.asyncio
async def test_check_website_success(monkeypatch):
    async def fake_public_host(hostname, port):
        assert hostname == "example.com"
        assert port == 443
        return ["93.184.216.34"]

    captured = {}

    monkeypatch.setattr(
        website_monitor_service,
        "_ensure_public_host",
        fake_public_host,
    )

    class MockResponse:
        status_code = 200

    class MockClient:
        def __init__(self, **kwargs):
            captured["client_kwargs"] = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, **kwargs):
            captured["url"] = url
            captured["request_kwargs"] = kwargs
            return MockResponse()

    monkeypatch.setattr(httpx, "AsyncClient", MockClient)

    result = await check_website("https://example.com")

    assert result["is_available"] is True
    assert result["status_code"] == 200
    assert result["response_time_ms"] >= 0
    assert result["error_message"] is None

    # Verify connection URL uses the validated IP.
    assert captured["url"].host == "93.184.216.34"

    # Verify the original hostname is retained in the Host header.
    assert captured["request_kwargs"]["headers"]["Host"] == "example.com"

    # Verify HTTPS uses the original hostname for TLS SNI.
    assert captured["request_kwargs"]["extensions"]["sni_hostname"] == "example.com"

    # Verify redirects and environment proxies are disabled.
    assert captured["client_kwargs"]["follow_redirects"] is False
    assert captured["client_kwargs"]["trust_env"] is False


@pytest.mark.asyncio
async def test_check_website_http_error(monkeypatch):
    async def fake_public_host(hostname, port):
        return ["93.184.216.34"]

    monkeypatch.setattr(
        website_monitor_service,
        "_ensure_public_host",
        fake_public_host,
    )

    class MockResponse:
        status_code = 503

    class MockClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, **kwargs):
            return MockResponse()

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        MockClient,
    )

    result = await check_website("https://example.com")

    assert result["is_available"] is False
    assert result["status_code"] == 503

@pytest.mark.asyncio
async def test_check_website_handles_temporary_dns_failure(monkeypatch):
    async def fake_public_host(hostname, port):
        raise httpx.ConnectError(
            "Website hostname could not be resolved"
        )

    monkeypatch.setattr(
        website_monitor_service,
        "_ensure_public_host",
        fake_public_host,
    )

    result = await check_website("https://example.com")

    assert result["is_available"] is False
    assert result["status_code"] is None
    assert result["error_message"] == (
        "Website hostname could not be resolved"
    )
    assert result["checked_at"] is not None

@pytest.mark.asyncio
async def test_check_website_recovers_after_dns_failure(monkeypatch):
    attempts = {"count": 0}

    async def fake_public_host(hostname, port):
        attempts["count"] += 1

        if attempts["count"] == 1:
            raise httpx.ConnectError("Temporary DNS failure")

        return ["93.184.216.34"]

    class MockResponse:
        status_code = 200

    class MockClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, **kwargs):
            return MockResponse()

    monkeypatch.setattr(
        website_monitor_service,
        "_ensure_public_host",
        fake_public_host,
    )
    monkeypatch.setattr(httpx, "AsyncClient", MockClient)

    first_result = await check_website("https://example.com")
    second_result = await check_website("https://example.com")

    assert first_result["is_available"] is False
    assert second_result["is_available"] is True
    assert second_result["status_code"] == 200
    assert attempts["count"] == 2

@pytest.mark.asyncio
async def test_check_website_handles_timeout(monkeypatch):
    async def fake_public_host(hostname, port):
        return ["93.184.216.34"]

    class MockClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, **kwargs):
            raise httpx.ReadTimeout("Request timed out")

    monkeypatch.setattr(
        website_monitor_service,
        "_ensure_public_host",
        fake_public_host,
    )
    monkeypatch.setattr(httpx, "AsyncClient", MockClient)

    result = await check_website("https://example.com")

    assert result["is_available"] is False
    assert result["status_code"] is None
    assert result["error_message"] == "Website request timed out"
    assert result["checked_at"] is not None

@pytest.mark.asyncio
async def test_check_website_handles_ssl_error(monkeypatch):
    async def fake_public_host(hostname, port):
        return ["93.184.216.34"]

    class MockClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, **kwargs):
            raise httpx.ConnectError("SSL certificate verification failed")

    monkeypatch.setattr(
        website_monitor_service,
        "_ensure_public_host",
        fake_public_host,
    )
    monkeypatch.setattr(httpx, "AsyncClient", MockClient)

    result = await check_website("https://example.com")

    assert result["is_available"] is False
    assert result["status_code"] is None
    assert result["error_message"] == (
        "SSL certificate verification failed"
    )
    assert result["checked_at"] is not None

@pytest.mark.asyncio
async def test_check_website_handles_connection_failure(monkeypatch):
    async def fake_public_host(hostname, port):
        return ["93.184.216.34"]

    class MockClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, **kwargs):
            raise httpx.ConnectError("Connection refused")

    monkeypatch.setattr(
        website_monitor_service,
        "_ensure_public_host",
        fake_public_host,
    )
    monkeypatch.setattr(httpx, "AsyncClient", MockClient)

    result = await check_website("https://example.com")

    assert result["is_available"] is False
    assert result["status_code"] is None
    assert result["error_message"] == "Connection refused"
    assert result["checked_at"] is not None

@pytest.mark.asyncio
async def test_ensure_public_host_rejects_private_ip(monkeypatch):
    class FakeLoop:
        async def getaddrinfo(self, *args, **kwargs):
            return [
                (
                    2,
                    1,
                    6,
                    "",
                    ("192.168.1.10", 443),
                )
            ]

    monkeypatch.setattr(
        website_monitor_service.asyncio,
        "get_running_loop",
        lambda: FakeLoop(),
    )

    with pytest.raises(
        ValueError,
        match="private or non-public IP",
    ):
        await website_monitor_service._ensure_public_host(
            "example.com",
            443,
        )

@pytest.mark.asyncio
async def test_check_website_handles_http_404(monkeypatch):
    async def fake_public_host(hostname, port):
        return ["93.184.216.34"]

    class MockResponse:
        status_code = 404

    class MockClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, **kwargs):
            return MockResponse()

    monkeypatch.setattr(
        website_monitor_service,
        "_ensure_public_host",
        fake_public_host,
    )
    monkeypatch.setattr(httpx, "AsyncClient", MockClient)

    result = await check_website("https://example.com")

    assert result["is_available"] is False
    assert result["status_code"] == 404
    assert result["error_message"] is None

@pytest.mark.asyncio
async def test_ensure_public_host_rejects_mixed_public_private_ips(monkeypatch):
    class FakeLoop:
        async def getaddrinfo(self, *args, **kwargs):
            return [
                (
                    2,
                    1,
                    6,
                    "",
                    ("93.184.216.34", 443),
                ),
                (
                    2,
                    1,
                    6,
                    "",
                    ("192.168.1.10", 443),
                ),
            ]

    monkeypatch.setattr(
        website_monitor_service.asyncio,
        "get_running_loop",
        lambda: FakeLoop(),
    )

    with pytest.raises(
        ValueError,
        match="private or non-public IP",
    ):
        await website_monitor_service._ensure_public_host(
            "example.com",
            443,
        )
@pytest.mark.asyncio
async def test_check_website_preserves_custom_port_and_path(monkeypatch):
    async def fake_public_host(hostname, port):
        assert hostname == "example.com"
        assert port == 8443
        return ["93.184.216.34"]

    captured = {}

    class MockResponse:
        status_code = 200

    class MockClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, **kwargs):
            captured["url"] = url
            captured["kwargs"] = kwargs
            return MockResponse()

    monkeypatch.setattr(
        website_monitor_service,
        "_ensure_public_host",
        fake_public_host,
    )
    monkeypatch.setattr(httpx, "AsyncClient", MockClient)

    result = await check_website(
        "https://example.com:8443/health?check=1"
    )

    assert result["is_available"] is True
    assert captured["url"].host == "93.184.216.34"
    assert captured["url"].port == 8443
    assert captured["url"].path == "/health"
    assert captured["url"].query == b"check=1"
    assert captured["kwargs"]["headers"]["Host"] == "example.com:8443"
    assert captured["kwargs"]["extensions"]["sni_hostname"] == "example.com"

@pytest.mark.asyncio
async def test_check_website_supports_ipv6_dns_result(monkeypatch):
    async def fake_public_host(hostname, port):
        return ["2606:4700:4700::1111"]

    captured = {}

    class MockResponse:
        status_code = 200

    class MockClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, **kwargs):
            captured["url"] = url
            captured["kwargs"] = kwargs
            return MockResponse()

    monkeypatch.setattr(
        website_monitor_service,
        "_ensure_public_host",
        fake_public_host,
    )
    monkeypatch.setattr(httpx, "AsyncClient", MockClient)

    result = await check_website("https://example.com")

    assert result["is_available"] is True
    assert captured["url"].host == "2606:4700:4700::1111"
    assert captured["kwargs"]["headers"]["Host"] == "example.com"
    assert captured["kwargs"]["extensions"]["sni_hostname"] == "example.com"

@pytest.mark.asyncio
async def test_check_website_supports_ipv6_literal_url(monkeypatch):
    ipv6_address = "2606:4700:4700::1111"

    async def fake_public_host(hostname, port):
        assert hostname == ipv6_address
        assert port == 443
        return [ipv6_address]

    captured = {}

    class MockResponse:
        status_code = 200

    class MockClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, **kwargs):
            captured["url"] = url
            captured["kwargs"] = kwargs
            return MockResponse()

    monkeypatch.setattr(
        website_monitor_service,
        "_ensure_public_host",
        fake_public_host,
    )
    monkeypatch.setattr(httpx, "AsyncClient", MockClient)

    result = await check_website(
        f"https://[{ipv6_address}]/health"
    )

    assert result["is_available"] is True
    assert captured["url"].host == ipv6_address
    assert captured["kwargs"]["headers"]["Host"] == f"[{ipv6_address}]"
    assert "sni_hostname" not in captured["kwargs"]["extensions"]

@pytest.mark.asyncio
async def test_check_website_falls_back_to_next_validated_ip(monkeypatch):
    attempted_ips = []

    async def fake_public_host(hostname, port):
        return ["93.184.216.34", "1.1.1.1"]

    class MockResponse:
        status_code = 200

    class MockClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, **kwargs):
            attempted_ips.append(url.host)

            if url.host == "93.184.216.34":
                raise httpx.ConnectError("First IP unavailable")

            return MockResponse()

    monkeypatch.setattr(
        website_monitor_service,
        "_ensure_public_host",
        fake_public_host,
    )
    monkeypatch.setattr(httpx, "AsyncClient", MockClient)

    result = await check_website("https://example.com")

    assert result["is_available"] is True
    assert result["status_code"] == 200
    assert attempted_ips == ["93.184.216.34", "1.1.1.1"]

@pytest.mark.asyncio
async def test_check_website_returns_unavailable_when_all_ips_fail(monkeypatch):
    attempted_ips = []

    async def fake_public_host(hostname, port):
        return ["93.184.216.34", "1.1.1.1"]

    class MockClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, **kwargs):
            attempted_ips.append(url.host)
            raise httpx.ConnectError("Connection failed")

    monkeypatch.setattr(
        website_monitor_service,
        "_ensure_public_host",
        fake_public_host,
    )
    monkeypatch.setattr(httpx, "AsyncClient", MockClient)

    result = await check_website("https://example.com")

    assert result["is_available"] is False
    assert result["status_code"] is None
    assert attempted_ips == ["93.184.216.34", "1.1.1.1"]
    assert result["error_message"] is not None

@pytest.mark.asyncio
async def test_check_website_does_not_retry_http_error(monkeypatch):
    attempted_ips = []

    async def fake_public_host(hostname, port):
        return ["93.184.216.34", "1.1.1.1"]

    class MockResponse:
        status_code = 503

    class MockClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, **kwargs):
            attempted_ips.append(url.host)
            return MockResponse()

    monkeypatch.setattr(
        website_monitor_service,
        "_ensure_public_host",
        fake_public_host,
    )
    monkeypatch.setattr(httpx, "AsyncClient", MockClient)

    result = await check_website("https://example.com")

    assert result["is_available"] is False
    assert result["status_code"] == 503
    assert attempted_ips == ["93.184.216.34"]

@pytest.mark.asyncio
async def test_check_website_falls_back_after_timeout(monkeypatch):
    attempted_ips = []

    async def fake_public_host(hostname, port):
        return ["93.184.216.34", "1.1.1.1"]

    class MockResponse:
        status_code = 200

    class MockClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, **kwargs):
            attempted_ips.append(url.host)

            if url.host == "93.184.216.34":
                raise httpx.ConnectTimeout("First IP timed out")

            return MockResponse()

    monkeypatch.setattr(
        website_monitor_service,
        "_ensure_public_host",
        fake_public_host,
    )
    monkeypatch.setattr(httpx, "AsyncClient", MockClient)

    result = await check_website("https://example.com")

    assert result["is_available"] is True
    assert result["status_code"] == 200
    assert attempted_ips == ["93.184.216.34", "1.1.1.1"]

@pytest.mark.asyncio
async def test_check_website_enforces_total_request_deadline(monkeypatch):
    attempted_ips = []

    async def fake_public_host(hostname, port):
        return ["93.184.216.34", "1.1.1.1"]

    class MockClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, **kwargs):
            attempted_ips.append(url.host)
            await asyncio.sleep(0.1)

    monkeypatch.setattr(
        website_monitor_service,
        "_ensure_public_host",
        fake_public_host,
    )
    monkeypatch.setattr(httpx, "AsyncClient", MockClient)

    result = await check_website(
        "https://example.com",
        timeout_seconds=0.02,
    )

    assert result["is_available"] is False
    assert result["status_code"] is None
    assert result["error_message"] == "Website request timed out"
    assert attempted_ips == ["93.184.216.34"]