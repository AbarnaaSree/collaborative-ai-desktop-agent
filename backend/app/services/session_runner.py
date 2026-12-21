
import asyncio
import time
from datetime import datetime, timezone
from threading import Event, Thread

from app.services.session_execution_coordinator import (
    renew_lease,
    release_session,
)

from sqlalchemy import inspect, update

from app.core.database import SessionLocal
from app.models import (
    AgentSession,
    WebsiteMonitorCheck,
    ProcessMonitorEvent,
    AgentProcess,
    AgentProcessSnapshot,
    WebsiteMonitorIncident,
)
from app.services.website_monitor_service import check_website
from app.services.agent_process_service import (
    get_latest_process_snapshot_record,
    get_process_snapshots_after,
    get_process_snapshot_by_uid,
)
from app.models.session_log import SessionLog

def _start_lease_heartbeat(
    session_uid: str,
    worker_id: str,
    execution_token: str,
) -> tuple[Event, Event, Thread]:
    """Renew the execution lease in the background."""

    heartbeat_stop_event = Event()
    lease_lost_event = Event()

    def heartbeat() -> None:
        while not heartbeat_stop_event.wait(10):
            db = SessionLocal()

            try:
                renewed = renew_lease(
                    db,
                    session_uid,
                    worker_id,
                    execution_token,
                )

                if not renewed:
                    lease_lost_event.set()
                    return

            except Exception:
                lease_lost_event.set()
                return

            finally:
                db.close()

    thread = Thread(
        target=heartbeat,
        name=f"session-lease-{session_uid}",
        daemon=True,
    )
    thread.start()

    return heartbeat_stop_event, lease_lost_event, thread

def get_monitor_interval(task_config: dict) -> int:
    """Return a validated website-monitor interval in seconds."""

    interval = task_config.get("interval_seconds", 60)

    if isinstance(interval, bool) or not isinstance(interval, int):
        raise ValueError("interval_seconds must be an integer")

    if not 5 <= interval <= 3600:
        raise ValueError(
            "interval_seconds must be between 5 and 3600"
        )

    return interval


def get_process_monitor_interval(task_config: dict) -> int:
    """Return a validated process-monitor interval in seconds."""

    interval = task_config.get("interval_seconds", 10)

    if isinstance(interval, bool) or not isinstance(interval, int):
        raise ValueError("interval_seconds must be an integer")

    if not 5 <= interval <= 3600:
        raise ValueError(
            "interval_seconds must be between 5 and 3600"
        )

    return interval


