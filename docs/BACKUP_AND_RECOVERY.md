# Backup and Recovery Guide

This guide covers SQLite file backups. It does not define a PostgreSQL backup process. Confirm the effective `DATABASE_URL` first; the default SQLite URL is relative to the backend process working directory, so do not infer the database file location from the URL without checking how the service is launched.

## Safe SQLite backup

Use SQLite’s online backup API, which copies a consistent database image while the source connection is open. Do not copy a live database file with a plain filesystem copy, and do not overwrite an existing backup. Store the backup in a restricted location separate from the database directory and application deployment.

Run the following with Python, replacing both absolute paths with the confirmed source database file and a new backup destination. This is an example of the standard-library backup procedure; it is not a project command.

```python
import sqlite3

source_path = r"C:\path\to\confirmed\agent_platform.db"
backup_path = r"D:\restricted-backups\agent-platform-2026-12-22.db"

with sqlite3.connect(source_path) as source:
    with sqlite3.connect(backup_path) as destination:
        source.backup(destination)
```

Protect the backup with the same access controls as the source database. A backup contains application data and may contain sensitive operational records.

## Verify a backup

Open the backup file, not the source, and check SQLite’s integrity and foreign-key results:

```python
import sqlite3

backup_path = r"D:\restricted-backups\agent-platform-2026-12-22.db"
with sqlite3.connect(backup_path) as db:
    db.execute("PRAGMA foreign_keys=ON")
    integrity = db.execute("PRAGMA integrity_check").fetchall()
    foreign_key_violations = db.execute("PRAGMA foreign_key_check").fetchall()

if integrity != [("ok",)]:
    raise RuntimeError(f"SQLite integrity check failed: {integrity!r}")
if foreign_key_violations:
    raise RuntimeError(f"Foreign-key violations: {foreign_key_violations!r}")
```

Keep a record of the backup path, capture time, and verification result. `foreign_key_check` returns no rows when it finds no violations. These checks verify the copied file’s structural integrity; they do not prove that every application-level workflow is recoverable.

## Restore to a separate test copy

Never use the production path as the first restore target. Copy the verified backup to a new, separate test file, and ensure the application under test is configured to use that copy through `DATABASE_URL` before starting it. Keep production services stopped only if a later, separately approved production restore is planned. Do not point a test instance at the production database.

Run the integrity and foreign-key checks above against the test copy. Then perform application-level checks in the isolated test environment. Do not apply migrations to the production database as part of a backup verification exercise.

## Recovery limitations and precautions

- A SQLite restore replaces the database state with the captured backup state; records written after the backup are absent from the restored copy.
- Keep backups from before and after schema migrations until post-migration verification and the recovery window are complete.
- The process snapshot migration archives orphan process rows in `agent_processes_legacy`. Its downgrade retains that archive but does not copy archived rows back into `agent_processes`. A schema downgrade is not a full data restore.
- Restoring a pre-migration backup is the documented path when pre-migration data is needed, but production restoration is an operational action requiring an outage window and an explicit target check.
- No automated backup schedule, retention period for backup files, encryption mechanism, or tested point-in-time recovery process is specified by the current implementation. Establish these operational controls separately.
