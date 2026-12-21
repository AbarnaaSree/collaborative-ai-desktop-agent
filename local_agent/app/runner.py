
import logging
import time

import httpx

from local_agent.app.api_client import AgentAPIClient
from local_agent.app.config import settings
from local_agent.app.reconnect import ReconnectController
from local_agent.app.system_monitor import collect_system_metrics
from local_agent.execution.process_executor import stop_process
from local_agent.monitoring.health_monitor import evaluate_process_health
from local_agent.monitoring.process_monitor import collect_process_snapshot
from local_agent.app.command_result_store import CommandResultStore
from local_agent.app.errors import (
    AgentAuthenticationError,
    AUTHENTICATION_FAILURE_EXIT_CODE,
    authentication_failure_message,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

logger = logging.getLogger(__name__)


def run_agent():
    """Run continuous desktop monitoring with backend reconnection."""

    client = AgentAPIClient()
    reconnect = ReconnectController()

    try:
        heartbeat_interval = settings.AGENT_HEARTBEAT_INTERVAL_SECONDS
        metrics_interval = settings.AGENT_METRIC_INTERVAL_SECONDS
        process_interval = settings.AGENT_PROCESS_INTERVAL_SECONDS
        command_poll_interval = settings.AGENT_COMMAND_POLL_INTERVAL_SECONDS
        capability_report_interval = heartbeat_interval

        capabilities = [
            {"capability_key": "process_monitoring", "version": "1.0.0"},
            {"capability_key": "system_metrics", "version": "1.0.0"},
            {"capability_key": "process_snapshot", "version": "1.0.0"},
            {"capability_key": "process_control", "version": "1.0.0"},
            {"capability_key": "agent_heartbeat", "version": "1.0.0"},
        ]

        connected = True

        last_heartbeat = 0.0
        last_metrics = 0.0
        last_process = 0.0
        last_command_poll = 0.0
        last_capability_report = -capability_report_interval

        latest_metrics = None
        latest_processes = None
        latest_processes_complete = True

        metrics_pending = False
        processes_pending = False

        command_store = CommandResultStore()

        # Recover commands that were executing when the previous agent process stopped.
        command_store.recover_interrupted_commands()

        logger.info("Starting desktop agent: %s", settings.AGENT_NAME)


        def handle_backend_failure(error, operation):
            """Enter recovery mode and schedule retry after backend failure."""

            nonlocal connected

            if isinstance(error, AgentAuthenticationError):
                raise error

            if isinstance(error, httpx.HTTPStatusError) and error.response.status_code in {401, 403}:
                raise AgentAuthenticationError(
                    authentication_failure_message(error.response.status_code)
                ) from None

            if not reconnect.is_retryable(error):
                logger.critical(
                    "%s failed with a non-retryable backend error. "
                    "Stopping agent: %s",
                    operation,
                    error,
                    exc_info=(type(error), error, error.__traceback__),
                )
                raise RuntimeError(
                    f"Agent stopped because {operation} encountered "
                    "a non-retryable backend error"
                ) from error

            was_connected = connected
            connected = False

            delay = reconnect.schedule_retry(time.monotonic())

            if was_connected:
                logger.warning(
                    "Backend connection lost | Operation: %s | "
                    "Next retry in %s seconds",
                    operation,
                    delay,
                )
            else:
                logger.warning(
                    "Reconnection attempt failed | Operation: %s | "
                    "Next retry in %s seconds",
                    operation,
                    delay,
                )

            return True


        def flush_command_results():
            """Report persisted results and remove them after acknowledgement."""

            nonlocal connected

            while connected:
                pending_results = command_store.get_pending_results()

                if not pending_results:
                    return

                result = pending_results[0]

                try:
                    client.report_command_result(
                        result["command_uid"],
                        result["status"],
                        result["result_message"],
                    )

                    command_store.acknowledge_result(
                        result["command_uid"]
                    )

                    logger.info(
                        "Command result reported and acknowledged | "
                        "ID: %s | Status: %s",
                        result["command_uid"],
                        result["status"],
                    )

                except Exception as exc:
                    handle_backend_failure(
                        exc,
                        "Command result reporting",
                    )
                    return

        while True:
            current_time = time.monotonic()

            # -------------------------------------------------
            # Local monitoring continues even when disconnected
            # -------------------------------------------------

            if current_time - last_metrics >= metrics_interval:
                try:
                    latest_metrics = collect_system_metrics()
                    metrics_pending = True

                    logger.info("Local system metrics collected")

                except Exception:
                    logger.exception("Local metrics collection failed")

                last_metrics = time.monotonic()

            if current_time - last_process >= process_interval:
                try:
                    processes = collect_process_snapshot()
                    latest_processes_complete = getattr(
                        processes, "is_complete", True
                    )
                    observed_count = getattr(
                        processes, "observed_process_count", len(processes)
                    )
                    skipped_count = getattr(
                        processes, "skipped_process_count", 0
                    )
                    truncated_count = getattr(
                        processes,
                        "truncated_process_count",
                        max(0, observed_count - len(processes)),
                    )

                    if not latest_processes_complete:
                        logger.warning(
                            "Partial process snapshot collected | Included: %s | "
                            "Accessible: %s | Truncated: %s | Skipped: %s",
                            len(processes),
                            observed_count,
                            truncated_count,
                            skipped_count,
                        )

                    if processes:
                        metrics = (
                            latest_metrics
                            if latest_metrics is not None
                            else collect_system_metrics()
                        )

                        health_results = evaluate_process_health(
                            processes,
                            total_memory_bytes=metrics["memory_total"],
                        )

                        processes = [
                            {
                                **process,
                                "health_status": health["health_status"],
                                "health_reasons": health["reasons"],
                            }
                            for process, health in zip(
                                processes,
                                health_results,
                            )
                        ]

                    latest_processes = processes
                    processes_pending = True

                    logger.info(
                        "Local process snapshot collected | Count: %s",
                        len(processes),
                    )

                except Exception:
                    latest_processes = None
                    processes_pending = False
                    logger.exception("Local process collection failed")

                last_process = time.monotonic()

            # -------------------------------------------------
            # Recovery mode: heartbeat is the connectivity probe
            # -------------------------------------------------

            if not connected:
                if reconnect.is_retry_due(time.monotonic()):
                    try:
                        response = client.send_heartbeat()

                        connected = True
                        reconnect.reset()

                        last_heartbeat = time.monotonic()
                        last_capability_report = (
                            -capability_report_interval
                        )

                        if latest_metrics is not None:
                            metrics_pending = True

                        if latest_processes is not None:
                            processes_pending = True

                        logger.info(
                            "Backend connection restored | Status: %s",
                            response["status"],
                        )

                    except Exception as exc:
                        if not handle_backend_failure(
                            exc,
                            "Reconnection heartbeat",
                        ):
                            raise RuntimeError(
                                "Backend reconnection failed due to "
                                "a non-retryable error"
                            ) from exc

                time.sleep(1)
                continue

            # -------------------------------------------------
            # Normal backend communication
            # -------------------------------------------------

            if current_time - last_capability_report >= (
                capability_report_interval
            ):
                try:
                    response = client.report_capabilities(capabilities)

                    logger.info(
                        "Capabilities reported successfully | Count: %s",
                        len(response["capabilities"]),
                    )

                except Exception as exc:
                    handle_backend_failure(
                        exc,
                        "Capability reporting",
                    )

                last_capability_report = time.monotonic()

                if not connected:
                    time.sleep(1)
                    continue

            if current_time - last_heartbeat >= heartbeat_interval:
                try:
                    response = client.send_heartbeat()

                    logger.info(
                        "Heartbeat successful | Status: %s",
                        response["status"],
                    )

                except Exception as exc:
                    handle_backend_failure(exc, "Heartbeat")

                last_heartbeat = time.monotonic()

                if not connected:
                    time.sleep(1)
                    continue

            # Report command results before sending new commands.

            flush_command_results()

            if not connected:
                time.sleep(1)
                continue

            # Submit the latest collected metrics.

            if metrics_pending and latest_metrics is not None:
                try:
                    response = client.submit_metrics(latest_metrics)

                    logger.info(
                        "Metrics submitted | Record ID: %s",
                        response["id"],
                    )

                    metrics_pending = False

                except Exception as exc:
                    handle_backend_failure(exc, "Metrics submission")

                if not connected:
                    time.sleep(1)
                    continue

            # Submit the latest collected process snapshot.

            if processes_pending and latest_processes is not None:
                try:
                    response = client.submit_process_snapshot(
                        latest_processes,
                        is_complete=latest_processes_complete,
                    )

                    logger.info(
                        "Process snapshot submitted | Count: %s | "
                        "Snapshot: %s",
                        response["process_count"],
                        response["snapshot_uid"],
                    )

                    processes_pending = False

                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code in {401, 403} or reconnect.is_retryable(exc):
                        handle_backend_failure(
                            exc,
                            "Process snapshot submission",
                        )
                    else:
                        processes_pending = False
                        logger.error(
                            "Process snapshot rejected by backend | HTTP %s. "
                            "This snapshot was discarded; collection will continue.",
                            exc.response.status_code,
                        )
                except Exception as exc:
                    handle_backend_failure(
                        exc,
                        "Process snapshot submission",
                    )

                if not connected:
                    time.sleep(1)
                    continue

            # -------------------------------------------------
            # Command polling and execution
            # -------------------------------------------------

            if (
                not command_store.get_pending_results()
                and current_time - last_command_poll
                >= command_poll_interval
            ):
                try:
                    commands = client.get_pending_commands()

                    for command in commands:
                        command_uid = command.get("command_uid")
                        command_type = command.get("command_type")

                        if not command_uid:
                            logger.error(
                                "Received command without a command UID. "
                                "Skipping execution."
                            )
                            continue

                        # Persist execution intent before performing the action.
                        if not command_store.begin_command(command_uid):
                            logger.warning(
                                "Duplicate or previously interrupted command "
                                "was not executed | ID: %s",
                                command_uid,
                            )
                            continue

                        try:
                            if command_type == "stop_process":
                                success, message = stop_process(command)
                            else:
                                success = False
                                message = (
                                    f"Unsupported command type: {command_type}"
                                )

                            status = "succeeded" if success else "failed"

                        except Exception as exc:
                            logger.exception(
                                "Command execution failed | Command: %s",
                                command_uid,
                            )

                            status = "failed"
                            message = str(exc)

                        # Save the result before attempting backend communication.
                        command_store.save_result(
                            command_uid,
                            status,
                            message,
                        )

                        flush_command_results()

                except Exception as exc:
                    handle_backend_failure(exc, "Command polling")

                if connected:
                    flush_command_results()

                last_command_poll = time.monotonic()

            time.sleep(1)

    finally:
        client.close()
        logger.info("Desktop agent HTTP client closed")


def main():
    try:
        run_agent()
    except AgentAuthenticationError as exc:
        logger.error("%s", exc)
        raise SystemExit(AUTHENTICATION_FAILURE_EXIT_CODE) from None
    except KeyboardInterrupt:
        logger.info("Desktop agent stopped by user")


if __name__ == "__main__":
    main()
