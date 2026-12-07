from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, case
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.schemas.agent_session import (
    AgentSessionCreate,
    AgentSessionResponse,
    WebsiteMonitorCheckResponse,
    ProcessMonitorEventResponse,
    WebsiteMonitorIncidentResponse,
)
from app.services.agent_session_service import (
    change_session_status,
    create_session,
    get_user_sessions,
    get_user_session_by_uid,
)
from app.services.session_worker_manager import session_worker_manager
from app.models import (
    User,
    WebsiteMonitorCheck,
    ProcessMonitorEvent,
    WebsiteMonitorIncident,
)
from app.schemas.agent_session import WebsiteMonitorCheckResponse
from app.services.session_log_service import get_session_logs
from app.services.session_log_service import (
    get_session_logs,
    get_session_log_summary,
)

router = APIRouter(
    prefix="/sessions",
    tags=["Agent Sessions"],
)


@router.post(
    "",
    response_model=AgentSessionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_agent_session(
    session_data: AgentSessionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a task session for the authenticated user."""

    try:
        return create_session(
            db=db,
            session_data=session_data,
            current_user=current_user,
        )
    except PermissionError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(error),
        ) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error


@router.get(
    "",
    response_model=list[AgentSessionResponse],
)
def list_agent_sessions(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List task sessions belonging to the authenticated user."""

    return get_user_sessions(
        db=db,
        current_user=current_user,
    )


@router.get(
    "/{session_uid}",
    response_model=AgentSessionResponse,
)
def get_agent_session(
    session_uid: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a task session owned by the authenticated user."""

    session = get_user_session_by_uid(
        db=db,
        session_uid=session_uid,
        current_user=current_user,
    )

    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )

    return session

@router.get(
    "/{session_uid}/history",
    response_model=list[WebsiteMonitorCheckResponse],
)
def get_website_monitor_history(
    session_uid: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get check history for a website-monitor session."""

    session = get_user_session_by_uid(
        db=db,
        session_uid=session_uid,
        current_user=current_user,
    )

    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )

    if session.agent_type != "website_monitor":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="History is only available for website-monitor sessions",
        )

    return (
        db.query(WebsiteMonitorCheck)
        .filter(WebsiteMonitorCheck.session_id == session.id)
        .order_by(
            WebsiteMonitorCheck.checked_at.desc(),
            WebsiteMonitorCheck.id.desc(),
        )
        .all()
    )


@router.get(
    "/{session_uid}/incidents",
    response_model=list[WebsiteMonitorIncidentResponse],
)
def get_website_monitor_incidents(
    session_uid: str,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get paginated incident history for a website-monitor session."""

    session = get_user_session_by_uid(
        db=db,
        session_uid=session_uid,
        current_user=current_user,
    )

    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )

    if session.agent_type != "website_monitor":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Incidents are only available for website-monitor sessions",
        )

    return (
        db.query(WebsiteMonitorIncident)
        .filter(
            WebsiteMonitorIncident.session_id == session.id
        )
        .order_by(
            WebsiteMonitorIncident.detected_at.desc(),
            WebsiteMonitorIncident.id.desc(),
        )
        .offset(offset)
        .limit(limit)
        .all()
    )


@router.get("/{session_uid}/incident-summary")
def get_website_monitor_incident_summary(
    session_uid: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get incident summary for a website-monitor session."""

    session = get_user_session_by_uid(
        db=db,
        session_uid=session_uid,
        current_user=current_user,
    )

    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )

    if session.agent_type != "website_monitor":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Incidents are only available for website-monitor sessions",
        )

    summary = (
        db.query(
            func.count(WebsiteMonitorIncident.id).label("total_incidents"),
            func.sum(
                case(
                    (WebsiteMonitorIncident.status == "open", 1),
                    else_=0,
                )
            ).label("open_incidents"),
            func.sum(
                case(
                    (WebsiteMonitorIncident.status == "resolved", 1),
                    else_=0,
                )
            ).label("resolved_incidents"),
            func.sum(
                WebsiteMonitorIncident.failure_count
            ).label("total_failures"),
            func.max(
                WebsiteMonitorIncident.detected_at
            ).label("latest_detected_at"),
            func.max(
                case(
                    (
                        WebsiteMonitorIncident.status == "resolved",
                        WebsiteMonitorIncident.resolved_at,
                    ),
                    else_=None,
                )
            ).label("latest_resolved_at"),
        )
        .filter(
            WebsiteMonitorIncident.session_id == session.id
        )
        .one()
    )

    return {
        "total_incidents": summary.total_incidents or 0,
        "open_incidents": summary.open_incidents or 0,
        "resolved_incidents": summary.resolved_incidents or 0,
        "total_failures": summary.total_failures or 0,
        "latest_detected_at": summary.latest_detected_at,
        "latest_resolved_at": summary.latest_resolved_at,
    }


