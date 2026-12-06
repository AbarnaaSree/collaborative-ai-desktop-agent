from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Agent, AgentCommand
from app.services.team_service import can_control_team_resource


def create_stop_process_command(
    db: Session,
    agent_id: int,
    requested_by_user_id: int,
    target_pid: int,
    target_create_time: float,
    target_process_name: str,
) -> AgentCommand | None:
    """Queue a stop-process command for an authorized user."""

    agent = db.get(Agent, agent_id)

    if agent is None:
        return None

    # Personal agents can only be controlled by their registrant.
    if agent.team_id is None:
        authorized = agent.registered_by == requested_by_user_id
    else:
        # Shared agents follow team role permissions.
        authorized = can_control_team_resource(
            db=db,
            team_id=agent.team_id,
            user_id=requested_by_user_id,
        )
    if not authorized:
        return None

    command = AgentCommand(
        command_uid=str(uuid4()),
        agent_id=agent.id,
        requested_by_user_id=requested_by_user_id,
        command_type="stop_process",
        target_pid=target_pid,
        target_create_time=target_create_time,
        target_process_name=target_process_name,
        status="pending",
    )

    db.add(command)
    db.commit()
    db.refresh(command)

    return command

def get_command_for_requester(
    db: Session,
    command_uid: str,
    requested_by_user_id: int,
) -> AgentCommand | None:
    """Get a command only if it was requested by the given user."""

    return db.scalar(
        select(AgentCommand).where(
            AgentCommand.command_uid == command_uid,
            AgentCommand.requested_by_user_id == requested_by_user_id,
        )
    )
