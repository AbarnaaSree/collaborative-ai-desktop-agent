from unittest.mock import patch

import pytest
import httpx

from local_agent.app import runner
from local_agent.app.command_result_store import CommandResultStore
from local_agent.app.errors import (
    AgentAuthenticationError,
    AUTHENTICATION_FAILURE_EXIT_CODE,
)
from local_agent.monitoring.process_monitor import ProcessSnapshot

@pytest.fixture(autouse=True)
def isolated_command_store(tmp_path, monkeypatch):
    database = tmp_path / "test_commands.sqlite3"

    monkeypatch.setattr(
        runner,
        "CommandResultStore",
        lambda: CommandResultStore(database),
    )

class StopRunnerLoop(Exception):
    """Stop the runner after its first iteration during tests."""


def run_one_iteration(mock_client, command):
    mock_client.get_pending_commands.return_value = [command]

    with (
        patch.object(runner, "collect_system_metrics", return_value={}),
        patch.object(runner, "collect_process_snapshot", return_value=[]),
        patch.object(runner.settings, "AGENT_HEARTBEAT_INTERVAL_SECONDS", 10000),
        patch.object(runner.settings, "AGENT_METRIC_INTERVAL_SECONDS", 10000),
        patch.object(runner.settings, "AGENT_PROCESS_INTERVAL_SECONDS", 10000),
        patch.object(runner.settings, "AGENT_COMMAND_POLL_INTERVAL_SECONDS", 1),
        patch.object(runner.time, "monotonic", return_value=1000.0),
        patch.object(runner.time, "sleep", side_effect=StopRunnerLoop),
    ):
        with pytest.raises(StopRunnerLoop):
            runner.run_agent()


@patch("local_agent.app.runner.stop_process")
@patch("local_agent.app.runner.AgentAPIClient")
def test_runner_executes_stop_process_command(mock_client_class, mock_stop_process):
    mock_client = mock_client_class.return_value
    mock_stop_process.return_value = (True, "Process stopped successfully.")

    command = {
        "command_uid": "command-123",
        "command_type": "stop_process",
        "target_pid": 1234,
        "target_process_name": "test.exe",
        "target_create_time": 1000.0,
    }

    run_one_iteration(mock_client, command)

    mock_stop_process.assert_called_once_with(command)
    mock_client.report_command_result.assert_called_once_with(
        "command-123",
        "succeeded",
        "Process stopped successfully.",
    )


@patch("local_agent.app.runner.stop_process")
@patch("local_agent.app.runner.AgentAPIClient")
def test_runner_reports_unsupported_command(mock_client_class, mock_stop_process):
    mock_client = mock_client_class.return_value

    command = {
        "command_uid": "command-456",
        "command_type": "unsupported_command",
    }

    run_one_iteration(mock_client, command)

    mock_stop_process.assert_not_called()
    mock_client.report_command_result.assert_called_once_with(
        "command-456",
        "failed",
        "Unsupported command type: unsupported_command",
    )

@patch("local_agent.app.runner.AgentAPIClient")
def test_runner_continues_when_heartbeat_fails(mock_client_class):
    mock_client = mock_client_class.return_value
    mock_client.send_heartbeat.side_effect = httpx.ConnectError(
        "Backend unavailable",
        request=httpx.Request(
            "POST",
            "https://backend.example.com/heartbeat",
        ),
    )
    mock_client.get_pending_commands.return_value = []

    with (
        patch.object(runner, "collect_system_metrics", return_value={}),
        patch.object(runner, "collect_process_snapshot", return_value=[]),
        patch.object(runner.settings, "AGENT_HEARTBEAT_INTERVAL_SECONDS", 1),
        patch.object(runner.settings, "AGENT_METRIC_INTERVAL_SECONDS", 10000),
        patch.object(runner.settings, "AGENT_PROCESS_INTERVAL_SECONDS", 10000),
        patch.object(runner.settings, "AGENT_COMMAND_POLL_INTERVAL_SECONDS", 1),
        patch.object(runner.time, "monotonic", return_value=1000.0),
        patch.object(runner.time, "sleep", side_effect=StopRunnerLoop),
    ):
        with pytest.raises(StopRunnerLoop):
            runner.run_agent()

    mock_client.send_heartbeat.assert_called_once()
    mock_client.get_pending_commands.assert_not_called()
    mock_client.close.assert_called_once()