def compare_process_data(
    previous_processes: list[AgentProcess],
    current_processes: list[AgentProcess],
    task_config: dict,
    previous_snapshot_complete: bool = True,
    current_snapshot_complete: bool = True,
) -> list[dict]:
    """Detect process starts, terminations and monitored changes."""

    previous_by_identity = {
        (process.pid, process.create_time): process
        for process in previous_processes
    }

    current_by_identity = {
        (process.pid, process.create_time): process
        for process in current_processes
    }

    events = []

    def serialize_process(process: AgentProcess) -> dict:
        return {
            "pid": process.pid,
            "name": process.name,
            "status": process.status,
            "cpu_percent": process.cpu_percent,
            "memory_rss": process.memory_rss,
            "health_status": process.health_status,
            "health_reasons": process.health_reasons or [],
        }

    # Detect newly started processes.
    if previous_snapshot_complete and task_config.get("track_new_processes", True):
        for identity, current in current_by_identity.items():
            if identity not in previous_by_identity:
                events.append({
                    "event_type": "process_started",
                    "pid": current.pid,
                    "process_name": current.name,
                    "process_create_time": current.create_time,
                    "previous_data": None,
                    "current_data": serialize_process(current),
                })

    # Detect terminated processes.
    if current_snapshot_complete and task_config.get("track_terminated_processes", True):
        for identity, previous in previous_by_identity.items():
            if identity not in current_by_identity:
                events.append({
                    "event_type": "process_terminated",
                    "pid": previous.pid,
                    "process_name": previous.name,
                    "process_create_time": previous.create_time,
                    "previous_data": serialize_process(previous),
                    "current_data": None,
                })

    # Detect changes in processes present in both snapshots.
    for identity, current in current_by_identity.items():
        previous = previous_by_identity.get(identity)

        if previous is None:
            continue

        changes = {}

        if task_config.get("monitor_cpu", True):
            if current.cpu_percent != previous.cpu_percent:
                changes["cpu_percent"] = {
                    "previous": previous.cpu_percent,
                    "current": current.cpu_percent,
                }

        if task_config.get("monitor_memory", True):
            if current.memory_rss != previous.memory_rss:
                changes["memory_rss"] = {
                    "previous": previous.memory_rss,
                    "current": current.memory_rss,
                }

        if task_config.get("monitor_health", True):
            if current.health_status != previous.health_status:
                changes["health_status"] = {
                    "previous": previous.health_status,
                    "current": current.health_status,
                }

            if (current.health_reasons or []) != (
                previous.health_reasons or []
            ):
                changes["health_reasons"] = {
                    "previous": previous.health_reasons or [],
                    "current": current.health_reasons or [],
                }

            if current.status != previous.status:
                changes["status"] = {
                    "previous": previous.status,
                    "current": current.status,
                }

        if changes:
            events.append({
                "event_type": "process_changed",
                "pid": current.pid,
                "process_name": current.name,
                "process_create_time": current.create_time,
                "previous_data": serialize_process(previous),
                "current_data": {
                    **serialize_process(current),
                    "changes": changes,
                },
            })

    return events


