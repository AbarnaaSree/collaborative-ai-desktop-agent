
from contextlib import ExitStack
from unittest.mock import Mock, patch

import httpx
import pytest

from local_agent.app.api_client import AgentAPIClient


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
        with pytest.raises(
            ValueError,
            match="Agent authentication token",
        ):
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


def test_context_manager_closes_client(api_client):
    client, mock_http, _ = api_client

    with client as active_client:
        assert active_client is client

    mock_http.close.assert_called_once()


def test_empty_process_snapshot_rejected(api_client):
    client, mock_http, _ = api_client

    with pytest.raises(
        ValueError,
        match="Process snapshot must contain at least one process",
    ):
        client.submit_process_snapshot([])

    mock_http.post.assert_not_called()
