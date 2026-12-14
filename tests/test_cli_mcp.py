from typer.testing import CliRunner
import asyncio
import json
import os
import sys

import pytest

from cli import main as cli_main
from cli.api import APIError
from mcp_server.server import create_server


runner = CliRunner()


def test_cli_help_registers_groups():
    result = runner.invoke(cli_main.app, ["--help"])
    assert result.exit_code == 0
    for group in ("auth", "agents", "sessions", "monitoring", "capabilities", "notifications", "teams", "approvals"):
        assert group in result.stdout


def test_cli_agent_list_uses_authenticated_api(monkeypatch):
    calls = []
    monkeypatch.setattr(cli_main.BackendClient, "get", lambda self, path, **kwargs: calls.append(path) or [{"id": 2, "name": "Desk"}])
    result = runner.invoke(cli_main.app, ["agents", "list"])
    assert result.exit_code == 0
    assert calls == ["/dashboard/agents"]
    assert "Desk" in result.stdout


@pytest.mark.parametrize(("args", "expected_path"), [
    (["sessions", "list"], "/sessions"),
    (["monitoring", "metrics", "12"], "/dashboard/metrics-history/12"),
    (["notifications", "count"], "/notifications/unread-count"),
    (["teams", "members", "4"], "/teams/4/members"),
    (["approvals", "inbox"], "/approvals/inbox"),
])
def test_cli_groups_call_expected_backend_routes(monkeypatch, args, expected_path):
    paths = []
    monkeypatch.setattr(cli_main.BackendClient, "get", lambda self, path, **kwargs: paths.append(path) or [])
    result = runner.invoke(cli_main.app, args)
    assert result.exit_code == 0
    assert paths == [expected_path]


def test_cli_login_never_echoes_password(monkeypatch):
    monkeypatch.setattr(cli_main, "set_token", lambda token: None)
    monkeypatch.setattr(cli_main.BackendClient, "post", lambda self, path, **kwargs: {"access_token": "secret-token"})
    result = runner.invoke(cli_main.app, ["auth", "login"], input="user@example.com\nprivate-password\n")
    assert result.exit_code == 0
    assert "private-password" not in result.stdout
    assert "secret-token" not in result.stdout


def test_cli_session_create_validates_json():
    result = runner.invoke(cli_main.app, ["sessions", "create", "--agent-type", "process_monitor", "--name", "watch", "--task-config", "[]"])
    assert result.exit_code == 2
    assert "JSON object" in result.output


def test_cli_approval_confirmation(monkeypatch):
    calls = []
    monkeypatch.setattr(cli_main.BackendClient, "post", lambda self, path, **kwargs: calls.append(path) or {"status": "approved"})
    result = runner.invoke(cli_main.app, ["approvals", "approve", "abc"], input="n\n")
    assert result.exit_code != 0
    assert not calls


def test_cli_auth_error_is_actionable(monkeypatch):
    def fail(*args, **kwargs): raise APIError(401, "Authentication expired or missing; run 'collab-agent auth login'.")
    monkeypatch.setattr(cli_main, "get_token", lambda: "present")
    monkeypatch.setattr(cli_main.BackendClient, "get", fail)
    result = runner.invoke(cli_main.app, ["auth", "status"])
    assert result.exit_code == 3
    assert "auth login" in result.output


def test_public_backend_route_is_still_gated_by_cli_auth(monkeypatch):
    monkeypatch.setattr(cli_main, "get_token", lambda: None)
    from cli import api
    monkeypatch.setattr(api, "get_token", lambda: None)
    result = runner.invoke(cli_main.app, ["capabilities", "list"])
    assert result.exit_code == 3
    assert "auth login" in result.output


def test_mcp_server_registers_handlers():
    server = create_server()
    assert server is not None
    tools = asyncio.run(server.list_tools())
    resources = asyncio.run(server.list_resources())
    templates = asyncio.run(server.list_resource_templates())
    names = {item.name for item in tools}
    assert {"list_agents", "create_session", "request_process_stop_approval", "list_pending_approvals"} <= names
    assert "terminate_process" not in names and "execute_shell" not in names
    assert len(resources) >= 5
    assert {"agents://{agent_id}/details", "sessions://{session_id}/logs"} <= {item.uriTemplate for item in templates}


def test_mcp_rejects_missing_authentication(monkeypatch):
    from mcp_server import auth
    monkeypatch.setattr(auth, "load_config", lambda: ("http://localhost:8000", None))
    try:
        auth.require_token()
    except PermissionError as exc:
        assert "auth login" in str(exc)
    else:
        raise AssertionError("missing token must be rejected")


def test_mcp_client_connects_and_invokes_read_tool(monkeypatch):
    from mcp.shared.memory import create_connected_server_and_client_session
    from mcp_server import tools as mcp_tools

    monkeypatch.setattr(mcp_tools, "get", lambda path, params=None: [{"id": 7, "name": "Mock agent"}])

    async def invoke():
        async with create_connected_server_and_client_session(create_server()) as session:
            response = await session.call_tool("list_agents", {})
            assert not response.isError
            assert "Mock agent" in json.dumps(response.model_dump(), default=str)

    asyncio.run(invoke())


def test_mcp_stdio_server_starts_and_exposes_tools():
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def connect():
        params = StdioServerParameters(command=sys.executable, args=["-m", "mcp_server.server"], env=os.environ.copy())
        async with stdio_client(params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                response = await session.list_tools()
                assert "list_agents" in {tool.name for tool in response.tools}

    asyncio.run(connect())

