from datetime import datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.notification import Notification
from app.models.agent import Agent
from app.models.agent_share import AgentShare
from app.models.team import TeamMember
from app.services.agent_access_service import can_view_agent

def create_notification(
    db: Session,
    user_id: int,
    event_type: str,
    title: str,
    message: str,
    agent_id: int | None = None,
    commit: bool = True,
) -> Notification:
    """Create a persistent notification for a user."""

    notification = Notification(
        user_id=user_id,
        agent_id=agent_id,
        event_type=event_type,
        title=title,
        message=message,
    )

    db.add(notification)

    if commit:
        db.commit()
        db.refresh(notification)

    return notification


def get_user_notifications(
    db: Session,
    user_id: int,
    limit: int = 50,
    unread_only: bool = False,
) -> list[Notification]:
    """Return notifications belonging only to the requested user."""

    statement = select(Notification).where(
        Notification.user_id == user_id
    )

    if unread_only:
        statement = statement.where(Notification.is_read.is_(False))

    statement = (
        statement
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(limit)
    )

    return list(db.scalars(statement).all())


def get_unread_notification_count(
    db: Session,
    user_id: int,
) -> int:
    """Return the number of unread notifications for a user."""

    statement = select(func.count(Notification.id)).where(
        Notification.user_id == user_id,
        Notification.is_read.is_(False),
    )

    return db.scalar(statement) or 0


def mark_notification_as_read(
    db: Session,
    user_id: int,
    notification_id: int,
) -> Notification | None:
    """Mark a notification as read if it belongs to the user."""

    notification = db.scalar(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.user_id == user_id,
        )
    )

    if notification is None:
        return None

    if not notification.is_read:
        notification.is_read = True
        notification.read_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(notification)

    return notification


def mark_all_notifications_as_read(
    db: Session,
    user_id: int,
) -> int:
    """Mark all unread notifications belonging to a user as read."""

    result = db.execute(
        update(Notification)
        .where(
            Notification.user_id == user_id,
            Notification.is_read.is_(False),
        )
        .values(
            is_read=True,
            read_at=datetime.now(timezone.utc),
        )
    )

    db.commit()

    return result.rowcount or 0

def notify_agent_viewers(
    db: Session,
    agent: Agent,
    event_type: str,
    title: str,
    message: str,
) -> list[Notification]:
    """Notify the owner and all users authorized to view an agent."""

    recipient_ids = {agent.registered_by}

    # Include members of the agent's team.
    if agent.team_id is not None:
        team_user_ids = db.scalars(
            select(TeamMember.user_id).where(
                TeamMember.team_id == agent.team_id
            )
        ).all()

        recipient_ids.update(team_user_ids)

    # Include individually shared users.
    shared_user_ids = db.scalars(
        select(AgentShare.shared_with_user_id).where(
            AgentShare.agent_id == agent.id
        )
    ).all()

    recipient_ids.update(shared_user_ids)

    notifications = []

    for user_id in recipient_ids:
        if not can_view_agent(db, agent, user_id):
            continue

        notification = create_notification(
            db=db,
            user_id=user_id,
            agent_id=agent.id,
            event_type=event_type,
            title=title,
            message=message,
            commit=False,
        )

        notifications.append(notification)

    return notifications