@router.get("/{session_uid}/analytics")
def get_website_monitor_analytics(
    session_uid: str,
    period_hours: int = Query(default=24, ge=1, le=720),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get analytics for a website-monitor session."""

    allowed_periods = {1, 24, 168, 720}

    if period_hours not in allowed_periods:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Period must be 1, 24, 168, or 720 hours",
        )

    session = get_user_session_by_uid(
        db=db,
        session_uid=session_uid,
        current_user=current_user,
    )

    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )

    if session.agent_type != "website_monitor":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Analytics are only available for website-monitor sessions",
        )

    now = datetime.now(timezone.utc)
    period_start = now - timedelta(hours=period_hours)
    analytics = (
        db.query(
            func.count(WebsiteMonitorCheck.id).label("total_checks"),
            func.sum(
                case(
                    (WebsiteMonitorCheck.is_available.is_(True), 1),
                    else_=0,
                )
            ).label("available_checks"),
            func.avg(
                case(
                    (
                        WebsiteMonitorCheck.is_available.is_(True),
                        WebsiteMonitorCheck.response_time_ms,
                    ),
                    else_=None,
                )
            ).label("average_response_time"),
            func.min(
                case(
                    (
                        WebsiteMonitorCheck.is_available.is_(True),
                        WebsiteMonitorCheck.response_time_ms,
                    ),
                    else_=None,
                )
            ).label("minimum_response_time"),
            func.max(
                case(
                    (
                        WebsiteMonitorCheck.is_available.is_(True),
                        WebsiteMonitorCheck.response_time_ms,
                    ),
                    else_=None,
                )
            ).label("maximum_response_time"),
        )
        .filter(
            WebsiteMonitorCheck.session_id == session.id,
            WebsiteMonitorCheck.checked_at >= period_start,
            WebsiteMonitorCheck.checked_at <= now,
        )
        .one()
    )

    total_checks = analytics.total_checks or 0
    available_checks = analytics.available_checks or 0
    failed_checks = total_checks - available_checks

    availability_percentage = (
        round((available_checks / total_checks) * 100, 2)
        if total_checks > 0
        else None
    )

    average_response_time = (
        round(analytics.average_response_time, 2)
        if analytics.average_response_time is not None
        else None
    )

    minimum_response_time = analytics.minimum_response_time
    maximum_response_time = analytics.maximum_response_time

    task_config = session.task_config or {}
    interval_seconds = task_config.get("interval_seconds", 60)

    if (
        isinstance(interval_seconds, bool)
        or not isinstance(interval_seconds, int)
        or not 5 <= interval_seconds <= 3600
    ):
        interval_seconds = 60

    estimated_downtime_seconds = failed_checks * interval_seconds

    return {
        "period_hours": period_hours,
        "total_checks": total_checks,
        "available_checks": available_checks,
        "failed_checks": failed_checks,
        "availability_percentage": availability_percentage,
        "average_response_time_ms": average_response_time,
        "minimum_response_time_ms": minimum_response_time,
        "maximum_response_time_ms": maximum_response_time,
        "estimated_downtime_seconds": estimated_downtime_seconds,
    }


def _change_session_status(
    session_uid: str,
    action: str,
    db: Session,
    current_user: User,
):
    try:
        return change_session_status(
            db=db,
            session_uid=session_uid,
            current_user=current_user,
            action=action,
        )
    except PermissionError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(error),
        ) from error

    except LookupError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(error),
        ) from error

    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error


@router.post(
    "/{session_uid}/start",
    response_model=AgentSessionResponse,
)
def start_agent_session(
    session_uid: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Start and execute a session in the background."""

    session = _change_session_status(
        session_uid=session_uid,
        action="start",
        db=db,
        current_user=current_user,
    )

    session_worker_manager.start(session_uid)

    return session


@router.post(
    "/{session_uid}/pause",
    response_model=AgentSessionResponse,
)
def pause_agent_session(
    session_uid: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Pause a running session."""

    return _change_session_status(
        session_uid=session_uid,
        action="pause",
        db=db,
        current_user=current_user,
    )


@router.post(
    "/{session_uid}/resume",
    response_model=AgentSessionResponse,
)
def resume_agent_session(
    session_uid: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Resume a paused session."""

    return _change_session_status(
        session_uid=session_uid,
        action="resume",
        db=db,
        current_user=current_user,
    )


@router.post(
    "/{session_uid}/stop",
    response_model=AgentSessionResponse,
)
def stop_agent_session(
    session_uid: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Stop a session."""

    session = _change_session_status(
        session_uid=session_uid,
        action="stop",
        db=db,
        current_user=current_user,
    )

    session_worker_manager.stop(session_uid)

    return session


@router.get(
    "/{session_uid}/process-events",
    response_model=list[ProcessMonitorEventResponse],
)
def get_process_monitor_events(
    session_uid: str,
    limit: int = 100,
    offset: int = 0,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get process-monitoring events for an owned session."""

    session = get_user_session_by_uid(
        db=db,
        session_uid=session_uid,
        current_user=current_user,
    )

    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )

    if session.agent_type != "process_monitor":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Events are only available for process-monitor sessions",
        )

    if not 1 <= limit <= 500 or offset < 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Limit must be between 1 and 500 and offset cannot be negative",
        )

    return (
        db.query(ProcessMonitorEvent)
        .filter(ProcessMonitorEvent.session_id == session.id)
        .order_by(
            ProcessMonitorEvent.recorded_at.desc(),
            ProcessMonitorEvent.id.desc(),
        )
        .offset(offset)
        .limit(limit)
        .all()
    )

