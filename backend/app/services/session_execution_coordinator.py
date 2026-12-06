
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import and_, or_, update
from sqlalchemy.orm import Session

from app.models import AgentSession


LEASE_DURATION_SECONDS = 30


def claim_session(
    db: Session,
    session_uid: str,
    worker_id: str,
) -> str | None:
    """
    Atomically claim a running session.

    Returns the execution token if the claim succeeds.
    Returns None if another worker already owns a valid lease.
    """

    now = datetime.now(timezone.utc)
    token = str(uuid4())
    lease_expiry = now + timedelta(
        seconds=LEASE_DURATION_SECONDS
    )

    statement = (
        update(AgentSession)
        .where(
            AgentSession.session_uid == session_uid,
            AgentSession.status == "running",
            or_(
                AgentSession.execution_token.is_(None),
                AgentSession.execution_lease_expires_at.is_(None),
                AgentSession.execution_lease_expires_at <= now,
            ),
        )
        .values(
            execution_token=token,
            execution_worker_id=worker_id,
            execution_lease_expires_at=lease_expiry,
        )
        .execution_options(synchronize_session=False)
    )

    result = db.execute(statement)
    db.commit()

    return token if result.rowcount == 1 else None


def renew_lease(
    db: Session,
    session_uid: str,
    worker_id: str,
    execution_token: str,
) -> bool:
    """Extend the lease only if this worker still owns it."""

    now = datetime.now(timezone.utc)

    statement = (
        update(AgentSession)
        .where(
            AgentSession.session_uid == session_uid,
            AgentSession.status.in_(["running", "paused"]),
            AgentSession.execution_worker_id == worker_id,
            AgentSession.execution_token == execution_token,
            AgentSession.execution_lease_expires_at > now,
        )
        .values(
            execution_lease_expires_at=(
                now + timedelta(seconds=LEASE_DURATION_SECONDS)
            )
        )
        .execution_options(synchronize_session=False)
    )

    result = db.execute(statement)
    db.commit()

    return result.rowcount == 1


def release_session(
    db: Session,
    session_uid: str,
    worker_id: str,
    execution_token: str,
) -> bool:
    """Release a lease only when the supplied token still owns it."""

    statement = (
        update(AgentSession)
        .where(
            AgentSession.session_uid == session_uid,
            AgentSession.execution_worker_id == worker_id,
            AgentSession.execution_token == execution_token,
        )
        .values(
            execution_token=None,
            execution_worker_id=None,
            execution_lease_expires_at=None,
        )
        .execution_options(synchronize_session=False)
    )

    result = db.execute(statement)
    db.commit()

    return result.rowcount == 1


def is_execution_owner(
    db: Session,
    session_uid: str,
    worker_id: str,
    execution_token: str,
) -> bool:
    """Check whether a worker still holds a valid execution lease."""

    now = datetime.now(timezone.utc)

    session = (
        db.query(AgentSession.id)
        .filter(
            AgentSession.session_uid == session_uid,
            AgentSession.status.in_(["running", "paused"]),
            AgentSession.execution_worker_id == worker_id,
            AgentSession.execution_token == execution_token,
            AgentSession.execution_lease_expires_at > now,
        )
        .first()
    )

    return session is not None
