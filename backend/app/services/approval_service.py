
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select, update, or_
from sqlalchemy.orm import Session

from app.models import Agent, AgentCommand, ApprovalRequest, TeamMember
from app.services.agent_access_service import get_agent_access_level
from app.services.team_service import get_team_role
from app.services.notification_service import create_notification


SUPPORTED_ACTIONS = {
    "stop_process",
}


def validate_stop_process_payload(payload: dict) -> None:
    """Validate a stored stop-process payload before execution."""

    if not isinstance(payload, dict):
        raise ValueError("Invalid stop-process action payload")

    required_fields = {
        "pid",
        "create_time",
        "process_name",
    }

    if not required_fields.issubset(payload):
        raise ValueError("Invalid stop-process action payload")

    pid = payload["pid"]
    create_time = payload["create_time"]
    process_name = payload["process_name"]

    if (
        not isinstance(pid, int)
        or isinstance(pid, bool)
        or pid <= 0
    ):
        raise ValueError("Invalid process ID")

    if (
        not isinstance(create_time, (int, float))
        or isinstance(create_time, bool)
        or create_time < 0
    ):
        raise ValueError("Invalid process creation time")

    if (
        not isinstance(process_name, str)
        or not process_name.strip()
        or len(process_name) > 255
    ):
        raise ValueError("Invalid process name")

def notify_approval_authorities(
    db: Session,
    agent: Agent,
    approval: ApprovalRequest,
) -> None:
    """Notify only users authorized to approve this request."""

    if agent.team_id is None:
        recipient_ids = {agent.registered_by}
    else:
        recipient_ids = set(
            db.scalars(
                select(TeamMember.user_id).where(
                    TeamMember.team_id == agent.team_id
                )
            ).all()
        )

    for user_id in recipient_ids:
        if not can_approve_agent_request(db, agent, user_id):
            continue

        create_notification(
            db=db,
            user_id=user_id,
            agent_id=agent.id,
            event_type="approval_requested",
            title="Approval Required",
            message=(
                f"A {approval.action_type} action requires your approval. "
                f"Risk level: {approval.risk_level}."
            ),
            commit=False,
        )


def create_approval_request(
    db: Session,
    agent_id: int,
    requested_by_user_id: int,
    action_type: str,
    action_payload: dict,
    reason: str | None = None,
    risk_level: str = "normal",
    session_id: int | None = None,
) -> ApprovalRequest:
    """Create an approval request for an authorized view-only user."""

    agent = db.get(Agent, agent_id)

    if agent is None:
        raise LookupError("Agent not found")

    access_level = get_agent_access_level(
        db=db,
        agent=agent,
        user_id=requested_by_user_id,
    )

    if access_level == "none":
        raise PermissionError("You do not have access to this agent")

    if access_level == "control":
        raise ValueError(
            "You already have control access; approval is not required"
        )

    if action_type not in SUPPORTED_ACTIONS:
        raise ValueError("Unsupported approval action")

    if action_type == "stop_process":
        validate_stop_process_payload(action_payload)

    if risk_level not in {"low", "normal", "high", "critical"}:
        raise ValueError("Invalid risk level")

    if session_id is not None:
        from app.models import AgentSession

        session = db.get(AgentSession, session_id)

        if session is None or session.agent_id != agent.id:
            raise ValueError("Session does not belong to this agent")

    approval = ApprovalRequest(
        approval_uid=str(uuid4()),
        requested_by_user_id=requested_by_user_id,
        team_id=agent.team_id,
        agent_id=agent.id,
        session_id=session_id,
        action_type=action_type,
        action_payload=action_payload,
        reason=reason,
        risk_level=risk_level,
        status="pending",
    )

    db.add(approval)
    db.flush()

    notify_approval_authorities(
        db=db,
        agent=agent,
        approval=approval,
    )

    db.commit()
    db.refresh(approval)

    return approval



def get_user_approval_requests(
    db: Session,
    user_id: int,
) -> list[ApprovalRequest]:
    """Return approval requests submitted by the current user."""

    statement = (
        select(ApprovalRequest)
        .where(ApprovalRequest.requested_by_user_id == user_id)
        .order_by(ApprovalRequest.created_at.desc())
    )

    return list(db.scalars(statement).all())


def can_approve_agent_request(
    db: Session,
    agent: Agent,
    user_id: int,
) -> bool:
    """Check approval authority independently of agent control access."""

    if agent.team_id is None:
        return agent.registered_by == user_id

    role = get_team_role(
        db=db,
        team_id=agent.team_id,
        user_id=user_id,
    )

    return role in {"owner", "admin"}