@router.get("/{session_uid}/logs")
def get_agent_session_logs(
    session_uid: str,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return the event history of a session."""

    session = get_user_session_by_uid(
        db=db,
        session_uid=session_uid,
        current_user=current_user,
    )

    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )

    logs = get_session_logs(db, session, limit)

    return [
        {
            "id": log.id,
            "event_type": log.event_type,
            "message": log.message,
            "details": log.details,
            "created_at": log.created_at,
        }
        for log in logs
    ]


@router.get("/{session_uid}/report")
def get_agent_session_report(
    session_uid: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return a session execution report."""

    session = get_user_session_by_uid(
        db=db,
        session_uid=session_uid,
        current_user=current_user,
    )

    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )

    logs = get_session_logs(db, session, limit=500)
    total_events, event_counts = get_session_log_summary(db, session)

    now = datetime.now(timezone.utc)
    started_at = session.started_at
    completed_at = session.completed_at

    duration_seconds = None

    if started_at is not None:
        end_time = completed_at or now

        # SQLite may return timezone-naive timestamps.
        if started_at.tzinfo is None:
            started_at = started_at.replace(tzinfo=timezone.utc)

        if end_time.tzinfo is None:
            end_time = end_time.replace(tzinfo=timezone.utc)

        duration_seconds = max(
            0,
            int((end_time - started_at).total_seconds()),
        )

    return {
        "session_uid": session.session_uid,
        "name": session.name,
        "agent_type": session.agent_type,
        "status": session.status,
        "created_at": session.created_at,
        "started_at": session.started_at,
        "completed_at": session.completed_at,
        "duration_seconds": duration_seconds,
        "result": session.result,
        "total_events": total_events,
        "event_counts": event_counts,
        "events": [
            {
                "event_type": log.event_type,
                "message": log.message,
                "details": log.details,
                "created_at": log.created_at,
            }
            for log in reversed(logs)
        ],
    }