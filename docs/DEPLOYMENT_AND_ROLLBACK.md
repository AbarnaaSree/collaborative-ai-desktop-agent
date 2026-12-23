# Deployment and Rollback Guide

## Pre-deployment checklist

- Confirm the release and intended environment.
- Confirm the effective `DATABASE_URL` and that the migration process will use the intended database.
- Review Alembic `current`, `heads`, and `history` from the backend directory.
- Make and verify a separate database backup using [Backup and Recovery Guide](BACKUP_AND_RECOVERY.md).
- Schedule a maintenance window and stop application instances and workers that can write during schema migration.
- Review the release’s migration behavior and rollback implications. For PostgreSQL, migration verification remains pending Stage 2G.

## Database migration precautions

Apply the configured Alembic head from `backend`:

```text
alembic -c alembic.ini upgrade head
```

Alembic reads `DATABASE_URL` from application settings. The process snapshot integrity migration locks SQLite writes, checks the expected schema, preserves orphan rows in `agent_processes_legacy`, and adds snapshot ownership constraints. Keep writers stopped until migration and verification are complete. See [Database Migration Runbook](DATABASE_MIGRATION_RUNBOOK.md) for preflight and failure details.

## Health and readiness checks

- `GET /health/live` reports process liveness and does not check the database or background workers.
- `GET /health/ready` requires startup completion, a successful database `SELECT 1`, and recent successful agent-monitor and session-recovery cycles. It returns HTTP 200 when all checks pass, or HTTP 503 otherwise. Its component booleans identify the failing readiness requirement.
- The existing `GET /health` endpoint remains for compatibility; deployment probes should use the dedicated liveness and readiness routes.

After starting the release, check liveness and readiness through the service’s configured base URL. The repository does not specify a deployment platform, probe configuration, startup command, or service URL, so those values must come from the deployment environment.

## Rollback procedure

Prefer a forward fix when the new release can be corrected safely. If release rollback is needed, first determine whether the prior application version can read the migrated schema; no general compatibility guarantee is documented.

For revision `c7e2a916d431`, Alembic downgrade requires explicit acknowledgement:

```text
alembic -c alembic.ini -x allow_lossy_process_snapshot_downgrade=true downgrade ac31f8d2be70
```

This removes the new composite constraints and index but does not restore archived orphan rows into `agent_processes`; it retains `agent_processes_legacy`. It is therefore not a full data rollback. If full pre-migration data is required, use a verified pre-migration backup restored to a separately verified target under an approved maintenance procedure. Do not run the downgrade or overwrite the production database as an exploratory step.

## Post-deployment verification

1. Confirm Alembic reports the expected current revision.
2. Confirm `/health/live` is successful and `/health/ready` returns HTTP 200 with all components true.
3. Review service and migration logs for errors without exposing credentials or database connection secrets.
4. For SQLite, check foreign-key integrity on the intended database using a controlled connection with foreign keys enabled. The integrity migration itself runs `PRAGMA foreign_key_check`; backup verification is documented separately.
5. Confirm the verified pre-deployment backup remains available through the operational recovery window.

No application-specific post-deployment smoke-test command or automated rollback mechanism is defined in the repository.