def save_process_monitor_events(
    session_uid: str,
    snapshot_record: AgentProcessSnapshot,
    previous_processes: list[AgentProcess],
    current_processes: list[AgentProcess],
    task_config: dict,
    worker_id: str | None = None,
    execution_token: str | None = None,
    previous_snapshot_complete: bool = True,
) -> bool:
    """Compare snapshots, persist events and advance the session cursor."""

    db = SessionLocal()

    try:
        session = (
            db.query(AgentSession)
            .populate_existing()
            .filter(AgentSession.session_uid == session_uid)
            .first()
        )

        if session is None or session.status != "running":
            return False
        if not _fence_session_write(
            db,
            session_uid,
            worker_id,
            execution_token,
        ):
            db.rollback()
            return False

        events = compare_process_data(
            previous_processes,
            current_processes,
            task_config,
            previous_snapshot_complete=previous_snapshot_complete,
            current_snapshot_complete=snapshot_record.is_complete,
        )

        for event in events:
            db.add(
                ProcessMonitorEvent(
                    session_id=session.id,
                    **event,
                )
            )

        result = dict(session.result or {})
        event_counts = dict(result.get("event_counts", {}))

        for event in events:
            event_type = event["event_type"]
            event_counts[event_type] = (
                event_counts.get(event_type, 0) + 1
            )

        result.update({
            "last_snapshot_id": snapshot_record.id,
            "last_snapshot_uid": snapshot_record.snapshot_uid,
            "latest_snapshot_complete": snapshot_record.is_complete,
            "latest_snapshot_at": (
                snapshot_record.recorded_at.isoformat()
                if snapshot_record.recorded_at
                else None
            ),
            "current_process_count": len(current_processes),
            "total_snapshots": result.get("total_snapshots", 0) + 1,
            "total_events": result.get("total_events", 0) + len(events),
            "event_counts": event_counts,
        })

        session.result = result
        session.last_activity_at = datetime.now(timezone.utc)

        db.commit()
        return True

    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def establish_process_monitor_baseline(
    session_uid: str,
    snapshot_record: AgentProcessSnapshot,
    worker_id: str | None = None,
    execution_token: str | None = None,
) -> bool:
    """Save the initial snapshot without generating process events."""

    db = SessionLocal()

    try:
        session = (
            db.query(AgentSession)
            .populate_existing()
            .filter(AgentSession.session_uid == session_uid)
            .first()
        )

        if session is None or session.status != "running":
            return False
        if not _fence_session_write(
            db,
            session_uid,
            worker_id,
            execution_token,
        ):
            db.rollback()
            return False

        result = dict(session.result or {})

        # Another worker may already have established the baseline.
        if result.get("last_snapshot_id") is not None:
            return True

        processes = get_process_snapshot_by_uid(
            db=db,
            agent_id=session.agent_id,
            snapshot_uid=snapshot_record.snapshot_uid,
        ) or []

        result.update({
            "last_snapshot_id": snapshot_record.id,
            "last_snapshot_uid": snapshot_record.snapshot_uid,
            "baseline_snapshot_uid": snapshot_record.snapshot_uid,
            "latest_snapshot_complete": snapshot_record.is_complete,
            "baseline_pending": False,
            "latest_snapshot_at": (
                snapshot_record.recorded_at.isoformat()
                if snapshot_record.recorded_at
                else None
            ),
            "current_process_count": len(processes),
            "total_snapshots": 0,
            "total_events": 0,
            "event_counts": {},
        })

        session.result = result
        session.last_activity_at = datetime.now(timezone.utc)

        db.commit()
        return True

    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def execute_process_monitor_poll(
    session_uid: str,
    worker_id: str | None = None,
    execution_token: str | None = None,
) -> bool:
    """Process all new snapshots for one process-monitoring session."""

    db = SessionLocal()

    try:
        session = (
            db.query(AgentSession)
            .filter(AgentSession.session_uid == session_uid)
            .first()
        )

        if session is None or session.status != "running":
            return False

        if session.agent_id is None:
            raise ValueError("Process monitoring requires a desktop agent")

        agent_id = session.agent_id
        result = dict(session.result or {})
        last_snapshot_id = result.get("last_snapshot_id")
        last_snapshot_uid = result.get("last_snapshot_uid")

        # Establish the initial baseline if one does not exist.
        if last_snapshot_id is None:
            latest_snapshot = get_latest_process_snapshot_record(
                db,
                agent_id,
            )

            if latest_snapshot is None:
                return True

            baseline = latest_snapshot
            previous_snapshot_complete = None

        else:
            baseline = None

            previous_snapshot = (
                db.query(AgentProcessSnapshot)
                .filter(AgentProcessSnapshot.id == last_snapshot_id)
                .first()
            )

            if previous_snapshot is None:
                raise ValueError("Previously processed snapshot was not found")

            last_snapshot_uid = (
                last_snapshot_uid or previous_snapshot.snapshot_uid
            )

            previous_processes = get_process_snapshot_by_uid(
                db,
                agent_id,
                last_snapshot_uid,
            )

            if previous_processes is None:
                raise ValueError("Previous process snapshot was not found")

            new_snapshots = get_process_snapshots_after(
                db,
                agent_id,
                last_snapshot_id,
            )

            snapshot_batches = []
            previous_snapshot_complete = previous_snapshot.is_complete

            for snapshot in new_snapshots:
                current_processes = get_process_snapshot_by_uid(
                    db,
                    agent_id,
                    snapshot.snapshot_uid,
                )

                if current_processes is None:
                    raise ValueError(
                        f"Process data missing for snapshot {snapshot.snapshot_uid}"
                    )

                snapshot_batches.append(
                    (
                        snapshot,
                        previous_processes,
                        current_processes,
                        previous_snapshot_complete,
                    )
                )

                previous_processes = current_processes
                previous_snapshot_complete = snapshot.is_complete
                previous_snapshot = snapshot

    finally:
        db.close()

    if baseline is not None:
        return establish_process_monitor_baseline(
            session_uid,
            baseline,
            worker_id,
            execution_token,
        )

    # Process every new snapshot in ascending ID order.
    for (
        snapshot,
        previous_processes,
        current_processes,
        previous_snapshot_complete,
    ) in snapshot_batches:
        if not save_process_monitor_events(
            session_uid=session_uid,
            snapshot_record=snapshot,
            previous_processes=previous_processes,
            current_processes=current_processes,
            task_config=result.get("task_config", {}),
            worker_id=worker_id,
            execution_token=execution_token,
            previous_snapshot_complete=previous_snapshot_complete,
        ):
            return False

    return True

