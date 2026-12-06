
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ApprovalStopProcessRequest(BaseModel):
    """Request approval to stop a process on an agent."""

    pid: int = Field(gt=0)
    create_time: float = Field(ge=0)
    process_name: str = Field(min_length=1, max_length=255)
    reason: str | None = Field(default=None, max_length=2000)
    session_id: int | None = None


class ApprovalDecisionRequest(BaseModel):
    """Reason supplied when approving or rejecting a request."""

    decision_reason: str | None = Field(
        default=None,
        max_length=2000,
    )


class ApprovalRequestResponse(BaseModel):
    """Approval request details returned to the dashboard."""

    model_config = ConfigDict(from_attributes=True)

    approval_uid: UUID
    requested_by_user_id: int
    team_id: int | None
    agent_id: int | None
    session_id: int | None
    action_type: str
    action_payload: dict
    reason: str | None
    risk_level: str
    status: str
    approver_user_id: int | None
    decision_reason: str | None
    decision_at: datetime | None
    command_id: int | None
    expires_at: datetime | None
    created_at: datetime
