
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models.agent_process import AgentProcess
from app.models.agent_process_snapshot import AgentProcessSnapshot
from app.schemas.agent_process import AgentProcessSnapshotCreate


def get_latest_process_snapshot_record(
    db: Session,
    agent_id: int,
) -> AgentProcessSnapshot | None:
    """Retrieve metadata for the latest process snapshot."""

    return (
        db.query(AgentProcessSnapshot)
        .filter(AgentProcessSnapshot.agent_id == agent_id)
        .order_by(
            AgentProcessSnapshot.recorded_at.desc(),
            AgentProcessSnapshot.id.desc(),
        )
        .first()
    )


def get_process_snapshots_after(
    db: Session,
    agent_id: int,
    last_snapshot_id: int,
) -> list[AgentProcessSnapshot]:
    """Retrieve all snapshots created after the last processed snapshot."""

    return (
        db.query(AgentProcessSnapshot)
        .filter(
            AgentProcessSnapshot.agent_id == agent_id,
            AgentProcessSnapshot.id > last_snapshot_id,
        )
        .order_by(AgentProcessSnapshot.id.asc())
        .all()
    )


def get_process_snapshot_record_by_uid(
    db: Session,
    agent_id: int,
    snapshot_uid: str,
) -> AgentProcessSnapshot | None:
    """Retrieve snapshot metadata belonging to a specific agent."""

    return (
        db.query(AgentProcessSnapshot)
        .filter(
            AgentProcessSnapshot.agent_id == agent_id,
            AgentProcessSnapshot.snapshot_uid == snapshot_uid,
        )
        .first()
    )

def store_process_snapshot(
    db: Session,
    agent_id: int,
    snapshot: AgentProcessSnapshotCreate,
) -> tuple[str, int]:
    """Store one process snapshot, including snapshots with zero processes."""

    snapshot_uid = str(uuid4())

    process_records = [
        AgentProcess(
            agent_id=agent_id,
            snapshot_uid=snapshot_uid,
            pid=process.pid,
            name=process.name,
            status=process.status,
            cpu_percent=process.cpu_percent,
            memory_rss=process.memory_rss,
            create_time=process.create_time,
            health_status=process.health_status,
            health_reasons=process.health_reasons,
        )
        for process in snapshot.processes
    ]

    snapshot_record = AgentProcessSnapshot(
        snapshot_uid=snapshot_uid,
        agent_id=agent_id,
        process_count=len(process_records),
        is_complete=snapshot.is_complete,
    )

    db.add(snapshot_record)

    if process_records:
        db.add_all(process_records)

    db.commit()

    return snapshot_uid, len(process_records)


def get_latest_process_snapshot(
    db: Session,
    agent_id: int,
) -> list[AgentProcess] | None:
    """Retrieve the latest process snapshot, including an empty snapshot."""

    latest_snapshot = (
        db.query(AgentProcessSnapshot)
        .filter(AgentProcessSnapshot.agent_id == agent_id)
        .order_by(
            AgentProcessSnapshot.recorded_at.desc(),
            AgentProcessSnapshot.id.desc(),
        )
        .first()
    )

    if latest_snapshot is None:
        return None

    return get_process_snapshot_by_uid(
        db=db,
        agent_id=agent_id,
        snapshot_uid=latest_snapshot.snapshot_uid,
    )


def get_process_snapshot_history(
    db: Session,
    agent_id: int,
    limit: int = 100,
) -> list[dict]:
    """Retrieve snapshot summaries, including snapshots with zero processes."""

    snapshots = (
        db.query(AgentProcessSnapshot)
        .filter(AgentProcessSnapshot.agent_id == agent_id)
        .order_by(
            AgentProcessSnapshot.recorded_at.desc(),
            AgentProcessSnapshot.id.desc(),
        )
        .limit(limit)
        .all()
    )

    return [
        {
            "snapshot_uid": snapshot.snapshot_uid,
            "recorded_at": snapshot.recorded_at,
            "process_count": snapshot.process_count,
            "is_complete": snapshot.is_complete,
        }
        for snapshot in snapshots
    ]


