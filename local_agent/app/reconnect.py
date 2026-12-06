
import httpx

from local_agent.app.config import settings

class ReconnectController:
    """Classify backend failures and manage exponential retry delays."""

    RETRYABLE_STATUS_CODES = {408, 425, 429}

    def __init__(self):
        self.initial_delay = settings.AGENT_RECONNECT_INITIAL_DELAY_SECONDS
        self.max_delay = settings.AGENT_RECONNECT_MAX_DELAY_SECONDS
        self.multiplier = settings.AGENT_RECONNECT_MULTIPLIER

        if self.initial_delay <= 0:
            raise ValueError("Initial reconnect delay must be positive")

        if self.max_delay < self.initial_delay:
            raise ValueError(
                "Maximum reconnect delay must be greater than or equal "
                "to initial delay"
            )

        if self.multiplier < 1:
            raise ValueError("Reconnect multiplier must be at least 1")

        self.current_delay = self.initial_delay
        self.next_retry_at = 0.0

    def is_retryable(self, error: Exception) -> bool:
        """Return whether an error should trigger a reconnection attempt."""

        if isinstance(error, httpx.TransportError):
            return True

        if isinstance(error, httpx.HTTPStatusError):
            status_code = error.response.status_code
            return (
                status_code in self.RETRYABLE_STATUS_CODES
                or status_code >= 500
            )

        return False

    def get_next_delay(self) -> int:
        """Return current delay and increase it for the next retry."""

        delay = self.current_delay
        self.current_delay = min(
            self.current_delay * self.multiplier,
            self.max_delay,
        )
        return delay

    def schedule_retry(self, current_time: float) -> int:
        """Schedule the next retry and return its delay."""

        delay = self.get_next_delay()
        self.next_retry_at = current_time + delay
        return delay

    def is_retry_due(self, current_time: float) -> bool:
        """Check whether the next reconnection attempt is due."""

        return current_time >= self.next_retry_at

    def reset(self) -> None:
        """Reset retry delay after successful backend communication."""

        self.current_delay = self.initial_delay
        self.next_retry_at = 0.0
