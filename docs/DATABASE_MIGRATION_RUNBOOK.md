# Database Migration Runbook

This runbook describes the Alembic workflow currently configured for the backend. The migration environment reads `DATABASE_URL` from application settings (default: `sqlite:///./agent_platform.db`). Confirm the configured URL and target database before running any migration.

## Before a migration

1. Schedule a maintenance window. Stop application instances and workers that can write to the database. The process snapshot integrity migration takes a SQLite writer lock and rebuilds tables; writes must not race the migration.
2. Make and verify a recoverable database backup using [Backup and Recovery Guide](BACKUP_AND_RECOVERY.md).
3. Confirm the backend environment and `DATABASE_URL` point to the intended database. Do not rely on the default URL in a production environment.
4. From the `backend` directory, inspect the Alembic state and available revisions:

   ```text
   alembic -c alembic.ini current
   alembic -c alembic.ini heads
   alembic -c alembic.ini history
   ```

   The application’s migration environment uses online connections for normal upgrades. The current process snapshot integrity migration explicitly rejects offline SQL generation.

## Apply migrations

With the application stopped and backup verified, run from `backend`:

```text
alembic -c alembic.ini upgrade head
```

The migration environment loads the database URL from application settings and configures SQLite foreign-key enforcement on Alembic’s own engine. Review the command output and then use the post-deployment checks in [Deployment and Rollback Guide](DEPLOYMENT_AND_ROLLBACK.md).

## SQLite foreign keys

The application installs a SQLite connection hook that executes `PRAGMA foreign_keys=ON` for each new connection. Alembic installs the same hook on its separate engine. The process snapshot integrity migration also checks that foreign-key enforcement is enabled on its SQLite connection and runs `PRAGMA foreign_key_check` before completing.

SQLite enforces this setting per connection. A separate SQLite utility connection does not inherit the application’s hook. Enable foreign keys on that connection before starting a transaction when performing manual integrity checks.

## Process snapshot integrity migration

Revision `c7e2a916d431` follows `ac31f8d2be70`. Its preflight requires the expected agent, process, and snapshot tables, columns, primary keys, indexes, and direct agent cascade foreign keys. It rejects an existing `agent_processes_legacy` table, duplicate `(agent_id, snapshot_uid)` snapshot keys, null key values, or process/snapshot rows whose agent is missing. It fails closed on an unexpected schema.

The migration acquires a SQLite `BEGIN IMMEDIATE` writer lock before classifying process rows. It copies rows without a matching snapshot into `agent_processes_legacy`, verifies the archive row count and checksum, then removes those orphan rows from the canonical `agent_processes` table. It verifies canonical row preservation and adds a unique `(agent_id, snapshot_uid)` key to snapshots and a composite cascading foreign key from processes to snapshots. The legacy archive has no foreign keys so it survives deletion of the source agent.

The archive is preserved by downgrade, but the downgrade does not copy archived rows back into `agent_processes`. Treat the archive as historical data and retain the verified backup independently.

## Failure recovery

The migration includes transactional checks and tests for failure rollback on SQLite. If an upgrade reports an error:

1. Keep the application stopped and preserve the error output.
2. Do not manually delete the archive table, edit `alembic_version`, or retry against a modified schema.
3. Check whether the revision remains at the pre-migration value and whether the verified backup is still available. Use a separate restored test copy to investigate or validate recovery.
4. If the database state is uncertain, stop and recover from the verified backup using the separate-copy procedure before planning a production restore.

## Downgrade acknowledgement

The `c7e2a916d431` downgrade is refused unless the explicit Alembic argument is supplied:

```text
alembic -c alembic.ini -x allow_lossy_process_snapshot_downgrade=true downgrade ac31f8d2be70
```

This acknowledgement only permits removal of the added constraints and index. It does not restore archived rows to the canonical process table, and it keeps `agent_processes_legacy`. Do not treat this command as a complete data rollback. Prefer forward fixes or restoring a verified pre-migration backup when full pre-migration data is required.

## PostgreSQL verification status

The migration contains PostgreSQL-specific table locking and sequence synchronization branches, but PostgreSQL verification is **pending Stage 2G**. Do not consider the PostgreSQL path rehearsed or production-verified until that stage has completed.
