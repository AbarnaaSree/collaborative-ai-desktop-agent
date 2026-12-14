# MCP client configuration

## Generic STDIO configuration

Install the repository in the Python environment that the client will use:

```sh
python -m pip install -e .
collab-agent auth login --url http://127.0.0.1:8000
```

Configure the MCP client to launch `python` with arguments `-m`, `mcp_server.server`, and environment variable `COLLAB_AGENT_URL` set to the backend base URL. For example, a JSON-shaped configuration is:

```json
{
  "mcpServers": {
    "collab-agent": {
      "command": "python",
      "args": ["-m", "mcp_server.server"],
      "env": {"COLLAB_AGENT_URL": "http://127.0.0.1:8000"}
    }
  }
}
```

Use the absolute Python executable path if the client does not inherit the same PATH. Authenticate using the same OS user and Python profile, or provide `COLLAB_AGENT_TOKEN` through the client's protected environment mechanism. The access token is not part of the client JSON.

## Tools and resources

Tools include `list_agents`, `get_agent_details`, `get_agent_status`, `get_agent_capabilities`, session list/details/logs/report/create/pause/resume/stop, system metrics, resource reports, website status/incidents, capabilities, notifications, pending approvals, approval lookup and `request_process_stop_approval`. Resources include `agents://list`, `agents://{agent_id}/details`, `agents://{agent_id}/metrics`, `agents://{agent_id}/capabilities`, `sessions://list`, `sessions://{session_id}/details`, `sessions://{session_id}/logs`, `monitoring://overview`, `monitoring://websites`, `monitoring://incidents`, `notifications://unread`, and `capabilities://registry`.

## Troubleshooting

Check that the backend is reachable and the token is valid with `collab-agent auth status`. A 401 requires a fresh login. A 403/404 means backend authorization or resource visibility rejected the request. STDIO protocol output uses stdout; do not wrap the server with scripts that print banners to stdout. This guide describes the protocol configuration shape; no particular MCP desktop client is claimed as tested.
