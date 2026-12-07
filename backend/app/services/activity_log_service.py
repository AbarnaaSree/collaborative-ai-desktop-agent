from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.activity_log import ActivityLog
from app.models.agent import Agent

from app.services.notification_service import create_notification


NOTIFICATION_EVENTS = {
    "agent_connection_lost": "Agent Offline",
    "agent_connection_restored": "Agent Reconnected",
    "resource_threshold_warning": "Resource Usage Alert",
    "resource_threshold_recovered": "Resource Usage Recovered",
    "process_health_critical": "Critical Process Alert",
    "process_health_warning": "Process Health Warning",
    "process_health_recovered": "Process Recovered",
}


def create_activity_log(
    db: Session,
    agent_id: int,
    event_type: str,
    message: str,
) -> ActivityLog:
    """Create an activity log and notify the agent owner when required."""

    activity = ActivityLog(
        agent_id=agent_id,
        event_type=event_type,
        message=message,
    )

    db.add(activity)

    notification_title = NOTIFICATION_EVENTS.get(event_type)

    if notification_title:
        agent = db.get(Agent, agent_id)

        if agent is not None:
            create_notification(
                db=db,
                user_id=agent.registered_by,
                agent_id=agent.id,
                event_type=event_type,
                title=notification_title,
                message=message,
                commit=False,
            )

    db.commit()
    db.refresh(activity)

    return activity


def get_recent_activity(
    db: Session,
    agent_id: int,
    limit: int = 20,
) -> list[ActivityLog]:
    """Return recent activity for a specific agent."""

    statement = (
        select(ActivityLog)
        .where(ActivityLog.agent_id == agent_id)
        .order_by(ActivityLog.created_at.desc())
        .limit(limit)
    )

    return list(db.scalars(statement).all())


def get_latest_activity_by_type(
    db: Session,
    agent_id: int,
    event_type: str,
) -> ActivityLog | None:
    """Return the latest activity of a specific type for an agent."""

    statement = (
        select(ActivityLog)
        .where(
            ActivityLog.agent_id == agent_id,
            ActivityLog.event_type == event_type,
        )
        .order_by(ActivityLog.created_at.desc())
        .limit(1)
    )

    return db.scalar(statement)