def get_session_status(session_uid: str) -> str | None:
    """Read the current session status using a short-lived DB session."""

    db = SessionLocal()

    try:
        session = (
            db.query(AgentSession)
            .filter(AgentSession.session_uid == session_uid)
            .first()
        )

        return session.status if session else None
    finally:
        db.close()


def execute_website_monitor_check(
    session_uid: str,
    url: str,
    worker_id: str | None = None,
    execution_token: str | None = None,
) -> bool:
    """Perform one check and save history and incident lifecycle."""

    result = asyncio.run(check_website(url))
    checked_at = result["checked_at"]

    if isinstance(checked_at, str):
        checked_at = datetime.fromisoformat(checked_at)

    result["checked_at"] = checked_at.isoformat()

    db = SessionLocal()

    try:
        session = (
            db.query(AgentSession)
            .populate_existing()
            .filter(AgentSession.session_uid == session_uid)
            .first()
        )

        if session is None or session.status != "running":
            return False
        if not _fence_session_write(
            db,
            session_uid,
            worker_id,
            execution_token,
        ):
            db.rollback()
            return False

        history = WebsiteMonitorCheck(
            session_id=session.id,
            url=result["url"],
            is_available=result["is_available"],
            status_code=result["status_code"],
            response_time_ms=result["response_time_ms"],
            error_message=result["error_message"],
            checked_at=checked_at,
        )

        incident = (
            db.query(WebsiteMonitorIncident)
            .filter(
                WebsiteMonitorIncident.session_id == session.id,
                WebsiteMonitorIncident.status == "open",
            )
            .order_by(WebsiteMonitorIncident.detected_at.desc())
            .first()
        )

        if result["is_available"]:
            if incident is not None:
                incident.status = "resolved"
                incident.resolved_at = checked_at
        else:
            if incident is None:
                incident = WebsiteMonitorIncident(
                    session_id=session.id,
                    url=result["url"],
                    status="open",
                    detected_at=checked_at,
                    last_failure_at=checked_at,
                    failure_count=1,
                )
                db.add(incident)
            else:
                incident.last_failure_at = checked_at
                incident.failure_count += 1

        session.result = result
        session.last_activity_at = datetime.now(timezone.utc)

        db.add(history)
        db.commit()

        return True
    finally:
        db.close()


def mark_session_failed(
    session_uid: str,
    error_message: str,
    worker_id: str | None = None,
    execution_token: str | None = None,
) -> None:
    """Mark a running session as failed."""

    db = SessionLocal()

    try:
        session = (
            db.query(AgentSession)
            .populate_existing()
            .filter(AgentSession.session_uid == session_uid)
            .first()
        )

        if session is None or session.status != "running":
            return
        if not _fence_session_write(
            db,
            session_uid,
            worker_id,
            execution_token,
        ):
            db.rollback()
            return

        now = datetime.now(timezone.utc)

        session.status = "failed"
        session.result = {
            "error_message": error_message,
            "checked_at": now.isoformat(),
        }
        session.completed_at = now
        session.last_activity_at = now

        db.add(
            SessionLog(
                session_id=session.id,
                event_type="failed",
                message=f"Session execution failed: {error_message}",
                details={"error": error_message},
            )
        )

        db.commit()
    finally:
        db.close()

