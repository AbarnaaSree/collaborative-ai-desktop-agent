from sqlalchemy.orm import Session

from datetime import datetime, timezone

from app.models import (
    Agent,
    AgentCapability,
    AgentCapabilityAssignment,
)


INITIAL_CAPABILITIES = [
    {
        "capability_key": "process_monitoring",
        "name": "Process Monitoring",
        "description": "Collect and monitor desktop processes.",
        "category": "monitoring",
        "requires_desktop_agent": True,
    },
    {
        "capability_key": "system_metrics",
        "name": "System Metrics",
        "description": "Collect CPU, memory, and disk metrics.",
        "category": "monitoring",
        "requires_desktop_agent": True,
    },
    {
        "capability_key": "process_snapshot",
        "name": "Process Snapshot",
        "description": "Collect and store process snapshots.",
        "category": "monitoring",
        "requires_desktop_agent": True,
    },
    {
        "capability_key": "process_control",
        "name": "Process Control",
        "description": "Execute authorized process control commands.",
        "category": "execution",
        "requires_desktop_agent": True,
    },
    {
        "capability_key": "agent_heartbeat",
        "name": "Agent Heartbeat",
        "description": "Report agent availability and connection status.",
        "category": "connectivity",
        "requires_desktop_agent": True,
    },
]


def seed_capabilities(db: Session) -> list[AgentCapability]:
    """Create missing initial capability definitions."""

    for capability_data in INITIAL_CAPABILITIES:
        existing = (
            db.query(AgentCapability)
            .filter(
                AgentCapability.capability_key
                == capability_data["capability_key"]
            )
            .first()
        )

        if existing is None:
            db.add(AgentCapability(**capability_data))

    db.commit()

    return (
        db.query(AgentCapability)
        .order_by(AgentCapability.capability_key)
        .all()
    )


def list_active_capabilities(
    db: Session,
) -> list[AgentCapability]:
    """Return all active capability definitions."""

    return (
        db.query(AgentCapability)
        .filter(AgentCapability.is_active.is_(True))
        .order_by(AgentCapability.name)
        .all()
    )


def get_capability_by_key(
    db: Session,
    capability_key: str,
) -> AgentCapability | None:
    """Retrieve one capability by its unique key."""

    return (
        db.query(AgentCapability)
        .filter(
            AgentCapability.capability_key == capability_key,
            AgentCapability.is_active.is_(True),
        )
        .first()
    )


def report_agent_capabilities(
    db: Session,
    agent: Agent,
    reported_capabilities: list,
) -> list[AgentCapabilityAssignment]:
    """Create or update an agent's reported capability assignments."""

    reported_keys = [item.capability_key for item in reported_capabilities]

    if len(reported_keys) != len(set(reported_keys)):
        raise ValueError("Duplicate capability keys are not allowed")

    assignments = []

    try:
        for item in reported_capabilities:
            capability = get_capability_by_key(
                db,
                item.capability_key,
            )

            if capability is None:
                raise ValueError(
                    f"Unknown or inactive capability: {item.capability_key}"
                )

            assignment = (
                db.query(AgentCapabilityAssignment)
                .filter(
                    AgentCapabilityAssignment.agent_id == agent.id,
                    AgentCapabilityAssignment.capability_id == capability.id,
                )
                .first()
            )

            if assignment is None:
                assignment = AgentCapabilityAssignment(
                    agent_id=agent.id,
                    capability_id=capability.id,
                    version=item.version,
                    is_enabled=True,
                    last_reported_at=datetime.now(timezone.utc),
                )
                db.add(assignment)
            else:
                assignment.version = item.version
                assignment.is_enabled = True
                assignment.last_reported_at = datetime.now(timezone.utc)

            assignments.append(assignment)

        db.commit()

        for assignment in assignments:
            db.refresh(assignment)

        return assignments

    except Exception:
        db.rollback()
        raise


def list_agent_capabilities(
    db: Session,
    agent_id: int,
) -> list[dict]:
    """Return capability assignments and definitions for an agent."""

    results = (
        db.query(
            AgentCapabilityAssignment,
            AgentCapability,
        )
        .join(
            AgentCapability,
            AgentCapability.id
            == AgentCapabilityAssignment.capability_id,
        )
        .filter(
            AgentCapabilityAssignment.agent_id == agent_id,
        )
        .order_by(AgentCapability.name)
        .all()
    )

    return [
        {
            "capability_id": capability.id,
            "capability_key": capability.capability_key,
            "name": capability.name,
            "description": capability.description,
            "category": capability.category,
            "version": assignment.version,
            "is_enabled": assignment.is_enabled,
            "last_reported_at": assignment.last_reported_at,
        }
        for assignment, capability in results
    ]


def agent_has_capability(
    db: Session,
    agent_id: int,
    capability_key: str,
) -> bool:
    """Check whether an agent has an active, enabled capability."""

    return (
        db.query(AgentCapabilityAssignment)
        .join(
            AgentCapability,
            AgentCapability.id == AgentCapabilityAssignment.capability_id,
        )
        .filter(
            AgentCapabilityAssignment.agent_id == agent_id,
            AgentCapabilityAssignment.is_enabled.is_(True),
            AgentCapability.capability_key == capability_key,
            AgentCapability.is_active.is_(True),
        )
        .first()
        is not None
    )
