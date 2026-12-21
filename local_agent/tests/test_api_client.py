
from contextlib import ExitStack
from unittest.mock import Mock, patch

import httpx
import pytest

from local_agent.app.api_client import AgentAPIClient
from local_agent.app.constants import MAX_PROCESSES_PER_SNAPSHOT
from local_agent.app.errors import AgentAuthenticationError


@pytest.fixture
def api_client():
    with ExitStack() as stack:
        mock_settings = stack.enter_context(
            patch("local_agent.app.api_client.settings")
        )
        mock_http_client_class = stack.enter_context(
            patch("local_agent.app.api_client.httpx.Client")
        )

        mock_settings.AGENT_SERVER_URL = "http://localhost:8000"
        mock_settings.AGENT_REQUEST_TIMEOUT_SECONDS = 15
        mock_settings.AGENT_TOKEN.get_secret_value.return_value = (
            "test-agent-token"
        )

        mock_http_client = mock_http_client_class.return_value

        client = AgentAPIClient()

        yield client, mock_http_client, mock_http_client_class


def expected_headers():
    return {
        "Authorization": "Bearer test-agent-token",
        "Content-Type": "application/json",
    }


def test_submit_metrics_success(api_client):
    client, mock_http, _ = api_client

    mock_response = Mock()
    mock_response.json.return_value = {"id": 1}
    mock_response.raise_for_status.return_value = None
    mock_http.post.return_value = mock_response

    result = client.submit_metrics({"cpu_usage": 25.0})

    assert result == {"id": 1}

    mock_http.post.assert_called_once_with(
        "http://localhost:8000/api/v1/agents/metrics",
        headers=expected_headers(),
        json={"cpu_usage": 25.0},
    )


def test_send_heartbeat_success(api_client):
    client, mock_http, _ = api_client

    mock_response = Mock()
    mock_response.json.return_value = {"status": "online"}
    mock_response.raise_for_status.return_value = None
    mock_http.post.return_value = mock_response

    result = client.send_heartbeat()

    assert result == {"status": "online"}

    mock_http.post.assert_called_once_with(
        "http://localhost:8000/api/v1/agents/heartbeat",
        headers=expected_headers(),
    )


def test_missing_agent_token_rejected(api_client):
    client, _, _ = api_client

    with patch(
        "local_agent.app.api_client.settings.AGENT_TOKEN.get_secret_value",
        return_value="",
    ):
        with pytest.raises(AgentAuthenticationError, match="AGENT_TOKEN"):
            client.submit_metrics({"cpu_usage": 25.0})


def test_api_client_handles_http_errors(api_client):
    client, mock_http, _ = api_client

    mock_response = Mock()
    mock_response.raise_for_status.side_effect = httpx.HTTPStatusError(
        "Unauthorized",
        request=Mock(),
        response=Mock(),
    )
    mock_http.post.return_value = mock_response

    with pytest.raises(httpx.HTTPStatusError):
        client.send_heartbeat()


@pytest.mark.parametrize("status_code", [401, 403])
def test_authentication_http_errors_are_safe_and_permanent(api_client, status_code):
    client, mock_http, _ = api_client
    request = httpx.Request("POST", "https://backend.example.com/heartbeat")
    response = httpx.Response(status_code, request=request)
    mock_response = Mock()
    mock_response.raise_for_status.side_effect = httpx.HTTPStatusError(
        f"HTTP {status_code}", request=request, response=response
    )
    mock_http.post.return_value = mock_response

    with pytest.raises(AgentAuthenticationError) as error:
        client.send_heartbeat()

    assert str(status_code) in str(error.value)
    assert "test-agent-token" not in str(error.value)
    assert "Bearer" not in str(error.value)
    mock_http.post.assert_called_once()


def test_corrected_credentials_are_used_by_explicitly_restarted_client(monkeypatch):
    mock_settings = Mock()
    mock_settings.AGENT_SERVER_URL = "https://backend.example.com"
    mock_settings.AGENT_REQUEST_TIMEOUT_SECONDS = 15
    token = Mock()
    token.get_secret_value.return_value = "corrected-token"
    mock_settings.AGENT_TOKEN = token
    monkeypatch.setattr("local_agent.app.api_client.settings", mock_settings)
    http_client = Mock()
    http_client.post.return_value = Mock(json=lambda: {"status": "online"})
    monkeypatch.setattr("local_agent.app.api_client.httpx.Client", Mock(return_value=http_client))

    restarted_client = AgentAPIClient()
    restarted_client.send_heartbeat()

    assert http_client.post.call_args.kwargs["headers"]["Authorization"] == "Bearer corrected-token"


def test_get_pending_commands_success(api_client):
    client, mock_http, _ = api_client

    mock_response = Mock()
    mock_response.json.return_value = [
        {
            "command_uid": "command-123",
            "command_type": "stop_process",
            "target_pid": 4321,
            "status": "claimed",
        }
    ]
    mock_response.raise_for_status.return_value = None
    mock_http.get.return_value = mock_response

    result = client.get_pending_commands()

    assert result[0]["command_uid"] == "command-123"
    assert result[0]["status"] == "claimed"

    mock_http.get.assert_called_once_with(
        "http://localhost:8000/api/v1/agents/commands/pending",
        headers=expected_headers(),
    )


