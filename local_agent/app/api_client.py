
import httpx

from local_agent.app.constants import MAX_PROCESSES_PER_SNAPSHOT
from local_agent.app.config import settings
from local_agent.app.errors import AgentAuthenticationError, authentication_failure_message
from cli.url_security import validate_base_url


class AgentAPIClient:
    """HTTP client for communication with the central backend."""

    def __init__(self):
        self.base_url = validate_base_url(settings.AGENT_SERVER_URL)
        self.timeout = settings.AGENT_REQUEST_TIMEOUT_SECONDS
        self._client = httpx.Client(timeout=self.timeout)
        self._closed = False

    def _get_headers(self) -> dict:
        token = settings.AGENT_TOKEN.get_secret_value()

        if not token:
            raise AgentAuthenticationError(
                "AGENT_TOKEN is not configured. Set the agent credential, "
                "then restart the desktop agent."
            )

        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("Agent API client is closed")

    def _post(self, endpoint: str, **kwargs) -> dict:
        self._ensure_open()

        response = self._client.post(
            f"{self.base_url}{endpoint}",
            headers=self._get_headers(),
            **kwargs,
        )
        self._raise_for_status(response)
        return response.json()

    def _get(self, endpoint: str) -> list[dict]:
        self._ensure_open()

        response = self._client.get(
            f"{self.base_url}{endpoint}",
            headers=self._get_headers(),
        )
        self._raise_for_status(response)
        return response.json()

    @staticmethod
    def _raise_for_status(response) -> None:
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in {401, 403}:
                raise AgentAuthenticationError(
                    authentication_failure_message(exc.response.status_code)
                ) from None
            raise

    def submit_metrics(self, metrics: dict) -> dict:
        """Submit system resource metrics to the backend."""
        return self._post("/api/v1/agents/metrics", json=metrics)

    def submit_process_snapshot(
        self,
        processes: list[dict],
        *,
        is_complete: bool = True,
    ) -> dict:
        """Submit a process snapshot to the backend."""
        if len(processes) > MAX_PROCESSES_PER_SNAPSHOT:
            raise ValueError(
                "Process snapshot exceeds the backend limit of "
                f"{MAX_PROCESSES_PER_SNAPSHOT} processes"
            )

        return self._post(
            "/api/v1/agents/processes",
            json={"processes": list(processes), "is_complete": is_complete},
        )

    def send_heartbeat(self) -> dict:
        """Send an agent heartbeat to the backend."""
        return self._post("/api/v1/agents/heartbeat")

    def report_capabilities(self, capabilities: list[dict]) -> dict:
        """Report supported desktop agent capabilities."""
        return self._post(
            "/api/v1/agents/capabilities",
            json={"capabilities": capabilities},
        )

    def get_pending_commands(self) -> list[dict]:
        """Fetch and claim pending commands assigned to this agent."""
        return self._get("/api/v1/agents/commands/pending")

    def report_command_result(
        self,
        command_uid: str,
        status: str,
        result_message: str | None = None,
    ) -> dict:
        """Report the execution result of a claimed command."""
        payload = {
            "status": status,
            "result_message": result_message,
        }

        return self._post(
            f"/api/v1/agents/commands/{command_uid}/result",
            json=payload,
        )

    def close(self) -> None:
        """Close the persistent HTTP connection pool."""
        if not self._closed:
            self._client.close()
            self._closed = True

    def __enter__(self):
        self._ensure_open()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()
