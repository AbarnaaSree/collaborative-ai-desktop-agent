
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models import User

from app.schemas.approval import (
    ApprovalDecisionRequest,
    ApprovalRequestResponse,
    ApprovalStopProcessRequest,
)

from app.services.approval_service import (
    create_approval_request,
    get_user_approval_requests,
    get_approvable_requests,
    approve_approval_request,
    reject_approval_request,
)


router = APIRouter(
    prefix="/approvals",
    tags=["Approvals"],
)


@router.post(
    "/agents/{agent_id}/stop-process",
    response_model=ApprovalRequestResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def request_process_stop_approval(
    agent_id: int,
    request_data: ApprovalStopProcessRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Submit a process-stop request for approval."""

    try:
        approval = create_approval_request(
            db=db,
            agent_id=agent_id,
            requested_by_user_id=current_user.id,
            action_type="stop_process",
            action_payload={
                "pid": request_data.pid,
                "create_time": request_data.create_time,
                "process_name": request_data.process_name,
            },
            reason=request_data.reason,
            session_id=request_data.session_id,
        )

        return approval

    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        )

    except PermissionError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(error),
        )

    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error),
        )


@router.get(
    "/mine",
    response_model=list[ApprovalRequestResponse],
)
def list_my_approval_requests(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List approval requests submitted by the current user."""

    return get_user_approval_requests(
        db=db,
        user_id=current_user.id,
    )


@router.get(
    "/inbox",
    response_model=list[ApprovalRequestResponse],
)
def list_approvable_requests(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List pending requests the current user can approve."""

    return get_approvable_requests(
        db=db,
        user_id=current_user.id,
    )


@router.post(
    "/{approval_uid}/approve",
    response_model=ApprovalRequestResponse,
)
def approve_request(
    approval_uid: UUID,
    decision: ApprovalDecisionRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Approve a pending request and queue its command."""

    try:
        return approve_approval_request(
            db=db,
            approval_uid=str(approval_uid),
            approver_user_id=current_user.id,
            decision_reason=decision.decision_reason,
        )

    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        )

    except PermissionError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(error),
        )

    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        )


@router.post(
    "/{approval_uid}/reject",
    response_model=ApprovalRequestResponse,
)
def reject_request(
    approval_uid: UUID,
    decision: ApprovalDecisionRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Reject a pending request without queuing a command."""

    try:
        return reject_approval_request(
            db=db,
            approval_uid=str(approval_uid),
            approver_user_id=current_user.id,
            decision_reason=decision.decision_reason,
        )

    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        )

    except PermissionError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(error),
        )

    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        )
