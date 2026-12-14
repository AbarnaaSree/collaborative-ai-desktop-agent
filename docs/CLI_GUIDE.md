# CLI guide

## Install and configure

From the repository root, install with `python -m pip install -e .`. The command is `collab-agent`; `python -m cli.main` is also supported. Set the backend base URL with `collab-agent auth login --url http://localhost:8000`, then enter the email and password at the hidden prompt. Passwords are sent only to `/api/v1/auth/login` and are never saved. Access tokens use the OS credential store. If no usable credential store exists, configure one or provide `COLLAB_AGENT_TOKEN` through a secure environment mechanism; tokens are never written to the config file. `COLLAB_AGENT_URL` overrides the saved URL.

## Commands

- `auth login|logout|status`
- `agents list|get <id>|status|capabilities <id>`
- `sessions list|get <uid>|logs <uid>|report <uid>|create|pause <uid>|resume <uid>|stop <uid>`
- `monitoring status|metrics <agent-id>|websites|incidents --session-id <uid>`
- `capabilities list|agent <agent-id>`
- `notifications list|unread|count`
- `teams list|members <team-id>`
- `approvals inbox|mine|approve <uid>|reject <uid>`

Session creation accepts `--agent-type`, `--name`, `--task-config` (JSON object), and optional `--agent-id` / `--team-id`; values are validated again by the backend. Use `--yes` on stop and approval decisions to skip interactive confirmation. Approval decisions accept an optional `--reason`.

All data access and actions use the logged-in user's bearer token and backend authorization. API errors use exit code 2; missing/expired authentication uses exit code 3; user-cancelled confirmation uses Typer's nonzero abort status.

## Examples

```sh
collab-agent auth login --url http://127.0.0.1:8000
collab-agent agents list
collab-agent sessions report SESSION_UID
collab-agent approvals inbox
```

Troubleshooting: start the FastAPI service, check the URL, then run `auth status`. If credentials expire, log in again. Install an OS keyring backend to avoid the permission-restricted config fallback.
