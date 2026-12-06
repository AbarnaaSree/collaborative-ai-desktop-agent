
from sqlalchemy.orm import Session

from app.models import Agent, AgentShare
from app.services.team_service import get_team_role


ACCESS_LEVELS = {
    "none": 0,
    "view": 1,
    "control": 2,
}


def get_agent_access_level(
    db: Session,
    agent: Agent,
    user_id: int,
) -> str:
    """Resolve the strongest access level granted to a user."""

    # The agent registrant always has full control.
    if agent.registered_by == user_id:
        return "control"

    access_level = "none"

    # Resolve team-based access.
    if agent.team_id is not None:
        team_role = get_team_role(
            db=db,
            team_id=agent.team_id,
            user_id=user_id,
        )

        if team_role in {"owner", "admin", "controller"}:
            access_level = "control"
        elif team_role == "viewer":
            access_level = "view"

    # Resolve individual sharing.
    individual_share = (
        db.query(AgentShare)
        .filter(
            AgentShare.agent_id == agent.id,
            AgentShare.shared_with_user_id == user_id,
        )
        .first()
    )

    if individual_share is not None:
        granted_level = individual_share.permission

        if granted_level not in ACCESS_LEVELS:
            granted_level = "none"

        if ACCESS_LEVELS[granted_level] > ACCESS_LEVELS[access_level]:
            access_level = granted_level

    return access_level


def can_view_agent(
    db: Session,
    agent: Agent,
    user_id: int,
) -> bool:
    """Check whether a user can view an agent."""

    return get_agent_access_level(db, agent, user_id) in {
        "view",
        "control",
    }


def can_control_agent(
    db: Session,
    agent: Agent,
    user_id: int,
) -> bool:
    """Check whether a user can control an agent."""

    return get_agent_access_level(db, agent, user_id) == "control"
