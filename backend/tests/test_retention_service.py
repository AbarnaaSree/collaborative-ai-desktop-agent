from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core import config
from app.core.config import Settings
from app.core.database import Base
from app.models import (
    ActivityLog,
    Agent,
    AgentCommand,
    AgentMetric,
    AgentProcess,
    AgentProcessSnapshot,
    AgentSession,
    ApprovalRequest,
    Notification,
    User,
    WebsiteMonitorCheck,
    WebsiteMonitorIncident,
)
from app.services.retention_service import get_retention_dry_run


def _database():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    return engine, sessionmaker(bind=engine)


def _category(report, name):
    return next(item for item in report.categories if item.category == name)


def _add_owner_and_agent(db, suffix="one"):
    owner = User(
        email=f"retention-{suffix}@example.com",
        full_name="Retention",
        hashed_password="x",
    )
    db.add(owner)
    db.flush()
    agent = Agent(
        name=f"Agent {suffix}",
        hostname=f"HOST-{suffix}",
        operating_system="test",
        agent_version="1",
        registered_by=owner.id,
    )
    db.add(agent)
    db.flush()
    return owner, agent


def _database_state(db):
    """Return every row in the isolated test schema for mutation assertions."""

    return {
        table.name: tuple(
            tuple(row)
            for row in db.execute(select(*table.columns)).all()
        )
        for table in Base.metadata.sorted_tables
    }


def test_retention_settings_have_validated_defaults():
    settings = Settings(_env_file=None, JWT_SECRET_KEY="test-only-placeholder")
    assert settings.METRICS_RETENTION_DAYS == 90
    assert settings.PROCESS_SNAPSHOT_RETENTION_DAYS == 30
    assert settings.ACTIVITY_LOG_RETENTION_DAYS == 180
    assert settings.SESSION_HISTORY_RETENTION_DAYS == 180
    assert settings.WEBSITE_CHECK_RETENTION_DAYS == 30
    assert settings.RESOLVED_INCIDENT_RETENTION_DAYS == 365
    assert settings.READ_NOTIFICATION_RETENTION_DAYS == 90

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            JWT_SECRET_KEY="test-only-placeholder",
            METRICS_RETENTION_DAYS=0,
        )


def test_retention_cutoffs_are_utc_and_use_configured_periods(monkeypatch):
    monkeypatch.setattr(config.settings, "METRICS_RETENTION_DAYS", 90)
    engine, sessions = _database()
    now = datetime(2026, 12, 22, 8, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))

    with sessions() as db:
        report = get_retention_dry_run(db, now=now)

    metrics = _category(report, "agent_metrics")
    assert report.generated_at == datetime(2026, 12, 22, 2, 30, tzinfo=timezone.utc)
    assert metrics.cutoff == datetime(2026, 9, 23, 2, 30, tzinfo=timezone.utc)
    engine.dispose()