def approve_approval_request(
    db: Session,
    approval_uid: str,
    approver_user_id: int,
    decision_reason: str | None = None,
) -> ApprovalRequest:
    """Approve a request and atomically create its executable command."""

    now = datetime.now(timezone.utc)

    approval = db.scalar(
        select(ApprovalRequest).where(
            ApprovalRequest.approval_uid == approval_uid
        )
    )

    if approval is None:
        raise LookupError("Approval request not found")

    agent = db.get(Agent, approval.agent_id)

    if agent is None:
        raise LookupError("Agent not found")

    if not can_approve_agent_request(
        db=db,
        agent=agent,
        user_id=approver_user_id,
    ):
        raise PermissionError(
            "You are not authorized to approve this request"
        )

    if approval.status != "pending":
        raise ValueError("Approval request is no longer pending")

    if approval.expires_at is not None:
        expires_at = approval.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)

        if expires_at <= now:
            approval.status = "expired"
            db.commit()
            raise ValueError("Approval request has expired")

    if approval.action_type != "stop_process":
        raise ValueError("Unsupported approval action")

    payload = approval.action_payload
    validate_stop_process_payload(payload)



    command = AgentCommand(
        command_uid=str(uuid4()),
        agent_id=agent.id,
        requested_by_user_id=approval.requested_by_user_id,
        command_type="stop_process",
        target_pid=payload["pid"],
        target_create_time=payload["create_time"],
        target_process_name=payload["process_name"],
        status="pending",
    )

    try:
        # Conditional update prevents two approvers from deciding
        # the same pending request.
        result = db.execute(
            update(ApprovalRequest)
            .where(
                ApprovalRequest.id == approval.id,
                ApprovalRequest.status == "pending",
                or_(
                    ApprovalRequest.expires_at.is_(None),
                    ApprovalRequest.expires_at > now,
                ),
            )
            .values(
                status="approved",
                approver_user_id=approver_user_id,
                decision_reason=decision_reason,
                decision_at=now,
            )
        )

        if result.rowcount != 1:
            db.rollback()
            raise ValueError(
                "Approval request was already processed or expired"
            )

        db.add(command)
        db.flush()

        db.execute(
            update(ApprovalRequest)
            .where(ApprovalRequest.id == approval.id)
            .values(command_id=command.id)
        )
        create_notification(
            db=db,
            user_id=approval.requested_by_user_id,
            agent_id=agent.id,
            event_type="approval_approved",
            title="Approval Request Approved",
            message=(
                f"Your {approval.action_type} request was approved. "
                "The command has been queued for the agent."
            ),
            commit=False,
)

        db.commit()
        db.refresh(approval)

        return approval

    except Exception:
        db.rollback()
        raise


def reject_approval_request(
    db: Session,
    approval_uid: str,
    approver_user_id: int,
    decision_reason: str | None = None,
) -> ApprovalRequest:
    """Reject a pending request without creating an agent command."""

    now = datetime.now(timezone.utc)

    approval = db.scalar(
        select(ApprovalRequest).where(
            ApprovalRequest.approval_uid == approval_uid
        )
    )

    if approval is None:
        raise LookupError("Approval request not found")

    agent = db.get(Agent, approval.agent_id)

    if agent is None:
        raise LookupError("Agent not found")

    if not can_approve_agent_request(
        db=db,
        agent=agent,
        user_id=approver_user_id,
    ):
        raise PermissionError(
            "You are not authorized to reject this request"
        )

    if approval.status != "pending":
        raise ValueError("Approval request is no longer pending")

    if approval.expires_at is not None:
        expires_at = approval.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)

        if expires_at <= now:
            approval.status = "expired"
            db.commit()
            raise ValueError("Approval request has expired")

    result = db.execute(
        update(ApprovalRequest)
        .where(
            ApprovalRequest.id == approval.id,
            ApprovalRequest.status == "pending",
            or_(
                ApprovalRequest.expires_at.is_(None),
                ApprovalRequest.expires_at > now,
            ),
        )
        .values(
            status="rejected",
            approver_user_id=approver_user_id,
            decision_reason=decision_reason,
            decision_at=now,
        )
    )

    if result.rowcount != 1:
        db.rollback()
        raise ValueError(
            "Approval request was already processed or expired"
        )
    create_notification(
        db=db,
        user_id=approval.requested_by_user_id,
        agent_id=agent.id,
        event_type="approval_rejected",
        title="Approval Request Rejected",
        message=(
            f"Your {approval.action_type} request was rejected."
            + (
                f" Reason: {decision_reason}"
                if decision_reason
                else ""
            )
        ),
        commit=False,
    )
    db.commit()
    db.refresh(approval)

    return approval



def get_approvable_requests(
    db: Session,
    user_id: int,
) -> list[ApprovalRequest]:
    """Return unexpired pending requests this user can approve."""

    now = datetime.now(timezone.utc)

    statement = (
        select(ApprovalRequest)
        .where(
            ApprovalRequest.status == "pending",
            or_(
                ApprovalRequest.expires_at.is_(None),
                ApprovalRequest.expires_at > now,
            ),
        )
        .order_by(ApprovalRequest.created_at.desc())
    )

    requests = db.scalars(statement).all()

    approvable = []

    for approval in requests:
        agent = db.get(Agent, approval.agent_id)

        if agent is None:
            continue

        if can_approve_agent_request(
            db=db,
            agent=agent,
            user_id=user_id,
        ):
            approvable.append(approval)

    return approvable
