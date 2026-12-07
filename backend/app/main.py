
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.config import settings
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

    while True:
        try:
            await recover_running_sessions_once()

        except Exception as error:
            print(f"Session recovery scan failed: {error}")

        await asyncio.sleep(5)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage background monitoring and session recovery."""

    monitor_task = asyncio.create_task(monitor_agents())
    # Ensure initial agent capabilities exist in the registry.
    with SessionLocal() as db:
        seed_capabilities(db)

    # Restore running sessions immediately during startup.
    await recover_running_sessions_once()

    # Continue checking for expired leases periodically.
    recovery_task = asyncio.create_task(
        recover_running_sessions_periodically()
    )

    try:
        yield

    finally:
        recovery_task.cancel()
        monitor_task.cancel()

        await asyncio.gather(
            recovery_task,
            monitor_task,
            return_exceptions=True,
        )

        await asyncio.to_thread(
            session_worker_manager.stop_all_and_wait
        )


app = FastAPI(
    title=settings.APP_NAME,
    description="Collaborative AI Desktop Agent Platform API",
    version="0.1.0",
    lifespan=lifespan,
)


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