def test_dry_run_counts_eligible_records_and_protects_active_data(monkeypatch):
    for key, value in {
        "METRICS_RETENTION_DAYS": 90,
        "PROCESS_SNAPSHOT_RETENTION_DAYS": 30,
        "ACTIVITY_LOG_RETENTION_DAYS": 180,
        "SESSION_HISTORY_RETENTION_DAYS": 180,
        "WEBSITE_CHECK_RETENTION_DAYS": 30,
        "RESOLVED_INCIDENT_RETENTION_DAYS": 365,
        "READ_NOTIFICATION_RETENTION_DAYS": 90,
    }.items():
        monkeypatch.setattr(config.settings, key, value)

    engine, sessions = _database()
    now = datetime(2026, 12, 22, tzinfo=timezone.utc)
    old = now - timedelta(days=500)

    with sessions() as db:
        owner, protected_agent = _add_owner_and_agent(db, "protected")
        _, historical_agent = _add_owner_and_agent(db, "historical")

        db.add_all([
            AgentMetric(agent_id=historical_agent.id, cpu_usage=1, memory_usage=1,
                        memory_total=2, memory_available=1, disk_usage=1,
                        disk_total=2, disk_free=1, uptime_seconds=1, recorded_at=old),
            ActivityLog(agent_id=historical_agent.id, event_type="old", message="old", created_at=old),
        ])

        live_session = AgentSession(
            name="Live", agent_type="process_monitor", owner_id=owner.id,
            agent_id=protected_agent.id, status="running", result={"last_snapshot_id": 1},
        )
        completed_session = AgentSession(
            name="Completed", agent_type="website_monitor", owner_id=owner.id,
            agent_id=historical_agent.id, status="stopped", completed_at=old,
        )
        db.add_all([live_session, completed_session])
        db.flush()

        protected_snapshot = AgentProcessSnapshot(
            snapshot_uid="cursor-snapshot", agent_id=protected_agent.id,
            process_count=1, recorded_at=old,
        )
        eligible_snapshot = AgentProcessSnapshot(
            snapshot_uid="historical-snapshot", agent_id=historical_agent.id,
            process_count=1, recorded_at=old,
        )
        db.add_all([protected_snapshot, eligible_snapshot])
        db.flush()
        assert protected_snapshot.id == 1
        db.add_all([
            AgentProcess(agent_id=protected_agent.id, snapshot_uid="cursor-snapshot",
                         pid=10, name="live", status="running", cpu_percent=0,
                         memory_rss=1, create_time=1, recorded_at=old),
            AgentProcess(agent_id=historical_agent.id, snapshot_uid="historical-snapshot",
                         pid=20, name="old", status="sleeping", cpu_percent=0,
                         memory_rss=1, create_time=1, recorded_at=old),
            AgentProcess(agent_id=historical_agent.id, snapshot_uid="missing-snapshot",
                         pid=21, name="orphan", status="sleeping", cpu_percent=0,
                         memory_rss=1, create_time=1, recorded_at=old),
            WebsiteMonitorCheck(session_id=completed_session.id, url="https://example.test",
                                is_available=True, checked_at=old),
            WebsiteMonitorIncident(session_id=completed_session.id, url="https://example.test",
                                   status="open", detected_at=old, last_failure_at=old),
            WebsiteMonitorIncident(session_id=completed_session.id, url="https://example.test",
                                   status="resolved", detected_at=old, last_failure_at=old,
                                   resolved_at=old),
            Notification(user_id=owner.id, event_type="old", title="Read", message="read",
                         is_read=True, read_at=old),
            Notification(user_id=owner.id, event_type="old", title="Unread", message="unread",
                         is_read=False),
        ])
        db.commit()

        report = get_retention_dry_run(db, now=now)

        assert _category(report, "agent_metrics").eligible_records == 1
        assert _category(report, "activity_logs").eligible_records == 1
        snapshots = _category(report, "process_snapshots")
        assert snapshots.eligible_records == 1
        assert snapshots.protected_records == 1
        assert snapshots.related_eligible_records == 1
        assert snapshots.related_protected_records == 1
        assert snapshots.orphan_records == 1
        assert _category(report, "completed_session_history").eligible_records == 1
        assert _category(report, "completed_session_history").protected_records == 1
        assert _category(report, "completed_session_history").informational_only is True
        assert _category(report, "completed_session_history").safe_for_deletion is False
        assert _category(report, "website_monitor_checks").eligible_records == 1
        incidents = _category(report, "resolved_incidents")
        assert incidents.eligible_records == 1
        assert incidents.protected_records == 1
        notifications = _category(report, "read_notifications")
        assert notifications.eligible_records == 1
        assert notifications.protected_records == 1

    engine.dispose()


def test_empty_database_returns_zero_counts_and_repeatable_results(monkeypatch):
    monkeypatch.setattr(config.settings, "METRICS_RETENTION_DAYS", 90)
    engine, sessions = _database()
    now = datetime(2026, 12, 22, tzinfo=timezone.utc)

    with sessions() as db:
        first = get_retention_dry_run(db, now=now)
        second = get_retention_dry_run(db, now=now)

    assert first == second
    assert all(item.eligible_records == 0 for item in first.categories)
    assert all(item.protected_records in (None, 0) for item in first.categories)
    assert all(item.related_eligible_records in (None, 0) for item in first.categories)
    engine.dispose()