def get_process_snapshot_by_uid(
    db: Session,
    agent_id: int,
    snapshot_uid: str,
) -> list[AgentProcess] | None:
    """Retrieve a snapshot; return [] when it exists but contains no processes."""

    snapshot_record = (
        db.query(AgentProcessSnapshot)
        .filter(
            AgentProcessSnapshot.agent_id == agent_id,
            AgentProcessSnapshot.snapshot_uid == snapshot_uid,
        )
        .first()
    )

    if snapshot_record is None:
        return None

    return (
        db.query(AgentProcess)
        .filter(
            AgentProcess.agent_id == agent_id,
            AgentProcess.snapshot_uid == snapshot_uid,
        )
        .order_by(AgentProcess.pid.asc())
        .all()
    )


def compare_process_snapshots(
    db: Session,
    agent_id: int,
    first_snapshot_uid: str,
    second_snapshot_uid: str,
) -> dict | None:
    """Compare two snapshots, including comparisons involving empty snapshots."""

    first_snapshot_record = (
        db.query(AgentProcessSnapshot)
        .filter(
            AgentProcessSnapshot.agent_id == agent_id,
            AgentProcessSnapshot.snapshot_uid == first_snapshot_uid,
        )
        .first()
    )

    second_snapshot_record = (
        db.query(AgentProcessSnapshot)
        .filter(
            AgentProcessSnapshot.agent_id == agent_id,
            AgentProcessSnapshot.snapshot_uid == second_snapshot_uid,
        )
        .first()
    )

    if first_snapshot_record is None or second_snapshot_record is None:
        return None

    first_snapshot = get_process_snapshot_by_uid(
        db=db,
        agent_id=agent_id,
        snapshot_uid=first_snapshot_uid,
    ) or []

    second_snapshot = get_process_snapshot_by_uid(
        db=db,
        agent_id=agent_id,
        snapshot_uid=second_snapshot_uid,
    ) or []

    first_by_identity = {
        (process.pid, process.create_time): process
        for process in first_snapshot
    }

    second_by_identity = {
        (process.pid, process.create_time): process
        for process in second_snapshot
    }

    added_processes = (
        [
            process
            for identity, process in second_by_identity.items()
            if identity not in first_by_identity
        ]
        if first_snapshot_record.is_complete
        else []
    )

    removed_processes = (
        [
            process
            for identity, process in first_by_identity.items()
            if identity not in second_by_identity
        ]
        if second_snapshot_record.is_complete
        else []
    )

    changed_processes = []
    unchanged_processes = []

    for identity, current in second_by_identity.items():
        previous = first_by_identity.get(identity)

        if previous is None:
            continue

        cpu_delta = current.cpu_percent - previous.cpu_percent
        memory_delta = current.memory_rss - previous.memory_rss
        status_changed = current.status != previous.status

        comparison = {
            "previous": previous,
            "current": current,
            "cpu_percent_delta": cpu_delta,
            "memory_rss_delta": memory_delta,
            "status_changed": status_changed,
        }

        if cpu_delta != 0 or memory_delta != 0 or status_changed:
            changed_processes.append(comparison)
        else:
            unchanged_processes.append(comparison)

    return {
        "first_snapshot_uid": first_snapshot_uid,
        "second_snapshot_uid": second_snapshot_uid,
        "first_recorded_at": first_snapshot_record.recorded_at,
        "second_recorded_at": second_snapshot_record.recorded_at,
        "first_is_complete": first_snapshot_record.is_complete,
        "second_is_complete": second_snapshot_record.is_complete,
        "added_processes": added_processes,
        "removed_processes": removed_processes,
        "changed_processes": changed_processes,
        "unchanged_processes": unchanged_processes,
    }