@patch("local_agent.app.runner.stop_process")
@patch("local_agent.app.runner.AgentAPIClient")
def test_runner_reports_command_execution_exception(
    mock_client_class,
    mock_stop_process,
):
    mock_client = mock_client_class.return_value
    mock_stop_process.side_effect = RuntimeError("Process execution failed")

    command = {
        "command_uid": "command-exception",
        "command_type": "stop_process",
    }

    run_one_iteration(mock_client, command)

    mock_client.report_command_result.assert_called_once_with(
        "command-exception",
        "failed",
        "Process execution failed",
    )

@patch("local_agent.app.runner.AgentAPIClient")
def test_runner_continues_when_command_result_reporting_fails(mock_client_class):
    mock_client = mock_client_class.return_value

    command = {
        "command_uid": "command-report-failure",
        "command_type": "unsupported_command",
    }

    mock_client.get_pending_commands.return_value = [command]
    mock_client.report_command_result.side_effect = httpx.ConnectError(
        "Backend unavailable",
        request=httpx.Request(
            "POST",
            "https://backend.example.com/commands/result",
        ),
    )

    with (
        patch.object(runner, "collect_system_metrics", return_value={}),
        patch.object(runner, "collect_process_snapshot", return_value=[]),
        patch.object(runner.settings, "AGENT_HEARTBEAT_INTERVAL_SECONDS", 10000),
        patch.object(runner.settings, "AGENT_METRIC_INTERVAL_SECONDS", 10000),
        patch.object(runner.settings, "AGENT_PROCESS_INTERVAL_SECONDS", 10000),
        patch.object(runner.settings, "AGENT_COMMAND_POLL_INTERVAL_SECONDS", 1),
        patch.object(runner.time, "monotonic", return_value=1000.0),
        patch.object(runner.time, "sleep", side_effect=StopRunnerLoop),
    ):
        with pytest.raises(StopRunnerLoop):
            runner.run_agent()

    mock_client.report_command_result.assert_called_once()
    mock_client.get_pending_commands.assert_called_once()


@patch("local_agent.app.runner.AgentAPIClient")
def test_runner_reports_capabilities_on_startup(mock_client_class):
    mock_client = mock_client_class.return_value
    mock_client.report_capabilities.return_value = {
        "capabilities": [
            {"capability_id": 1},
            {"capability_id": 2},
            {"capability_id": 3},
            {"capability_id": 4},
            {"capability_id": 5},
        ]
    }
    mock_client.get_pending_commands.return_value = []

    with (
        patch.object(runner, "collect_system_metrics", return_value={}),
        patch.object(runner, "collect_process_snapshot", return_value=[]),
        patch.object(runner.settings, "AGENT_HEARTBEAT_INTERVAL_SECONDS", 10000),
        patch.object(runner.settings, "AGENT_METRIC_INTERVAL_SECONDS", 10000),
        patch.object(runner.settings, "AGENT_PROCESS_INTERVAL_SECONDS", 10000),
        patch.object(runner.settings, "AGENT_COMMAND_POLL_INTERVAL_SECONDS", 10000),
        patch.object(runner.time, "monotonic", return_value=1000.0),
        patch.object(runner.time, "sleep", side_effect=StopRunnerLoop),
    ):
        with pytest.raises(StopRunnerLoop):
            runner.run_agent()

    reported_capabilities = mock_client.report_capabilities.call_args.args[0]

    assert len(reported_capabilities) == 5
    assert {
        item["capability_key"] for item in reported_capabilities
    } == {
        "process_monitoring",
        "system_metrics",
        "process_snapshot",
        "process_control",
        "agent_heartbeat",
    }


