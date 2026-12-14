# MCP server guide

Install this project with `python -m pip install -e .` and authenticate once using `collab-agent auth login`. The local STDIO server starts with `python -m mcp_server.server`. It reads `COLLAB_AGENT_URL` and the CLI credential profile. Do not start it with an untrusted process or expose its local credentials.

The MCP server uses the official Python MCP SDK FastMCP API. Tool handlers call existing `/api/v1` routes with the current user's JWT. Authentication is mandatory; ownership, sharing, team roles and approval expiration continue to be enforced by the backend. Error messages are kept free of bearer tokens.

Tools cover agents, sessions, monitoring, capability registry, notifications, approvals, and the `request_process_stop_approval` workflow. There is no direct process termination tool, shell tool, or SQL tool. Session actions go through backend ownership/state checks. Read-only resources cover agents, sessions, monitoring, notifications and capabilities.

## Example workflow

1. Use `list_agents` and `list_sessions` to inspect data visible to the logged-in user.
2. Use `get_agent_resource_report` or `get_session_report` for detail.
3. For a sensitive process stop, call `request_process_stop_approval`; an authorized reviewer decides through the platform approval workflow.

No live MCP client connection has been verified as part of this implementation. See [MCP client configuration](MCP_CLIENT_CONFIGURATION.md).