@pytest.mark.parametrize("status", ["running", "paused"])
def test_missing_cursor_protects_all_agent_snapshots(status):
    engine, sessions = _database()
    old = datetime(2020, 1, 1, tzinfo=timezone.utc)
    now = datetime(2026, 12, 22, tzinfo=timezone.utc)

    with sessions() as db:
        owner, agent = _add_owner_and_agent(db, status)
        db.add(AgentSession(
            name="Active monitor", agent_type="process_monitor", owner_id=owner.id,
            agent_id=agent.id, status=status, result={},
        ))
        snapshots = [
            AgentProcessSnapshot(
                snapshot_uid=f"{status}-{index}", agent_id=agent.id,
                process_count=1, is_complete=index != 2, recorded_at=old,
            )
            for index in range(3)
        ]
        db.add_all(snapshots)
        db.flush()
        db.add_all([
            AgentProcess(
                agent_id=agent.id, snapshot_uid=snapshot.snapshot_uid,
                pid=index + 1, name=f"process-{index}", status="running",
                cpu_percent=0, memory_rss=1, create_time=1, recorded_at=old,
            )
            for index, snapshot in enumerate(snapshots)
        ])
        db.commit()

        report = get_retention_dry_run(db, now=now)

    category = _category(report, "process_snapshots")
    assert category.eligible_records == 0
    assert category.protected_records == 3
    assert category.related_eligible_records == 0
    assert category.related_protected_records == 3
    engine.dispose()


def test_cursor_protects_equal_timestamp_incomplete_and_later_snapshots():
    engine, sessions = _database()
    old = datetime(2020, 1, 1, tzinfo=timezone.utc)
    now = datetime(2026, 12, 22, tzinfo=timezone.utc)

    with sessions() as db:
        owner, agent = _add_owner_and_agent(db, "cursor")
        snapshots = [
            AgentProcessSnapshot(
                snapshot_uid=f"cursor-{index}", agent_id=agent.id,
                process_count=1, is_complete=index != 1, recorded_at=old,
            )
            for index in range(3)
        ]
        db.add_all(snapshots)
        db.flush()
        # All timestamps are equal. Snapshot IDs define cursor ordering.
        assert snapshots[0].recorded_at == snapshots[1].recorded_at == snapshots[2].recorded_at
        db.add_all([
            AgentSession(
                name="Cursor at incomplete snapshot", agent_type="process_monitor",
                owner_id=owner.id, agent_id=agent.id, status="running",
                result={"last_snapshot_id": snapshots[1].id},
            ),
            AgentSession(
                name="Cursor at later snapshot", agent_type="process_monitor",
                owner_id=owner.id, agent_id=agent.id, status="paused",
                result={"last_snapshot_id": snapshots[2].id},
            ),
        ])
        db.add_all([
            AgentProcess(
                agent_id=agent.id, snapshot_uid=snapshot.snapshot_uid,
                pid=index + 10, name=f"process-{index}", status="running",
                cpu_percent=0, memory_rss=1, create_time=1, recorded_at=old,
            )
            for index, snapshot in enumerate(snapshots)
        ])
        db.commit()

        report = get_retention_dry_run(db, now=now)

    category = _category(report, "process_snapshots")
    # Two sessions protect the union from the earliest cursor (ID 2) onward.
    assert category.eligible_records == 1
    assert category.protected_records == 2
    assert category.related_eligible_records == 1
    assert category.related_protected_records == 2
    engine.dispose()


def test_pending_commands_and_approvals_are_only_reported_as_protected():
    engine, sessions = _database()

    with sessions() as db:
        owner, agent = _add_owner_and_agent(db, "pending")
        db.add_all([
            AgentCommand(
                command_uid="pending-command", agent_id=agent.id,
                requested_by_user_id=owner.id, command_type="terminate",
                target_pid=10, target_create_time=1, target_process_name="test",
                status="pending",
            ),
            ApprovalRequest(
                approval_uid="pending-approval", requested_by_user_id=owner.id,
                agent_id=agent.id, action_type="process.terminate",
                action_payload={"pid": 10}, status="pending",
            ),
        ])
        db.commit()

        report = get_retention_dry_run(
            db, now=datetime(2026, 12, 22, tzinfo=timezone.utc)
        )

    commands = _category(report, "pending_commands")
    approvals = _category(report, "pending_approvals")
    assert commands.eligible_records == 0
    assert commands.protected_records == 1
    assert approvals.eligible_records == 0
    assert approvals.protected_records == 1
    engine.dispose()


