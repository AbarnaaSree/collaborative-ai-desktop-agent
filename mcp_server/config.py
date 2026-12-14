"""MCP server configuration sourced from the environment or CLI profile."""
from cli.config import backend_url, get_token


def load_config() -> tuple[str, str | None]:
    return backend_url(), get_token()
