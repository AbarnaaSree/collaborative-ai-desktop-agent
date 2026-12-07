
from sqlalchemy.orm import Session

from app.models import AgentSession, WebsiteMonitorIncident, User
from app.services.agent_service import get_user_agents
from app.services.agent_metric_service import get_agent_metrics
from app.services.agent_session_service import get_user_sessions
from app.services.activity_log_service import get_recent_activity
from app.services.notification_service import (
    get_user_notifications,
    get_unread_notification_count,
)

def _format_datetime(value):
    return value.isoformat() if value else None


def build_user_ai_context(db: Session, current_user: User) -> dict:
    """
    Build a read-only snapshot of platform data visible to the current user.
    """

    # Includes agents registered by the user and agents shared through teams.
    agents = get_user_agents(db=db, user_id=current_user.id)

    # Sessions are restricted to the authenticated user's ownership.
    sessions = get_user_sessions(db=db, current_user=current_user)

    agent_context = []

    for agent in agents[:50]:
        metrics = get_agent_metrics(
            db=db,
            agent_id=agent.id,
            limit=1,
        )
        latest_metric = metrics[0] if metrics else None

        activities = get_recent_activity(
            db=db,
            agent_id=agent.id,
            limit=5,
        )

        agent_context.append(
            {
                "name": agent.name,
                "hostname": agent.hostname,
                "operating_system": agent.operating_system,
                "status": agent.status,
                "last_heartbeat": _format_datetime(agent.last_heartbeat),
                "latest_metrics": (
                    {
                        "cpu_usage_percent": latest_metric.cpu_usage,
                        "memory_usage_percent": latest_metric.memory_usage,
                        "disk_usage_percent": latest_metric.disk_usage,
                        "uptime_seconds": latest_metric.uptime_seconds,
                        "recorded_at": _format_datetime(
                            latest_metric.recorded_at
                        ),
                    }
                    if latest_metric
                    else None
                ),
                "metrics_freshness": (
                    "latest_available"
                    if latest_metric and agent.status == "online"
                    else "historical"
                    if latest_metric
                    else "unavailable"
                ),
                "recent_activity": [
                    {
                        "event_type": activity.event_type,
                        "message": activity.message[:500],
                        "created_at": _format_datetime(activity.created_at),
                    }
                    for activity in activities
                ],
            }
        )

    session_context = [
        {
            "name": session.name,
            "agent_type": session.agent_type,
            "status": session.status,
            "created_at": _format_datetime(session.created_at),
            "started_at": _format_datetime(session.started_at),
            "last_activity_at": _format_datetime(
                session.last_activity_at
            ),
            "completed_at": _format_datetime(session.completed_at),
        }
        for session in sessions[:50]
    ]

    # Only incidents belonging to sessions owned by this user are included.
    owned_session_ids = [session.id for session in sessions]

    incidents = []
    if owned_session_ids:
        incident_records = (
            db.query(WebsiteMonitorIncident)
            .filter(
                WebsiteMonitorIncident.session_id.in_(owned_session_ids),
                WebsiteMonitorIncident.status == "open",
            )
            .order_by(
                WebsiteMonitorIncident.detected_at.desc(),
                WebsiteMonitorIncident.id.desc(),
            )
            .limit(20)
            .all()
        )

        incidents = [
            {
                "url": incident.url,
                "status": incident.status,
                "failure_count": incident.failure_count,
                "detected_at": _format_datetime(incident.detected_at),
                "last_failure_at": _format_datetime(
                    incident.last_failure_at
                ),
            }
            for incident in incident_records
        ]
    # Include only notifications belonging to the authenticated user.
    notifications = get_user_notifications(
        db=db,
        user_id=current_user.id,
        limit=10,
    )

    notification_context = [
        {
            "title": notification.title,
            "message": notification.message[:500],
            "event_type": notification.event_type,
            "is_read": notification.is_read,
            "created_at": _format_datetime(notification.created_at),
        }
        for notification in notifications
    ]

    unread_notification_count = get_unread_notification_count(
        db=db,
        user_id=current_user.id,
    )
    return {
        "agents": agent_context,
        "sessions": session_context,
        "open_website_incidents": incidents,
        "notifications": notification_context,
        "summary": {
            "total_visible_agents": len(agents),
            "unread_notifications": unread_notification_count,
            "online_agents": sum(
                1 for agent in agents if agent.status == "online"
            ),
            "offline_agents": sum(
                1 for agent in agents if agent.status == "offline"
            ),
            "total_owned_sessions": len(sessions),
            "running_sessions": sum(
                1 for session in sessions if session.status == "running"
            ),
            "paused_sessions": sum(
                1 for session in sessions if session.status == "paused"
            ),
            "open_website_incidents": len(incidents),
        },
    }