def test_report_command_result_success(api_client):
    client, mock_http, _ = api_client

    mock_response = Mock()
    mock_response.json.return_value = {
        "command_uid": "command-123",
        "status": "succeeded",
        "result_message": "Process stopped successfully.",
    }
    mock_response.raise_for_status.return_value = None
    mock_http.post.return_value = mock_response

    result = client.report_command_result(
        "command-123",
        "succeeded",
        "Process stopped successfully.",
    )

    assert result["status"] == "succeeded"

    mock_http.post.assert_called_once_with(
        "http://localhost:8000/api/v1/agents/commands/command-123/result",
        headers=expected_headers(),
        json={
            "status": "succeeded",
            "result_message": "Process stopped successfully.",
        },
    )


def test_report_capabilities_success(api_client):
    client, mock_http, _ = api_client

    capabilities = [
        {"capability_key": "process_monitoring", "version": "1.0.0"},
        {"capability_key": "system_metrics", "version": "1.0.0"},
    ]

    mock_response = Mock()
    mock_response.json.return_value = {
        "message": "Agent capabilities reported successfully",
        "capabilities": [
            {"capability_id": 1, "version": "1.0.0", "is_enabled": True},
            {"capability_id": 2, "version": "1.0.0", "is_enabled": True},
        ],
    }
    mock_response.raise_for_status.return_value = None
    mock_http.post.return_value = mock_response

    result = client.report_capabilities(capabilities)

    assert result["message"] == "Agent capabilities reported successfully"
    assert len(result["capabilities"]) == 2

    mock_http.post.assert_called_once_with(
        "http://localhost:8000/api/v1/agents/capabilities",
        headers=expected_headers(),
        json={"capabilities": capabilities},
    )


def test_http_client_is_created_only_once(api_client):
    client, _, mock_http_class = api_client

    client.send_heartbeat()
    client.send_heartbeat()
    client.get_pending_commands()

    mock_http_class.assert_called_once_with(timeout=15)


def test_close_releases_http_client(api_client):
    client, mock_http, _ = api_client

    client.close()

    mock_http.close.assert_called_once()


def test_close_is_idempotent(api_client):
    client, mock_http, _ = api_client

    client.close()
    client.close()

    mock_http.close.assert_called_once()


def test_closed_client_rejects_requests(api_client):
    client, mock_http, _ = api_client

    client.close()

    with pytest.raises(RuntimeError, match="client is closed"):
        client.send_heartbeat()

    mock_http.post.assert_not_called()


def test_remote_http_url_rejected_before_client_creation(monkeypatch):
    mock_settings = Mock()
    mock_settings.AGENT_SERVER_URL = "http://192.168.1.20:8000"
    mock_settings.AGENT_REQUEST_TIMEOUT_SECONDS = 15
    monkeypatch.setattr("local_agent.app.api_client.settings", mock_settings)
    client_factory = Mock()
    monkeypatch.setattr("local_agent.app.api_client.httpx.Client", client_factory)

    with pytest.raises(ValueError, match="HTTPS is required"):
        AgentAPIClient()

    client_factory.assert_not_called()


def test_environment_agent_url_rejected_before_client_creation(monkeypatch):
    from local_agent.app.config import AgentSettings

    monkeypatch.setenv("AGENT_SERVER_URL", "http://api.example.com")
    configured = AgentSettings(_env_file=None)
    monkeypatch.setattr("local_agent.app.api_client.settings", configured)
    client_factory = Mock()
    monkeypatch.setattr("local_agent.app.api_client.httpx.Client", client_factory)

    with pytest.raises(ValueError, match="HTTPS is required"):
        AgentAPIClient()

    client_factory.assert_not_called()


@pytest.mark.parametrize("url", ["http://localhost:8000", "http://127.0.0.1:8000", "http://[::1]:8000", "https://api.example.com"])
def test_agent_accepts_https_or_loopback_urls(monkeypatch, url):
    mock_settings = Mock()
    mock_settings.AGENT_SERVER_URL = url
    mock_settings.AGENT_REQUEST_TIMEOUT_SECONDS = 15
    monkeypatch.setattr("local_agent.app.api_client.settings", mock_settings)
    monkeypatch.setattr("local_agent.app.api_client.httpx.Client", Mock())

    assert AgentAPIClient().base_url == url


def test_context_manager_closes_client(api_client):
    client, mock_http, _ = api_client

    with client as active_client:
        assert active_client is client

    mock_http.close.assert_called_once()


def test_process_snapshot_payload_includes_collection_completeness(api_client):
    client, mock_http, _ = api_client
    processes = [{"pid": 1}, {"pid": 2}]

    client.submit_process_snapshot(processes, is_complete=False)

    mock_http.post.assert_called_once_with(
        "http://localhost:8000/api/v1/agents/processes",
        headers=expected_headers(),
        json={"processes": processes, "is_complete": False},
    )


def test_empty_process_snapshot_can_be_reported(api_client):
    client, mock_http, _ = api_client

    client.submit_process_snapshot([], is_complete=False)

    assert mock_http.post.call_args.kwargs["json"] == {
        "processes": [],
        "is_complete": False,
    }


def test_api_payload_accepts_exact_backend_process_limit(api_client):
    client, mock_http, _ = api_client
    processes = [{"pid": index + 1} for index in range(MAX_PROCESSES_PER_SNAPSHOT)]

    client.submit_process_snapshot(processes)

    assert len(mock_http.post.call_args.kwargs["json"]["processes"]) == 2000


def test_api_client_never_sends_oversized_process_payload(api_client):
    client, mock_http, _ = api_client
    processes = [
        {"pid": index + 1}
        for index in range(MAX_PROCESSES_PER_SNAPSHOT + 1)
    ]

    with pytest.raises(ValueError, match="backend limit of 2000"):
        client.submit_process_snapshot(processes)

    mock_http.post.assert_not_called()
