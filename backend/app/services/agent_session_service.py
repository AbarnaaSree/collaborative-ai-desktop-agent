
from datetime import datetime, timezone

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models import Agent, AgentSession, User
from app.models.team import TeamMember
from app.schemas.agent_session import AgentSessionCreate
from app.services.team_service import (
    can_control_team_resource,
    can_view_team_resource,
)


def create_session(
    db: Session,
    session_data: AgentSessionCreate,
    current_user: User,
) -> AgentSession:
    """Create a personal or team-shared task session."""

    team_id = None

    if session_data.agent_id is not None:
        agent = (
            db.query(Agent)
            .filter(Agent.id == session_data.agent_id)
            .first()
        )

        if agent is None:
            raise ValueError("Desktop agent not found")

        if agent.team_id is not None:
            if not can_control_team_resource(
                db, agent.team_id, current_user.id
            ):
                raise PermissionError(
                    "You do not have permission to create sessions for this team agent"
                )

            if (
                session_data.team_id is not None
                and session_data.team_id != agent.team_id
            ):
                raise ValueError(
                    "Session team must match the agent's team"
                )

            team_id = agent.team_id

        else:
            if agent.registered_by != current_user.id:
                raise ValueError(
                    "Desktop agent not found or not owned by user"
                )

            if session_data.team_id is not None:
                raise ValueError(
                    "A personal agent cannot be assigned to a team session"
                )

    elif session_data.team_id is not None:
        if not can_control_team_resource(
            db, session_data.team_id, current_user.id
        ):
            raise PermissionError(
                "You do not have permission to create sessions for this team"
            )

        team_id = session_data.team_id

    session = AgentSession(
        name=session_data.name,
        agent_type=session_data.agent_type,
        task_config=session_data.task_config,
        agent_id=session_data.agent_id,
        owner_id=current_user.id,
        team_id=team_id,
        status="created",
    )

    db.add(session)
    db.commit()
    db.refresh(session)

    return session


def get_user_sessions(
    db: Session,
    current_user: User,
) -> list[AgentSession]:
    """Return personal sessions and sessions shared with the user's teams."""

    user_team_ids = (
        db.query(TeamMember.team_id)
        .filter(TeamMember.user_id == current_user.id)
    )

    return (
        db.query(AgentSession)
        .filter(
            or_(
                (
                    AgentSession.team_id.is_(None)
                    & (AgentSession.owner_id == current_user.id)
                ),
                AgentSession.team_id.in_(user_team_ids),
            )
        )
        .order_by(AgentSession.created_at.desc())
        .all()
    )


def get_user_session_by_uid(
    db: Session,
    session_uid: str,
    current_user: User,
    require_control: bool = False,
) -> AgentSession | None:
    """Get a session if the user owns it or belongs to its team."""

    session = (
        db.query(AgentSession)
        .filter(AgentSession.session_uid == session_uid)
        .first()
    )

    if session is None:
        return None

    if session.team_id is None:
        if session.owner_id != current_user.id:
            return None

        return session

    if require_control:
        if not can_control_team_resource(
            db, session.team_id, current_user.id
        ):
            if can_view_team_resource(
                db, session.team_id, current_user.id
            ):
                raise PermissionError(
                    "Your team role does not allow controlling this session"
                )

            return None

    elif not can_view_team_resource(
        db, session.team_id, current_user.id
    ):
        return None

    return session


def change_session_status(
    db: Session,
    session_uid: str,
    current_user: User,
    action: str,
) -> AgentSession:
    """Change lifecycle status when the user has session control permission."""

    session = get_user_session_by_uid(
        db=db,
        session_uid=session_uid,
        current_user=current_user,
        require_control=True,
    )

    if session is None:
        raise LookupError("Session not found")

    allowed_transitions = {
        "start": {
            "from": ["created", "stopped", "failed"],
            "to": "running",
        },
        "pause": {
            "from": ["running"],
            "to": "paused",
        },
        "resume": {
            "from": ["paused"],
            "to": "running",
        },
        "stop": {
            "from": ["created", "running", "paused"],
            "to": "stopped",
        },
    }

    transition = allowed_transitions.get(action)

    if transition is None:
        raise ValueError("Invalid session action")

    if session.status not in transition["from"]:
        raise ValueError(
            f"Cannot {action} a session with status '{session.status}'"
        )

    now = datetime.now(timezone.utc)

    session.status = transition["to"]
    session.last_activity_at = now

    if action == "start":
        session.started_at = now
        session.completed_at = None

    if action == "stop":
        session.completed_at = now

    db.commit()
    db.refresh(session)

    return session