@patch("local_agent.app.runner.AgentAPIClient")
def test_runner_closes_client_when_loop_exits(mock_client_class):
    mock_client = mock_client_class.return_value

    with (
        patch.object(
            runner.time,
            "sleep",
            side_effect=RuntimeError("Simulated runner failure"),
        ),
        patch.object(
            runner,
            "collect_system_metrics",
            return_value={},
        ),
        patch.object(
            runner,
            "collect_process_snapshot",
            return_value=[],
        ),
    ):
        with pytest.raises(
            RuntimeError,
            match="Simulated runner failure",
        ):
            runner.run_agent()

    mock_client.close.assert_called_once()


@patch("local_agent.app.runner.stop_process")
@patch("local_agent.app.runner.AgentAPIClient")
def test_command_is_not_executed_again_after_reconnection(
    mock_client_class,
    mock_stop_process,
):
    mock_client = mock_client_class.return_value
    mock_stop_process.return_value = (
        True,
        "Process stopped successfully.",
    )

    command = {
        "command_uid": "command-reconnect-123",
        "command_type": "stop_process",
        "target_pid": 1234,
        "target_process_name": "test.exe",
        "target_create_time": 1000.0,
    }

    mock_client.get_pending_commands.side_effect = [
        [command],
        [],
    ]

    mock_client.report_capabilities.return_value = {
        "capabilities": []
    }

    mock_client.send_heartbeat.return_value = {
        "status": "online"
    }

    report_attempts = {"count": 0}

    def report_result(*args, **kwargs):
        report_attempts["count"] += 1

        if report_attempts["count"] == 1:
            raise httpx.ConnectError("Backend unavailable")

        return {"status": "succeeded"}

    mock_client.report_command_result.side_effect = report_result

    clock = {"now": 1000.0}

    def advance_time(_seconds):
        clock["now"] += 1.0

        if report_attempts["count"] >= 2:
            raise StopRunnerLoop()

    with (
        patch.object(
            runner,
            "collect_system_metrics",
            return_value={},
        ),
        patch.object(
            runner,
            "collect_process_snapshot",
            return_value=[],
        ),
        patch.object(
            runner.settings,
            "AGENT_HEARTBEAT_INTERVAL_SECONDS",
            10000,
        ),
        patch.object(
            runner.settings,
            "AGENT_METRIC_INTERVAL_SECONDS",
            10000,
        ),
        patch.object(
            runner.settings,
            "AGENT_PROCESS_INTERVAL_SECONDS",
            10000,
        ),
        patch.object(
            runner.settings,
            "AGENT_COMMAND_POLL_INTERVAL_SECONDS",
            1,
        ),
        patch.object(
            runner.time,
            "monotonic",
            side_effect=lambda: clock["now"],
        ),
        patch.object(
            runner.time,
            "sleep",
            side_effect=advance_time,
        ),
    ):
        with pytest.raises(StopRunnerLoop):
            runner.run_agent()

    mock_stop_process.assert_called_once_with(command)

    assert mock_client.report_command_result.call_count == 2
    assert mock_client.send_heartbeat.call_count == 1
    assert mock_client.report_capabilities.call_count == 2
    assert mock_client.get_pending_commands.call_count == 2

    mock_client.close.assert_called_once()


