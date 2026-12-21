"""Agent runtime errors with safe messages for operational failures."""


class AgentAuthenticationError(RuntimeError):
    """Permanent authentication or agent authorization failure."""


AUTHENTICATION_FAILURE_EXIT_CODE = 78


def authentication_failure_message(status_code: int) -> str:
    if status_code == 401:
        return (
            "Backend rejected agent authentication (HTTP 401). Check "
            "AGENT_TOKEN and confirm it is current, then restart the desktop agent."
        )
    return (
        "Backend denied agent authorization (HTTP 403). Check the agent's "
        "backend authorization and configuration, then restart the desktop agent."
    )
