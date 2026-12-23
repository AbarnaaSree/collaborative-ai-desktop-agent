# Collaborative AI Desktop Agent Platform

## Backend health probes

- `GET /health/live` returns HTTP 200 when the API process can serve requests.
  It does not check the database or background workers and returns only a
  minimal status.
- `GET /health/ready` returns HTTP 200 only after application startup, a
  successful database `SELECT 1`, and recent successful cycles from the agent
  monitor and session-recovery tasks. It returns HTTP 503 if any requirement
  is not met. Its response contains component booleans only.
- The existing `GET /health` response remains available for compatibility and
  retains its prior behavior; deployment probes should use the dedicated
  liveness and readiness routes.

The database health probe has a two-second default deadline. SQLite and
PostgreSQL/MySQL-compatible drivers receive a matching connection timeout
where supported; PostgreSQL also gets a statement timeout for the probe query.
Periodic-task freshness defaults to 90 seconds for agent monitoring and 30
seconds for session recovery. These values and the ten-second session-worker
shutdown grace period can be configured with `HEALTH_CHECK_TIMEOUT_SECONDS`,
`AGENT_MONITOR_HEALTH_MAX_AGE_SECONDS`,
`SESSION_RECOVERY_HEALTH_MAX_AGE_SECONDS`, and
`SHUTDOWN_GRACE_SECONDS`. The recovery scan interval is configured with
`SESSION_RECOVERY_INTERVAL_SECONDS`.

Configure deployment liveness probes against `/health/live` and readiness
probes against `/health/ready`; no deployment-specific probe configuration is
included in this repository.

## Operations documentation

- [Database Migration Runbook](docs/DATABASE_MIGRATION_RUNBOOK.md)
- [Data Retention Policy](docs/DATA_RETENTION_POLICY.md)
- [Backup and Recovery Guide](docs/BACKUP_AND_RECOVERY.md)
- [Deployment and Rollback Guide](docs/DEPLOYMENT_AND_ROLLBACK.md)

An AI-powered desktop agent platform designed to monitor, understand, and automate desktop environments through intelligent, permission-controlled operations.

## Overview

The Collaborative AI Desktop Agent Platform enables multiple users and teams to monitor and interact with desktop agents running on different computers.

Each computer runs a local agent that communicates securely with a central backend. Users can access connected agents through a web dashboard, monitor system activity, execute approved tasks, and collaborate remotely.

## Key Features

- **Desktop Monitoring:** Monitor processes, system resources, application health, and errors.
- **AI-Powered Automation:** Understand natural-language instructions and dynamically plan tasks.
- **Remote Agent Management:** Connect and manage agents across multiple computers.
- **Team Collaboration:** Support multiple users, teams, and permission levels.
- **Intelligent Recovery:** Detect application failures and perform authorized recovery actions.
- **Audit Logging:** Track commands, actions, approvals, and execution history.
- **Secure Communication:** Use authenticated connections between local agents and the central backend.

## Technology Stack

| Component | Technology |
|---|---|
| Local Agent | Python, Rust |
| Backend | Python, FastAPI |
| Frontend | React, TypeScript, Vite |
| Database | SQLite (initial development), PostgreSQL (planned) |
| AI Integration | OpenRouter API |
| Communication | REST API, WebSockets |
| Desktop Automation | Accessibility APIs and desktop interaction tools |

## Architecture

The platform consists of three primary components:

1. **Local Agent:** Runs on individual computers and handles monitoring, desktop observation, and authorized execution.
2. **Central Backend:** Manages users, teams, agents, tasks, permissions, and communication.
3. **Web Dashboard:** Provides a collaborative interface for monitoring and managing connected agents.

## Project Structure

```text
collaborative-ai-agent/
├── backend/
│   ├── app/
│   │   ├── core/
│   │   ├── api/
│   │   ├── models/
│   │   ├── schemas/
│   │   └── services/
│   ├── tests/
│   ├── .env.example
│   └── requirements.txt
├── local-agent/
├── frontend/
├── database/
├── docs/
├── scripts/
└── README.md
```

## Development Status

**Current Phase:** Project Foundation

The initial repository structure, Python environment, backend dependencies, and React frontend have been established.

Upcoming development includes local agent capabilities, system monitoring, AI integration, backend services, and collaborative remote management.

## Security Principles

- Permission-controlled desktop operations.
- Authentication and role-based access control.
- Secure agent-to-server communication.
- Explicit approval for sensitive operations.
- Auditable command and execution history.
- No unrestricted AI-controlled system command execution.

### API endpoint configuration

Configure `COLLAB_AGENT_URL` for the CLI and MCP client, or set it with
`collab-agent auth login --url <base-url>`. Desktop agents use
`AGENT_SERVER_URL`. Remote endpoints must use HTTPS; HTTP is accepted only for
`localhost` and IP loopback addresses such as `127.0.0.1` and `::1`. URLs with
embedded credentials or unsupported schemes are rejected. For development on
another machine or across a LAN, use an HTTPS endpoint with a trusted
certificate (for example, a development reverse proxy); private LAN HTTP is
not allowed.

### Authentication abuse protection

The backend records pseudonymous login failures and valid registration
requests in its configured SQLAlchemy database. Defaults are 10 failed
attempts per normalized account and 5 per IP/account pair per 15 minutes, with
a separate 30-failure IP ceiling. Registration is limited to 5 valid requests
per IP per hour. Configure these limits with `AUTH_LOGIN_WINDOW_SECONDS`,
`AUTH_LOGIN_ACCOUNT_MAX_FAILED_ATTEMPTS`,
`AUTH_LOGIN_IP_MAX_FAILED_ATTEMPTS`,
`AUTH_LOGIN_IP_ACCOUNT_MAX_FAILED_ATTEMPTS`,
`AUTH_REGISTRATION_WINDOW_SECONDS`, and
`AUTH_REGISTRATION_IP_MAX_ATTEMPTS`.

Admission and event recording use a short transaction serialized by a
singleton row in the shared database. Login attempts reserve a slot before
password verification; the transaction ends before password hashing. A
successful attempt deletes its pending reservation, while a failure keeps it
as a window event. Abandoned reservations expire after at most 60 seconds.
Thus successful logins do not add to the failed-attempt count, and concurrent
workers cannot all pass the same bucket check. Simultaneous valid logins can
receive 429 briefly if all slots are reserved while their password checks are
in flight. The singleton serializes authentication limiter updates globally,
so use a shared production database and monitor write contention at scale.

Apply both Alembic migrations before deployment. If rate-limit storage or its
database lock is unavailable, authentication remains available and the limiter
fails open with a credential-free warning. Validly shaped registration
requests under the configured limit receive the same 200 response for new and
duplicate accounts; clients
no longer receive a user ID or profile from registration and should sign in
afterward. Malformed login or registration bodies are rejected by schema
validation before limiter/database work and do not consume a rate budget;
request-volume protection for malformed traffic belongs at the trusted
ingress. The limiter uses the ASGI peer address and does not read
`X-Forwarded-For`; configure trusted proxy handling at the ASGI server only
when requests can arrive exclusively through that proxy. Bucket identifiers
are HMACs derived from `JWT_SECRET_KEY`, so changing that key clears effective
rate-limit history. Successful login does not clear prior failed attempts.
Registration hashes the submitted password before attempting the account
insert, including for duplicate addresses, to reduce timing differences. The
database still takes different insert/constraint paths for new and existing
accounts, so response timing is not guaranteed to be indistinguishable and
this should not be treated as complete protection against high-resolution,
repeated timing analysis.

## License

License to be decided.