@patch("local_agent.app.runner.evaluate_process_health")
@patch("local_agent.app.runner.AgentAPIClient")
def test_latest_metrics_and_processes_are_submitted_after_reconnection(
    mock_client_class,
    mock_evaluate_health,
):
    mock_client = mock_client_class.return_value

    mock_client.report_capabilities.side_effect = [
        httpx.ConnectError("Backend unavailable"),
        {"capabilities": []},
    ]

    mock_client.send_heartbeat.return_value = {"status": "online"}
    mock_client.submit_metrics.return_value = {"id": 100}
    mock_client.submit_process_snapshot.return_value = {
        "process_count": 1,
        "snapshot_uid": "snapshot-100",
    }

    metrics_samples = [
        {"memory_total": 4096, "sample": 1},
        {"memory_total": 4096, "sample": 2},
        {"memory_total": 4096, "sample": 3},
        {"memory_total": 4096, "sample": 4},
    ]

    process_samples = [
        [{"pid": 101, "name": "process-1"}],
        [{"pid": 102, "name": "process-2"}],
        [{"pid": 103, "name": "process-3"}],
        [{"pid": 104, "name": "process-4"}],
    ]

    mock_evaluate_health.return_value = [
        {"health_status": "healthy", "reasons": []}
    ]

    clock = {"now": 1000.0}
    metrics_index = {"value": 0}
    process_index = {"value": 0}

    def collect_metrics():
        result = metrics_samples[metrics_index["value"]]
        metrics_index["value"] += 1
        return result

    def collect_processes():
        result = process_samples[process_index["value"]]
        process_index["value"] += 1
        return result

    def advance_time(_seconds):
        clock["now"] += 1.0

        if (
            mock_client.submit_metrics.called
            and mock_client.submit_process_snapshot.called
        ):
            raise StopRunnerLoop()

    with (
        patch.object(
            runner,
            "collect_system_metrics",
            side_effect=collect_metrics,
        ),
        patch.object(
            runner,
            "collect_process_snapshot",
            side_effect=collect_processes,
        ),
        patch.object(
            runner.settings,
            "AGENT_HEARTBEAT_INTERVAL_SECONDS",
            10000,
        ),
        patch.object(
            runner.settings,
            "AGENT_METRIC_INTERVAL_SECONDS",
            1,
        ),
        patch.object(
            runner.settings,
            "AGENT_PROCESS_INTERVAL_SECONDS",
            1,
        ),
        patch.object(
            runner.settings,
            "AGENT_COMMAND_POLL_INTERVAL_SECONDS",
            10000,
        ),
        patch.object(
            runner.time,
            "monotonic",
            side_effect=lambda: clock["now"],
        ),
        patch.object(
            runner.time,
            "sleep",
            side_effect=advance_time,
        ),
    ):
        with pytest.raises(StopRunnerLoop):
            runner.run_agent()

    assert metrics_index["value"] == 4
    assert process_index["value"] == 4

    mock_client.send_heartbeat.assert_called_once()
    assert mock_client.report_capabilities.call_count == 2

    mock_client.submit_metrics.assert_called_once_with(
        metrics_samples[-1]
    )

    submitted_processes = (
        mock_client.submit_process_snapshot.call_args.args[0]
    )

    assert submitted_processes[0]["pid"] == 104
    assert submitted_processes[0]["health_status"] == "healthy"

    mock_client.close.assert_called_once()


@patch("local_agent.app.runner.evaluate_process_health")
@patch("local_agent.app.runner.AgentAPIClient")
def test_runner_submits_incomplete_snapshot_and_continues(
    mock_client_class, mock_evaluate_health, caplog
):
    mock_client = mock_client_class.return_value
    mock_client.report_capabilities.return_value = {"capabilities": []}
    mock_client.send_heartbeat.return_value = {"status": "online"}
    mock_client.get_pending_commands.return_value = []
    mock_evaluate_health.return_value = [
        {"health_status": "healthy", "reasons": []}
    ]
    partial_snapshot = ProcessSnapshot(
        [{
            "pid": 123,
            "name": "busy-process",
            "status": "running",
            "cpu_percent": 95.0,
            "memory_rss": 1024,
            "create_time": 1234.0,
        }],
        observed_process_count=2005,
        skipped_process_count=2,
    )

    with (
        patch.object(runner, "collect_system_metrics", return_value={"memory_total": 1024}),
        patch.object(runner, "collect_process_snapshot", return_value=partial_snapshot),
        patch.object(runner.time, "monotonic", return_value=1000.0),
        patch.object(runner.time, "sleep", side_effect=StopRunnerLoop),
    ):
        with pytest.raises(StopRunnerLoop):
            runner.run_agent()

    mock_client.submit_process_snapshot.assert_called_once()
    submitted_processes = mock_client.submit_process_snapshot.call_args.args[0]
    assert [process["pid"] for process in submitted_processes] == [123]
    assert mock_client.submit_process_snapshot.call_args.kwargs["is_complete"] is False
    assert "Partial process snapshot collected" in caplog.text
    mock_client.close.assert_called_once()