def get_session_status_safely(
    session_uid: str,
    worker_id: str | None = None,
    execution_token: str | None = None,
) -> str | None:
    """Read session status and mark the session failed safely."""
    try:
        return get_session_status(session_uid)
    except Exception as error:
        if worker_id is not None and execution_token is not None:
            mark_session_failed(
                session_uid,
                str(error),
                worker_id,
                execution_token,
            )
        else:
            mark_session_failed(session_uid, str(error))

        return None


def execute_process_monitor_session(
    session_uid: str,
    stop_event: Event | None = None,
    worker_id: str | None = None,
    execution_token: str | None = None,
    lease_lost_event: Event | None = None,
) -> None:
    """Continuously monitor process snapshots for a session."""

    db = SessionLocal()

    try:
        session = (
            db.query(AgentSession)
            .filter(AgentSession.session_uid == session_uid)
            .first()
        )

        if session is None or session.status != "running":
            return

        if session.agent_id is None:
            mark_session_failed(
                session_uid,
                "Process monitoring requires a desktop agent",
                worker_id,
                execution_token,
            )
            return

        try:
            interval = get_process_monitor_interval(
                session.task_config or {}
            )
        except ValueError as error:
            mark_session_failed(
                session_uid,
                str(error),
                worker_id,
                execution_token,
            )
            return

    finally:
        db.close()
    if lease_lost_event is not None and lease_lost_event.is_set():
        return

    while True:
        if stop_event is not None and stop_event.is_set():
            return

        session_status = get_session_status_safely(
                            session_uid,
                            worker_id,
                            execution_token,
                        )

        if session_status is None:
            return

        if session_status in {"stopped", "completed", "failed"}:
            return

        if session_status == "paused":
            time.sleep(1)
            continue

        try:
            if worker_id is not None and execution_token is not None:
                poll_success = execute_process_monitor_poll(
                    session_uid,
                    worker_id,
                    execution_token,
                )
            else:
                poll_success = execute_process_monitor_poll(session_uid)

            if not poll_success:
                return
        except Exception as error:
            mark_session_failed(
                session_uid,
                str(error),
                worker_id,
                execution_token,
            )
            return

        wait_started = time.monotonic()

        while time.monotonic() - wait_started < interval:
            if stop_event is not None and stop_event.is_set():
                return

            session_status = get_session_status_safely(
                                session_uid,
                                worker_id,
                                execution_token,
                            )

            if session_status is None:
                return

            if session_status in {"stopped", "completed", "failed"}:
                return

            if session_status == "paused":
                break

            time.sleep(1)


def _execute_session_body(
    session_uid: str,
    stop_event: Event | None = None,
    worker_id: str | None = None,
    execution_token: str | None = None,
    lease_lost_event: Event | None = None,
) -> None:
    """Execute a monitoring session with lease ownership protection."""

    def fail_session(error_message: str) -> None:
        if worker_id is not None and execution_token is not None:
            mark_session_failed(
                session_uid,
                error_message,
                worker_id,
                execution_token,
            )
        else:
            mark_session_failed(session_uid, error_message)

    def should_stop() -> bool:
        return (
            (stop_event is not None and stop_event.is_set())
            or (
                lease_lost_event is not None
                and lease_lost_event.is_set()
            )
        )

    db = SessionLocal()

    try:
        session = (
            db.query(AgentSession)
            .filter(AgentSession.session_uid == session_uid)
            .first()
        )

        if session is None or session.status != "running":
            return

        agent_type = session.agent_type

        if agent_type == "process_monitor":
            if session.agent_id is None:
                fail_session(
                    "Process monitoring requires a desktop agent"
                )
                return

        elif agent_type == "website_monitor":
            url = session.task_config.get("url")

            if not isinstance(url, str) or not url.strip():
                fail_session(
                    "Session task_config must contain a URL"
                )
                return

            try:
                interval = get_monitor_interval(session.task_config)
            except ValueError as error:
                fail_session(str(error))
                return

        else:
            fail_session(
                f"Unsupported agent type: {agent_type}"
            )
            return

    finally:
        db.close()

    if should_stop():
        return

    if agent_type == "process_monitor":
        execute_process_monitor_session(
            session_uid,
            stop_event,
            worker_id,
            execution_token,
            lease_lost_event,
        )
        return

    while True:
        if should_stop():
            return

        status = get_session_status_safely(
            session_uid,
            worker_id,
            execution_token,
        )

        if status is None:
            return

        if status in {"stopped", "completed", "failed"}:
            return

        if status == "paused":
            time.sleep(1)
            continue

        try:
            if worker_id is not None and execution_token is not None:
                check_success = execute_website_monitor_check(
                    session_uid,
                    url,
                    worker_id,
                    execution_token,
                )
            else:
                check_success = execute_website_monitor_check(
                    session_uid,
                    url,
                )

            if not check_success:
                return

        except ValueError as error:
            fail_session(str(error))
            return

        except Exception as error:
            fail_session(str(error))
            return

        wait_started = time.monotonic()

        while time.monotonic() - wait_started < interval:
            if should_stop():
                return

            status = get_session_status_safely(
                session_uid,
                worker_id,
                execution_token,
    )

            if status is None:
                return

            if status in {"stopped", "completed", "failed"}:
                return

            if status == "paused":
                break

            time.sleep(1)


