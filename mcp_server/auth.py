"""Authentication guard shared by MCP handlers."""
from mcp_server.config import load_config


def require_token() -> tuple[str, str]:
    url, token = load_config()
    if not token:
        raise PermissionError("No access token configured. Run 'collab-agent auth login' first.")
    return url, token