@patch("local_agent.app.runner.evaluate_process_health")
@patch("local_agent.app.runner.AgentAPIClient")
def test_process_snapshot_validation_error_is_dropped_without_stopping_agent(
    mock_client_class, mock_evaluate_health, caplog
):
    mock_client = mock_client_class.return_value
    mock_client.report_capabilities.return_value = {"capabilities": []}
    mock_client.send_heartbeat.return_value = {"status": "online"}
    mock_client.get_pending_commands.return_value = []
    mock_evaluate_health.return_value = [
        {"health_status": "healthy", "reasons": []}
    ]
    request = httpx.Request("POST", "https://backend.example.com/processes")
    response = httpx.Response(422, request=request)
    mock_client.submit_process_snapshot.side_effect = httpx.HTTPStatusError(
        "Unprocessable process snapshot", request=request, response=response
    )
    process = {
        "pid": 123,
        "name": "example",
        "status": "running",
        "cpu_percent": 1.0,
        "memory_rss": 1024,
        "create_time": 1234.0,
    }

    with (
        patch.object(runner, "collect_system_metrics", return_value={"memory_total": 1024}),
        patch.object(runner, "collect_process_snapshot", return_value=[process]),
        patch.object(runner.time, "monotonic", return_value=1000.0),
        patch.object(runner.time, "sleep", side_effect=StopRunnerLoop),
    ):
        with pytest.raises(StopRunnerLoop):
            runner.run_agent()

    mock_client.submit_process_snapshot.assert_called_once()
    assert "HTTP 422" in caplog.text
    mock_client.close.assert_called_once()


@patch("local_agent.app.runner.AgentAPIClient")
def test_process_collection_exception_does_not_stop_agent(
    mock_client_class, caplog
):
    mock_client = mock_client_class.return_value
    mock_client.report_capabilities.return_value = {"capabilities": []}
    mock_client.send_heartbeat.return_value = {"status": "online"}
    mock_client.get_pending_commands.return_value = []

    with (
        patch.object(runner, "collect_system_metrics", return_value={}),
        patch.object(
            runner,
            "collect_process_snapshot",
            side_effect=RuntimeError("process enumeration failed"),
        ),
        patch.object(runner.time, "monotonic", return_value=1000.0),
        patch.object(runner.time, "sleep", side_effect=StopRunnerLoop),
    ):
        with pytest.raises(StopRunnerLoop):
            runner.run_agent()

    mock_client.submit_process_snapshot.assert_not_called()
    mock_client.close.assert_called_once()
    assert "Local process collection failed" in caplog.text


@patch("local_agent.app.runner.AgentAPIClient")
def test_runner_reports_an_empty_complete_snapshot(mock_client_class):
    mock_client = mock_client_class.return_value
    mock_client.report_capabilities.return_value = {"capabilities": []}
    mock_client.send_heartbeat.return_value = {"status": "online"}
    mock_client.get_pending_commands.return_value = []
    empty_snapshot = ProcessSnapshot(
        [],
        observed_process_count=0,
        skipped_process_count=0,
    )

    with (
        patch.object(runner, "collect_system_metrics", return_value={}),
        patch.object(runner, "collect_process_snapshot", return_value=empty_snapshot),
        patch.object(runner.time, "monotonic", return_value=1000.0),
        patch.object(runner.time, "sleep", side_effect=StopRunnerLoop),
    ):
        with pytest.raises(StopRunnerLoop):
            runner.run_agent()

    mock_client.submit_process_snapshot.assert_called_once_with(
        [], is_complete=True
    )

