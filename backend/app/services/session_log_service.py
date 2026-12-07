from sqlalchemy.orm import Session

from app.models import AgentSession, SessionLog
from sqlalchemy import func

def create_session_log(
    db: Session,
    session_id: int,
    event_type: str,
    message: str,
    details: dict | None = None,
) -> SessionLog:
    log = SessionLog(
        session_id=session_id,
        event_type=event_type,
        message=message,
        details=details,
    )

    db.add(log)
    db.commit()
    db.refresh(log)

    return log


def get_session_logs(
    db: Session,
    session: AgentSession,
    limit: int = 100,
) -> list[SessionLog]:
    return (
        db.query(SessionLog)
        .filter(SessionLog.session_id == session.id)
        .order_by(SessionLog.created_at.desc(), SessionLog.id.desc())
        .limit(limit)
        .all()
    )

def get_session_log_summary(
    db: Session,
    session: AgentSession,
) -> tuple[int, dict[str, int]]:
    rows = (
        db.query(
            SessionLog.event_type,
            func.count(SessionLog.id),
        )
        .filter(SessionLog.session_id == session.id)
        .group_by(SessionLog.event_type)
        .all()
    )

    event_counts = {
        event_type: count
        for event_type, count in rows
    }

    return sum(event_counts.values()), event_counts