def execute_session(
    session_uid: str,
    stop_event: Event | None = None,
    worker_id: str | None = None,
    execution_token: str | None = None,
) -> None:
    """
    Manage the execution lifecycle, heartbeat and lease release.
    """

    # Preserve backward compatibility for direct calls and tests.
    if worker_id is None or execution_token is None:
        _execute_session_body(
            session_uid,
            stop_event,
        )
        return

    heartbeat_stop_event = None
    lease_lost_event = None
    heartbeat_thread = None

    try:
        (
            heartbeat_stop_event,
            lease_lost_event,
            heartbeat_thread,
        ) = _start_lease_heartbeat(
            session_uid,
            worker_id,
            execution_token,
        )

        _execute_session_body(
            session_uid,
            stop_event,
            worker_id,
            execution_token,
            lease_lost_event,
        )

    finally:
        # Stop and join the heartbeat before releasing ownership.
        if heartbeat_stop_event is not None:
            heartbeat_stop_event.set()

        if heartbeat_thread is not None:
            heartbeat_thread.join(timeout=5)

        # Release only this worker's lease.
        db = SessionLocal()

        try:
            release_session(
                db,
                session_uid,
                worker_id,
                execution_token,
            )
        finally:
            db.close()


def get_running_monitor_sessions() -> list[str]:
    """Return UIDs of running monitoring sessions."""

    db = SessionLocal()

    try:
        if not inspect(db.get_bind()).has_table("agent_sessions"):
            return []

        sessions = (
            db.query(AgentSession.session_uid)
            .filter(
                AgentSession.status == "running",
                AgentSession.agent_type.in_([
                    "website_monitor",
                    "process_monitor",
                ]),
            )
            .all()
        )

        return [session_uid for (session_uid,) in sessions]

    finally:
        db.close()

def _fence_session_write(
    db,
    session_uid: str,
    worker_id: str | None,
    execution_token: str | None,
) -> bool:
    """
    Atomically verify execution ownership before writing session data.

    The conditional UPDATE and subsequent data writes must be committed
    in the same transaction.
    """

    # Preserve compatibility with existing direct test/helper calls.
    if worker_id is None or execution_token is None:
        return True

    now = datetime.now(timezone.utc)

    statement = (
        update(AgentSession)
        .where(
            AgentSession.session_uid == session_uid,
            AgentSession.status == "running",
            AgentSession.execution_worker_id == worker_id,
            AgentSession.execution_token == execution_token,
            AgentSession.execution_lease_expires_at > now,
        )
        .values(last_activity_at=now)
        .execution_options(synchronize_session=False)
    )

    result = db.execute(statement)

    return result.rowcount == 1