@patch("local_agent.app.runner.AgentAPIClient")
def test_runner_stops_on_non_retryable_backend_error(
    mock_client_class,
):
    mock_client = mock_client_class.return_value

    request = httpx.Request(
        "POST",
        "https://backend.example.com/agents/capabilities",
    )
    response = httpx.Response(401, request=request)

    mock_client.report_capabilities.side_effect = (
        httpx.HTTPStatusError(
            "401 Unauthorized",
            request=request,
            response=response,
        )
    )

    with pytest.raises(AgentAuthenticationError, match="HTTP 401"):
        runner.run_agent()

    mock_client.report_capabilities.assert_called_once()
    mock_client.close.assert_called_once()
    mock_client.send_heartbeat.assert_not_called()


@pytest.mark.parametrize("status_code", [401, 403])
@patch("local_agent.app.runner.AgentAPIClient")
def test_authentication_failure_stops_runner_and_closes_client(
    mock_client_class, status_code
):
    mock_client = mock_client_class.return_value
    request = httpx.Request("POST", "https://backend.example.com/capabilities")
    response = httpx.Response(status_code, request=request)
    mock_client.report_capabilities.side_effect = httpx.HTTPStatusError(
        f"HTTP {status_code}; Bearer do-not-log", request=request, response=response
    )

    with pytest.raises(AgentAuthenticationError) as error:
        runner.run_agent()

    assert str(status_code) in str(error.value)
    assert "do-not-log" not in str(error.value)
    mock_client.report_capabilities.assert_called_once()
    mock_client.send_heartbeat.assert_not_called()
    mock_client.close.assert_called_once()


def test_authentication_failure_has_distinct_supervisor_exit_and_safe_log(monkeypatch, caplog):
    secret = "super-secret-agent-token"
    monkeypatch.setattr(
        runner,
        "run_agent",
        lambda: (_ for _ in ()).throw(
            AgentAuthenticationError("Backend rejected agent authentication (HTTP 401). Check AGENT_TOKEN.")
        ),
    )

    with pytest.raises(SystemExit) as exit_info:
        runner.main()

    assert exit_info.value.code == AUTHENTICATION_FAILURE_EXIT_CODE
    assert "authentication" in caplog.text.lower()
    assert secret not in caplog.text


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ReadTimeout("request timed out"),
        httpx.HTTPStatusError(
            "server error",
            request=httpx.Request("POST", "https://backend.example.com/heartbeat"),
            response=httpx.Response(
                503,
                request=httpx.Request("POST", "https://backend.example.com/heartbeat"),
            ),
        ),
    ],
)
@patch("local_agent.app.runner.AgentAPIClient")
def test_timeout_and_server_errors_keep_reconnect_behavior(
    mock_client_class, failure
):
    mock_client = mock_client_class.return_value
    mock_client.send_heartbeat.side_effect = failure

    with (
        patch.object(runner, "collect_system_metrics", return_value={}),
        patch.object(runner, "collect_process_snapshot", return_value=[]),
        patch.object(runner.settings, "AGENT_HEARTBEAT_INTERVAL_SECONDS", 1),
        patch.object(runner.settings, "AGENT_METRIC_INTERVAL_SECONDS", 10000),
        patch.object(runner.settings, "AGENT_PROCESS_INTERVAL_SECONDS", 10000),
        patch.object(runner.settings, "AGENT_COMMAND_POLL_INTERVAL_SECONDS", 1),
        patch.object(runner.time, "monotonic", return_value=1000.0),
        patch.object(runner.time, "sleep", side_effect=StopRunnerLoop),
    ):
        with pytest.raises(StopRunnerLoop):
            runner.run_agent()

    mock_client.send_heartbeat.assert_called_once()
    mock_client.get_pending_commands.assert_not_called()
    mock_client.close.assert_called_once()
