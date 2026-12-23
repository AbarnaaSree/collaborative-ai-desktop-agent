"""Read-only data-retention eligibility and dry-run reporting."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import (
    ActivityLog,
    AgentCommand,
    ApprovalRequest,
    AgentMetric,
    AgentProcess,
    AgentProcessSnapshot,
    AgentSession,
    Notification,
    WebsiteMonitorCheck,
    WebsiteMonitorIncident,
)


@dataclass(frozen=True)
class RetentionCategoryReport:
    category: str
    cutoff: datetime | None
    eligible_records: int
    protected_records: int | None = None
    related_eligible_records: int | None = None
    related_protected_records: int | None = None
    note: str | None = None
    informational_only: bool = False
    safe_for_deletion: bool | None = None
    orphan_records: int | None = None


@dataclass(frozen=True)
class RetentionDryRunReport:
    generated_at: datetime
    categories: tuple[RetentionCategoryReport, ...]


def _count(db: Session, statement) -> int:
    return int(db.scalar(statement) or 0)


def _snapshot_is_protected():
    """Protect the cursor snapshot and every later snapshot for active work.

    A missing cursor protects all snapshots for that agent. Snapshot IDs are
    the process monitor's ordering key, so equal recorded_at timestamps do not
    change this decision. Completeness also does not make cursor data disposable.
    """

    cursor_id = AgentSession.result["last_snapshot_id"].as_integer()
    return (
        select(AgentSession.id)
        .where(
            AgentSession.agent_id == AgentProcessSnapshot.agent_id,
            AgentSession.agent_type == "process_monitor",
            AgentSession.status.in_(("running", "paused")),
            or_(cursor_id.is_(None), AgentProcessSnapshot.id >= cursor_id),
        )
        .exists()
    )


def get_retention_dry_run(
    db: Session,
    *,
    now: datetime | None = None,
) -> RetentionDryRunReport:
    """Count records older than configured cutoffs without modifying data.

    All counts are SQL aggregates. This function deliberately has no delete,
    update, commit, or background-task behavior. Counts are stable only when
    both database state and the cutoff timestamp are unchanged; calls using the
    default current time can cross a retention boundary between runs.
    """

    generated_at = now or datetime.now(timezone.utc)
    if generated_at.tzinfo is None:
        generated_at = generated_at.replace(tzinfo=timezone.utc)
    else:
        generated_at = generated_at.astimezone(timezone.utc)

    def cutoff(days: int) -> datetime:
        return generated_at - timedelta(days=days)

    metrics_cutoff = cutoff(settings.METRICS_RETENTION_DAYS)
    snapshots_cutoff = cutoff(settings.PROCESS_SNAPSHOT_RETENTION_DAYS)
    activity_cutoff = cutoff(settings.ACTIVITY_LOG_RETENTION_DAYS)
    sessions_cutoff = cutoff(settings.SESSION_HISTORY_RETENTION_DAYS)
    checks_cutoff = cutoff(settings.WEBSITE_CHECK_RETENTION_DAYS)
    incidents_cutoff = cutoff(settings.RESOLVED_INCIDENT_RETENTION_DAYS)
    notifications_cutoff = cutoff(settings.READ_NOTIFICATION_RETENTION_DAYS)

    snapshot_protected = _snapshot_is_protected()
    eligible_snapshots = and_(
        AgentProcessSnapshot.recorded_at < snapshots_cutoff,
        ~snapshot_protected,
    )
    process_snapshot_join = and_(
        AgentProcess.snapshot_uid == AgentProcessSnapshot.snapshot_uid,
        AgentProcess.agent_id == AgentProcessSnapshot.agent_id,
    )
    orphan_process_rows = ~select(AgentProcessSnapshot.id).where(
        AgentProcessSnapshot.agent_id == AgentProcess.agent_id,
        AgentProcessSnapshot.snapshot_uid == AgentProcess.snapshot_uid,
    ).exists()

    active_session_filter = AgentSession.status.in_(("created", "running", "paused"))
    completed_session_filter = and_(
        AgentSession.status.in_(("stopped", "completed", "failed")),
        AgentSession.completed_at.is_not(None),
        AgentSession.completed_at < sessions_cutoff,
    )

    categories = (
        RetentionCategoryReport(
            "agent_metrics",
            metrics_cutoff,
            _count(db, select(func.count(AgentMetric.id)).where(
                AgentMetric.recorded_at < metrics_cutoff
            )),
        ),
        RetentionCategoryReport(
            "process_snapshots",
            snapshots_cutoff,
            _count(db, select(func.count(AgentProcessSnapshot.id)).where(eligible_snapshots)),
            protected_records=_count(db, select(func.count(AgentProcessSnapshot.id)).where(
                AgentProcessSnapshot.recorded_at < snapshots_cutoff,
                snapshot_protected,
            )),
            related_eligible_records=_count(
                db,
                select(func.count(AgentProcess.id))
                .join(AgentProcessSnapshot, process_snapshot_join)
                .where(eligible_snapshots),
            ),
            related_protected_records=_count(
                db,
                select(func.count(AgentProcess.id))
                .join(AgentProcessSnapshot, process_snapshot_join)
                .where(
                    AgentProcessSnapshot.recorded_at < snapshots_cutoff,
                    snapshot_protected,
                ),
            ),
            note="Related process rows are counted through matching agent_id and snapshot_uid.",
            orphan_records=_count(
                db,
                select(func.count(AgentProcess.id)).where(orphan_process_rows),
            ),
        ),
        RetentionCategoryReport(
            "activity_logs",
            activity_cutoff,
            _count(db, select(func.count(ActivityLog.id)).where(
                ActivityLog.created_at < activity_cutoff
            )),
        ),
        RetentionCategoryReport(
            "completed_session_history",
            sessions_cutoff,
            _count(db, select(func.count(AgentSession.id)).where(completed_session_filter)),
            protected_records=_count(db, select(func.count(AgentSession.id)).where(
                active_session_filter
            )),
            note=(
                "Counts completed session parents only. Logs, events, checks, incidents, "
                "and report dependencies must be reviewed before any future deletion. "
                "This count is informational and is not a deletion candidate."
            ),
            informational_only=True,
            safe_for_deletion=False,
        ),
        RetentionCategoryReport(
            "website_monitor_checks",
            checks_cutoff,
            _count(db, select(func.count(WebsiteMonitorCheck.id)).where(
                WebsiteMonitorCheck.checked_at < checks_cutoff
            )),
        ),
        RetentionCategoryReport(
            "resolved_incidents",
            incidents_cutoff,
            _count(db, select(func.count(WebsiteMonitorIncident.id)).where(
                WebsiteMonitorIncident.status == "resolved",
                WebsiteMonitorIncident.resolved_at.is_not(None),
                WebsiteMonitorIncident.resolved_at < incidents_cutoff,
            )),
            protected_records=_count(db, select(func.count(WebsiteMonitorIncident.id)).where(
                WebsiteMonitorIncident.status == "open"
            )),
        ),
        RetentionCategoryReport(
            "read_notifications",
            notifications_cutoff,
            _count(db, select(func.count(Notification.id)).where(
                Notification.is_read.is_(True),
                Notification.read_at.is_not(None),
                Notification.read_at < notifications_cutoff,
            )),
            protected_records=_count(db, select(func.count(Notification.id)).where(
                Notification.is_read.is_(False)
            )),
        ),
        RetentionCategoryReport(
            "pending_commands",
            None,
            0,
            protected_records=_count(db, select(func.count(AgentCommand.id)).where(
                AgentCommand.status == "pending"
            )),
            note="Pending commands are excluded from automatic retention eligibility.",
        ),
        RetentionCategoryReport(
            "pending_approvals",
            None,
            0,
            protected_records=_count(db, select(func.count(ApprovalRequest.id)).where(
                ApprovalRequest.status == "pending"
            )),
            note="Pending approvals are excluded from automatic retention eligibility.",
        ),
    )

    return RetentionDryRunReport(generated_at=generated_at, categories=categories)
