from unittest.mock import patch

import pytest

from local_agent.app import runner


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
    mock_client.send_heartbeat.side_effect = Exception("Backend unavailable")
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
    mock_client.get_pending_commands.assert_called_once()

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
    mock_client.report_command_result.side_effect = Exception(
        "Backend unavailable"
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
