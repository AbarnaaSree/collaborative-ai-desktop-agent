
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
from app.services.agent_access_service import (
    can_control_agent,
    can_view_agent,
)
from app.models.session_log import SessionLog
from app.services.capability_registry_service import agent_has_capability

def create_session(
    db: Session,
    session_data: AgentSessionCreate,
    current_user: User,
) -> AgentSession:
    """Create a personal or team-shared task session."""
    supported_agent_types = {
        "process_monitor",
        "website_monitor",
    }

    if session_data.agent_type not in supported_agent_types:
        raise ValueError(
            f"Unsupported agent type: {session_data.agent_type}"
        )

    if (
        session_data.agent_type == "process_monitor"
        and session_data.agent_id is None
    ):
        raise ValueError(
            "Process monitoring requires a desktop agent"
        )

    team_id = None

    if session_data.agent_id is not None:
        agent = (
            db.query(Agent)
            .filter(Agent.id == session_data.agent_id)
            .first()
        )

        if agent is None:
            raise ValueError("Desktop agent not found")

        if not can_control_agent(
            db=db,
            agent=agent,
            user_id=current_user.id,
        ):
            raise PermissionError(
                "You do not have permission to create sessions for this agent"
            )
        if session_data.agent_type == "process_monitor":
            if not agent_has_capability(
                db=db,
                agent_id=agent.id,
                capability_key="process_snapshot",
            ):
                raise ValueError(
                    "The selected agent does not have the "
                    "required process_snapshot capability enabled"
                )

        if agent.team_id is not None:
            if (
                session_data.team_id is not None
                and session_data.team_id != agent.team_id
            ):
                raise ValueError(
                    "Session team must match the agent's team"
                )

            team_id = agent.team_id

        elif session_data.team_id is not None:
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
    db.flush()

    db.add(
        SessionLog(
            session_id=session.id,
            event_type="created",
            message=f"Session '{session.name}' was created.",
            details={"agent_type": session.agent_type},
        )
    )

    db.commit()
    db.refresh(session)

    return session


def get_user_sessions(
    db: Session,
    current_user: User,
) -> list[AgentSession]:
    """Return sessions visible through ownership, teams, or agent sharing."""

    sessions = (
        db.query(AgentSession)
        .order_by(AgentSession.created_at.desc())
        .all()
    )

    visible_sessions = []

    for session in sessions:
        if session.agent_id is not None:
            agent = db.get(Agent, session.agent_id)

            if agent and can_view_agent(
                db=db,
                agent=agent,
                user_id=current_user.id,
            ):
                visible_sessions.append(session)

            continue

        if session.team_id is None:
            if session.owner_id == current_user.id:
                visible_sessions.append(session)

        elif can_view_team_resource(
            db,
            session.team_id,
            current_user.id,
        ):
            visible_sessions.append(session)

    return visible_sessions


def get_user_session_by_uid(
    db: Session,
    session_uid: str,
    current_user: User,
    require_control: bool = False,
) -> AgentSession | None:
    """Get a session using its associated agent or owner/team permissions."""

    session = (
        db.query(AgentSession)
        .filter(AgentSession.session_uid == session_uid)
        .first()
    )

    if session is None:
        return None

    # Sessions linked to an agent follow that agent's permissions.
    if session.agent_id is not None:
        agent = db.get(Agent, session.agent_id)

        if agent is None:
            return None

        if require_control:
            if not can_control_agent(
                db=db,
                agent=agent,
                user_id=current_user.id,
            ):
                if can_view_agent(
                    db=db,
                    agent=agent,
                    user_id=current_user.id,
                ):
                    raise PermissionError(
                        "You have view access but cannot control this session"
                    )

                return None

        elif not can_view_agent(
            db=db,
            agent=agent,
            user_id=current_user.id,
        ):
            return None

        return session

    # Sessions without an associated agent retain existing permissions.
    if session.team_id is None:
        if session.owner_id != current_user.id:
            return None

        return session

    if require_control:
        if not can_control_team_resource(
            db,
            session.team_id,
            current_user.id,
        ):
            if can_view_team_resource(
                db,
                session.team_id,
                current_user.id,
            ):
                raise PermissionError(
                    "Your team role does not allow controlling this session"
                )

            return None

    elif not can_view_team_resource(
        db,
        session.team_id,
        current_user.id,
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

    db.add(
        SessionLog(
            session_id=session.id,
            event_type=action,
            message=f"Session {action} action completed. Status: {session.status}.",
            details={"status": session.status},
        )
    )

    db.commit()
    db.refresh(session)

    return session
