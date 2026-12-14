"""Backend API access for MCP handlers."""
from cli.api import BackendClient
from mcp_server.auth import require_token


def client() -> BackendClient:
    url, token = require_token()
    return BackendClient(url, token)


def get(path: str, params=None): return client().get(path, params=params)
def post(path: str, body=None): return client().post(path, json=body)
