
from unittest.mock import patch

import httpx
import pytest

from local_agent.app.reconnect import ReconnectController


@pytest.fixture
def controller():
    with (
        patch(
            "local_agent.app.reconnect.settings.AGENT_RECONNECT_INITIAL_DELAY_SECONDS",
            2,
        ),
        patch(
            "local_agent.app.reconnect.settings.AGENT_RECONNECT_MAX_DELAY_SECONDS",
            60,
        ),
        patch(
            "local_agent.app.reconnect.settings.AGENT_RECONNECT_MULTIPLIER",
            2,
        ),
    ):
        yield ReconnectController()


def make_http_error(status_code):
    request = httpx.Request("GET", "http://localhost:8000")
    response = httpx.Response(status_code, request=request)

    return httpx.HTTPStatusError(
        "HTTP error",
        request=request,
        response=response,
    )


def test_exponential_backoff_sequence(controller):
    delays = [
        controller.get_next_delay()
        for _ in range(8)
    ]

    assert delays == [2, 4, 8, 16, 32, 60, 60, 60]


def test_retry_delay_resets_after_success(controller):
    controller.get_next_delay()
    controller.get_next_delay()
    controller.get_next_delay()

    controller.reset()

    assert controller.get_next_delay() == 2


def test_network_connection_error_is_retryable(controller):
    error = httpx.ConnectError("Backend unavailable")

    assert controller.is_retryable(error) is True


def test_network_timeout_is_retryable(controller):
    error = httpx.ReadTimeout("Request timed out")

    assert controller.is_retryable(error) is True


@pytest.mark.parametrize("status_code", [408, 425, 429, 500, 502, 503, 504])
def test_temporary_http_errors_are_retryable(controller, status_code):
    error = make_http_error(status_code)

    assert controller.is_retryable(error) is True


@pytest.mark.parametrize("status_code", [400, 401, 403, 404, 422])
def test_permanent_http_errors_are_not_retryable(controller, status_code):
    error = make_http_error(status_code)

    assert controller.is_retryable(error) is False


def test_unexpected_exception_is_not_retryable(controller):
    error = ValueError("Invalid configuration")

    assert controller.is_retryable(error) is False


def test_invalid_initial_delay_rejected():
    with (
        patch(
            "local_agent.app.reconnect.settings.AGENT_RECONNECT_INITIAL_DELAY_SECONDS",
            0,
        ),
        pytest.raises(ValueError, match="Initial reconnect delay"),
    ):
        ReconnectController()


def test_maximum_delay_cannot_be_less_than_initial_delay():
    with (
        patch(
            "local_agent.app.reconnect.settings.AGENT_RECONNECT_INITIAL_DELAY_SECONDS",
            10,
        ),
        patch(
            "local_agent.app.reconnect.settings.AGENT_RECONNECT_MAX_DELAY_SECONDS",
            5,
        ),
        pytest.raises(ValueError, match="Maximum reconnect delay"),
    ):
        ReconnectController()


def test_multiplier_must_be_at_least_one():
    with (
        patch(
            "local_agent.app.reconnect.settings.AGENT_RECONNECT_MULTIPLIER",
            0,
        ),
        pytest.raises(ValueError, match="Reconnect multiplier"),
    ):
        ReconnectController()

def test_schedule_retry_sets_next_retry_time(controller):
    delay = controller.schedule_retry(100.0)

    assert delay == 2
    assert controller.next_retry_at == 102.0


def test_retry_is_only_due_after_scheduled_time(controller):
    controller.schedule_retry(100.0)

    assert controller.is_retry_due(101.0) is False
    assert controller.is_retry_due(102.0) is True


def test_reset_clears_retry_schedule(controller):
    controller.schedule_retry(100.0)
    controller.get_next_delay()

    controller.reset()

    assert controller.current_delay == 2
    assert controller.next_retry_at == 0.0
    assert controller.is_retry_due(100.0) is True