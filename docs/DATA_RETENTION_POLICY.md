# Data Retention Policy

The backend currently implements retention configuration and a read-only dry-run report. The configured periods are defaults and can be overridden through the corresponding application settings.

| Data category | Setting | Default | Dry-run eligibility |
|---|---|---:|---|
| Agent metrics | `METRICS_RETENTION_DAYS` | 90 days | Metrics recorded before the cutoff |
| Process snapshots | `PROCESS_SNAPSHOT_RETENTION_DAYS` | 30 days | Old snapshots not protected by an active process-monitor session |
| Activity logs | `ACTIVITY_LOG_RETENTION_DAYS` | 180 days | Logs created before the cutoff |
| Session history | `SESSION_HISTORY_RETENTION_DAYS` | 180 days | Stopped, completed, or failed sessions with a non-null completion time before the cutoff; informational only |
| Website monitor checks | `WEBSITE_CHECK_RETENTION_DAYS` | 30 days | Checks before the cutoff |
| Resolved incidents | `RESOLVED_INCIDENT_RETENTION_DAYS` | 365 days | Resolved incidents with a non-null resolution time before the cutoff |
| Read notifications | `READ_NOTIFICATION_RETENTION_DAYS` | 90 days | Read notifications with a non-null read time before the cutoff |

Each setting is validated from 1 through 36,500 days.

## Protected and informational records

- For an active or paused `process_monitor` session, the cursor snapshot and every later snapshot for that agent are protected. If the session has no `last_snapshot_id` cursor, all snapshots for that agent are protected. Snapshot ID order is used; completeness and matching timestamps do not change this protection.
- Related process rows are counted through matching `agent_id` and `snapshot_uid`. Orphan process rows are reported separately.
- Created, running, and paused sessions are counted as protected session records.
- Open incidents and unread notifications are counted as protected records.
- Pending commands and pending approvals are reported as protected; they are not retention candidates.
- Completed session history counts only session parent rows. Related logs, events, checks, incidents, and reports need separate dependency review. The report marks this category informational and unsafe for deletion.

## Cutoff and dry-run behavior

The report normalizes its generation time to UTC. A naive supplied timestamp is interpreted as UTC; an aware timestamp is converted to UTC. Each cutoff is `generated_at - configured_days`, and eligibility uses a timestamp strictly earlier than that cutoff.

`get_retention_dry_run` runs aggregate counts and returns category reports. It has no delete, update, commit, or background-task behavior. Counts can change if database contents or the current-time-derived cutoff changes between calls.

**Automatic deletion is not implemented.** No retention scheduler or user-facing endpoint for this report is documented in the current implementation. The counts must not be interpreted as a deletion job or command.