def test_dry_run_does_not_insert_update_or_delete_records(monkeypatch):
    monkeypatch.setattr(config.settings, "PROCESS_SNAPSHOT_RETENTION_DAYS", 1)
    engine, sessions = _database()
    old = datetime(2020, 1, 1, tzinfo=timezone.utc)
    now = datetime(2026, 12, 22, tzinfo=timezone.utc)

    with sessions() as db:
        owner, agent = _add_owner_and_agent(db, "immutable")
        session = AgentSession(
            name="Completed monitor", agent_type="website_monitor", owner_id=owner.id,
            agent_id=agent.id, status="completed", completed_at=old,
        )
        snapshot = AgentProcessSnapshot(
            snapshot_uid="immutable-snapshot", agent_id=agent.id,
            process_count=1, recorded_at=old,
        )
        db.add_all([session, snapshot])
        db.flush()
        db.add_all([
            AgentMetric(agent_id=agent.id, cpu_usage=1, memory_usage=1, memory_total=2,
                        memory_available=1, disk_usage=1, disk_total=2, disk_free=1,
                        uptime_seconds=1, recorded_at=old),
            ActivityLog(agent_id=agent.id, event_type="before", message="before", created_at=old),
            WebsiteMonitorCheck(session_id=session.id, url="https://example.test",
                                is_available=True, checked_at=old),
            WebsiteMonitorIncident(session_id=session.id, url="https://example.test",
                                   status="resolved", detected_at=old, last_failure_at=old,
                                   resolved_at=old),
            Notification(user_id=owner.id, event_type="before", title="Before",
                         message="before", is_read=True, read_at=old),
        ])
        db.commit()
        before = _database_state(db)

        report = get_retention_dry_run(db, now=now)

        after = _database_state(db)

    assert report.categories
    assert after == before
    engine.dispose()


