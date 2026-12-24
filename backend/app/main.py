
import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.cors import configure_cors
from app.api.auth import router as auth_router
from app.api.agents import router as agents_router
from app.services.agent_monitor_service import monitor_agents
from app.api.dashboard import router as dashboard_router
from app.api.agent_sessions import router as agent_sessions_router
from app.api.capabilities import router as capabilities_router
from app.api.website_monitor import router as website_monitor_router
from app.api.teams import router as teams_router
from app.services.session_runner import (
    get_running_monitor_sessions,
)
from app.services.session_worker_manager import session_worker_manager
from app.api.ai_chat import router as ai_chat_router
from app.api.approvals import router as approvals_router
from app.core.database import SessionLocal
from app.services.capability_registry_service import seed_capabilities
from app.api.notifications import router as notifications_router
from app.services.health_service import (
    background_task_health,
    check_database_connection,
)

logger = logging.getLogger(__name__)

_AGENT_MONITOR_TASK = "agent_monitor"
_SESSION_RECOVERY_TASK = "session_recovery"

async def recover_running_sessions_once():
    """Attempt to recover all currently running sessions."""

    session_uids = await asyncio.to_thread(
        get_running_monitor_sessions
    )

    for session_uid in session_uids:
        try:
            session_worker_manager.start(session_uid)

        except Exception as error:
            print(
                f"Failed to recover session {session_uid}: {error}"
            )
            continue


async def recover_running_sessions_periodically():
    """Continuously recover running sessions with expired leases."""

    background_task_health.mark_started(_SESSION_RECOVERY_TASK)
    while True:
        try:
            await recover_running_sessions_once()
            background_task_health.mark_success(_SESSION_RECOVERY_TASK)

        except Exception:
            logger.exception("Session recovery scan failed")

        await asyncio.sleep(settings.SESSION_RECOVERY_INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage background monitoring and session recovery."""

    app.state.startup_complete = False
    background_task_health.reset(_AGENT_MONITOR_TASK)
    background_task_health.reset(_SESSION_RECOVERY_TASK)
    monitor_task = asyncio.create_task(
        monitor_agents(), name=_AGENT_MONITOR_TASK
    )
    recovery_task = None
    app.state.health_tasks = {_AGENT_MONITOR_TASK: monitor_task}
    try:
        # Ensure initial agent capabilities exist in the registry.
        with SessionLocal() as db:
            seed_capabilities(db)

        # Restore running sessions immediately during startup.
        await recover_running_sessions_once()

        # Continue checking for expired leases periodically.
        recovery_task = asyncio.create_task(
            recover_running_sessions_periodically(),
            name=_SESSION_RECOVERY_TASK,
        )
        app.state.health_tasks[_SESSION_RECOVERY_TASK] = recovery_task

        # Let both coroutines enter their loops before declaring startup done.
        await asyncio.sleep(0)
        app.state.startup_complete = True
        yield

    finally:
        app.state.startup_complete = False
        tasks = [monitor_task]
        if recovery_task is not None:
            tasks.append(recovery_task)
        for task in tasks:
            task.cancel()

        try:
            await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            try:
                await asyncio.to_thread(
                    session_worker_manager.stop_all_and_wait,
                    settings.SHUTDOWN_GRACE_SECONDS,
                )
            except Exception:
                logger.exception("Session worker shutdown did not complete cleanly")


app = FastAPI(
    title=settings.APP_NAME,
    description="Collaborative AI Desktop Agent Platform API",
    version="0.1.0",
    lifespan=lifespan,
)
configure_cors(app, settings.cors_allowed_origins)


# Register API routers
app.include_router(
    auth_router,
    prefix="/api/v1",
)

app.include_router(
    agents_router,
    prefix="/api/v1",
)

app.include_router(
    approvals_router,
    prefix="/api/v1",
)

app.include_router(
    dashboard_router,
    prefix="/api/v1",
)

app.include_router(
    agent_sessions_router,
    prefix="/api/v1",
)

app.include_router(
    website_monitor_router,
    prefix="/api/v1",
)

app.include_router(
    notifications_router,
    prefix="/api/v1",
)

app.include_router(ai_chat_router, prefix="/api/v1")
app.include_router(capabilities_router, prefix="/api/v1")
app.include_router(teams_router, prefix="/api/v1")


@app.get("/health", tags=["Health"])
async def health_check():
    """Check whether the backend API is running."""

    return {
        "status": "healthy",
        "application": settings.APP_NAME,
        "environment": settings.APP_ENV,
    }


@app.get("/health/live", tags=["Health"])
async def health_live():
    """Report process liveness without checking external dependencies."""

    return {"status": "alive"}


@app.get("/health/ready", tags=["Health"])
async def health_ready(request: Request):
    """Report whether startup, database access, and required tasks are ready."""

    timeout = settings.HEALTH_CHECK_TIMEOUT_SECONDS
    try:
        database_ready = await asyncio.wait_for(
            asyncio.to_thread(check_database_connection),
            timeout=timeout,
        )
    except Exception:
        # Never return driver exceptions or connection details to probe clients.
        database_ready = False

    tasks = getattr(request.app.state, "health_tasks", {})
    agent_task = tasks.get(_AGENT_MONITOR_TASK)
    recovery_task = tasks.get(_SESSION_RECOVERY_TASK)
    agent_monitor_ready = background_task_health.is_healthy(
        _AGENT_MONITOR_TASK,
        task_running=agent_task is not None and not agent_task.done(),
        max_age_seconds=settings.AGENT_MONITOR_HEALTH_MAX_AGE_SECONDS,
        now=datetime.now(timezone.utc),
    )
    session_recovery_ready = background_task_health.is_healthy(
        _SESSION_RECOVERY_TASK,
        task_running=recovery_task is not None and not recovery_task.done(),
        max_age_seconds=settings.SESSION_RECOVERY_HEALTH_MAX_AGE_SECONDS,
        now=datetime.now(timezone.utc),
    )
    startup_ready = getattr(request.app.state, "startup_complete", False)
    components = {
        "startup": bool(startup_ready),
        "database": bool(database_ready),
        "agent_monitor": bool(agent_monitor_ready),
        "session_recovery": bool(session_recovery_ready),
    }
    ready = all(components.values())
    return JSONResponse(
        status_code=200 if ready else 503,
        content={
            "status": "ready" if ready else "not_ready",
            "components": components,
        },
    )