def test_cutoff_boundaries_use_strictly_older_comparison_for_every_timestamp_category(
    monkeypatch,
):
    retention_settings = {
        "METRICS_RETENTION_DAYS": 90,
        "PROCESS_SNAPSHOT_RETENTION_DAYS": 30,
        "ACTIVITY_LOG_RETENTION_DAYS": 180,
        "SESSION_HISTORY_RETENTION_DAYS": 180,
        "WEBSITE_CHECK_RETENTION_DAYS": 30,
        "RESOLVED_INCIDENT_RETENTION_DAYS": 365,
        "READ_NOTIFICATION_RETENTION_DAYS": 90,
    }
    for key, value in retention_settings.items():
        monkeypatch.setattr(config.settings, key, value)

    engine, sessions = _database()
    now = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
    epsilon = timedelta(microseconds=1)

    with sessions() as db:
        owner, agent = _add_owner_and_agent(db, "boundaries")
        completed_session = AgentSession(
            name="Boundary session", agent_type="website_monitor", owner_id=owner.id,
            agent_id=agent.id, status="completed", completed_at=now,
        )
        db.add(completed_session)
        db.flush()

        for kind, setting_name in (
            ("agent_metrics", "METRICS_RETENTION_DAYS"),
            ("process_snapshots", "PROCESS_SNAPSHOT_RETENTION_DAYS"),
            ("activity_logs", "ACTIVITY_LOG_RETENTION_DAYS"),
            ("completed_session_history", "SESSION_HISTORY_RETENTION_DAYS"),
            ("website_monitor_checks", "WEBSITE_CHECK_RETENTION_DAYS"),
            ("resolved_incidents", "RESOLVED_INCIDENT_RETENTION_DAYS"),
            ("read_notifications", "READ_NOTIFICATION_RETENTION_DAYS"),
        ):
            cutoff = now - timedelta(days=retention_settings[setting_name])
            times = (cutoff - epsilon, cutoff, cutoff + epsilon)
            if kind == "agent_metrics":
                db.add_all([
                    AgentMetric(agent_id=agent.id, cpu_usage=1, memory_usage=1,
                                memory_total=2, memory_available=1, disk_usage=1,
                                disk_total=2, disk_free=1, uptime_seconds=index,
                                recorded_at=timestamp)
                    for index, timestamp in enumerate(times)
                ])
            elif kind == "process_snapshots":
                db.add_all([
                    AgentProcessSnapshot(
                        snapshot_uid=f"boundary-snapshot-{index}", agent_id=agent.id,
                        process_count=0, recorded_at=timestamp,
                    )
                    for index, timestamp in enumerate(times)
                ])
            elif kind == "activity_logs":
                db.add_all([
                    ActivityLog(agent_id=agent.id, event_type=f"boundary-{index}",
                                message="boundary", created_at=timestamp)
                    for index, timestamp in enumerate(times)
                ])
            elif kind == "completed_session_history":
                db.add_all([
                    AgentSession(
                        name=f"Boundary session {index}", agent_type="website_monitor",
                        owner_id=owner.id, agent_id=agent.id, status="completed",
                        completed_at=timestamp,
                    )
                    for index, timestamp in enumerate(times)
                ])
            elif kind == "website_monitor_checks":
                db.add_all([
                    WebsiteMonitorCheck(
                        session_id=completed_session.id, url=f"https://example.test/{index}",
                        is_available=True, checked_at=timestamp,
                    )
                    for index, timestamp in enumerate(times)
                ])
            elif kind == "resolved_incidents":
                db.add_all([
                    WebsiteMonitorIncident(
                        session_id=completed_session.id, url=f"https://example.test/{index}",
                        status="resolved", detected_at=timestamp, last_failure_at=timestamp,
                        resolved_at=timestamp,
                    )
                    for index, timestamp in enumerate(times)
                ])
            elif kind == "read_notifications":
                db.add_all([
                    Notification(
                        user_id=owner.id, event_type=f"boundary-{index}",
                        title="Boundary", message="boundary", is_read=True,
                        read_at=timestamp,
                    )
                    for index, timestamp in enumerate(times)
                ])

        db.commit()
        report = get_retention_dry_run(db, now=now)

    settings_by_category = {
        "agent_metrics": "METRICS_RETENTION_DAYS",
        "process_snapshots": "PROCESS_SNAPSHOT_RETENTION_DAYS",
        "activity_logs": "ACTIVITY_LOG_RETENTION_DAYS",
        "completed_session_history": "SESSION_HISTORY_RETENTION_DAYS",
        "website_monitor_checks": "WEBSITE_CHECK_RETENTION_DAYS",
        "resolved_incidents": "RESOLVED_INCIDENT_RETENTION_DAYS",
        "read_notifications": "READ_NOTIFICATION_RETENTION_DAYS",
    }
    for category_name, setting_name in settings_by_category.items():
        category = _category(report, category_name)
        # Exactly at the cutoff and immediately after it are not eligible.
        assert category.eligible_records == 1, category_name
        assert category.cutoff == now - timedelta(days=retention_settings[setting_name])
    engine.dispose()


def test_null_completion_read_and_resolution_timestamps_are_not_eligible(monkeypatch):
    monkeypatch.setattr(config.settings, "SESSION_HISTORY_RETENTION_DAYS", 1)
    monkeypatch.setattr(config.settings, "RESOLVED_INCIDENT_RETENTION_DAYS", 1)
    monkeypatch.setattr(config.settings, "READ_NOTIFICATION_RETENTION_DAYS", 1)
    engine, sessions = _database()
    old = datetime(2020, 1, 1, tzinfo=timezone.utc)
    now = datetime(2026, 12, 23, tzinfo=timezone.utc)

    with sessions() as db:
        owner, agent = _add_owner_and_agent(db, "missing-time")
        no_completion = AgentSession(
            name="No completion time", agent_type="website_monitor", owner_id=owner.id,
            agent_id=agent.id, status="completed", completed_at=None,
        )
        db.add(no_completion)
        db.flush()
        db.add_all([
            WebsiteMonitorIncident(
                session_id=no_completion.id, url="https://example.test/no-resolution",
                status="resolved", detected_at=old, last_failure_at=old, resolved_at=None,
            ),
            Notification(
                user_id=owner.id, event_type="read-without-time", title="No read time",
                message="read flag without timestamp", is_read=True, read_at=None,
            ),
            Notification(
                user_id=owner.id, event_type="unread-with-time", title="Unread",
                message="unread with timestamp", is_read=False, read_at=old,
            ),
        ])
        db.commit()

        report = get_retention_dry_run(db, now=now)

    assert _category(report, "completed_session_history").eligible_records == 0
    assert _category(report, "resolved_incidents").eligible_records == 0
    notifications = _category(report, "read_notifications")
    assert notifications.eligible_records == 0
    assert notifications.protected_records == 1
    engine.dispose()


def test_unexpected_and_case_variant_statuses_do_not_match_retention_filters():
    engine, sessions = _database()
    old = datetime(2020, 1, 1, tzinfo=timezone.utc)
    now = datetime(2026, 12, 23, tzinfo=timezone.utc)

    with sessions() as db:
        owner, agent = _add_owner_and_agent(db, "status-variants")
        unusual_session = AgentSession(
            name="Unknown session status", agent_type="website_monitor", owner_id=owner.id,
            agent_id=agent.id, status="Completed", completed_at=old,
        )
        db.add_all([
            unusual_session,
            AgentSession(
                name="Unexpected session status", agent_type="website_monitor", owner_id=owner.id,
                agent_id=agent.id, status="archived", completed_at=old,
            ),
        ])
        db.flush()
        db.add_all([
            WebsiteMonitorIncident(
                session_id=unusual_session.id, url="https://example.test/case", status="Resolved",
                detected_at=old, last_failure_at=old, resolved_at=old,
            ),
            AgentCommand(
                command_uid="case-command", agent_id=agent.id, requested_by_user_id=owner.id,
                command_type="terminate", target_pid=10, target_create_time=1,
                target_process_name="test", status="Pending",
            ),
            AgentCommand(
                command_uid="unknown-command", agent_id=agent.id, requested_by_user_id=owner.id,
                command_type="terminate", target_pid=11, target_create_time=1,
                target_process_name="test", status="queued",
            ),
            AgentCommand(
                command_uid="exact-pending-command", agent_id=agent.id,
                requested_by_user_id=owner.id, command_type="terminate", target_pid=12,
                target_create_time=1, target_process_name="test", status="pending",
            ),
            ApprovalRequest(
                approval_uid="case-approval", requested_by_user_id=owner.id,
                agent_id=agent.id, action_type="process.terminate", action_payload={},
                status="Pending",
            ),
            ApprovalRequest(
                approval_uid="unknown-approval", requested_by_user_id=owner.id,
                agent_id=agent.id, action_type="process.terminate", action_payload={},
                status="reviewing",
            ),
            ApprovalRequest(
                approval_uid="exact-pending-approval", requested_by_user_id=owner.id,
                agent_id=agent.id, action_type="process.terminate", action_payload={},
                status="pending",
            ),
            Notification(
                user_id=owner.id, event_type="unread-old", title="Unread", message="unread",
                is_read=False, read_at=old,
            ),
        ])
        db.commit()

        report = get_retention_dry_run(db, now=now)

    assert _category(report, "completed_session_history").eligible_records == 0
    assert _category(report, "resolved_incidents").eligible_records == 0
    assert _category(report, "pending_commands").eligible_records == 0
    assert _category(report, "pending_commands").protected_records == 1
    assert _category(report, "pending_approvals").eligible_records == 0
    assert _category(report, "pending_approvals").protected_records == 1
    assert _category(report, "read_notifications").eligible_records == 0
    assert _category(report, "read_notifications").protected_records == 1
    engine.dispose()
