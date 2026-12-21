
import asyncio
import logging

from app.core.config import settings
from app.core.database import SessionLocal
from app.services.agent_service import mark_stale_agents_offline
from app.services.health_service import background_task_health

logger = logging.getLogger(__name__)


async def monitor_agents():
    """Periodically detect agents with expired heartbeats."""

    background_task_health.mark_started("agent_monitor")
    interval = settings.AGENT_HEARTBEAT_INTERVAL_SECONDS

    while True:
        try:
            with SessionLocal() as db:
                marked_count = mark_stale_agents_offline(db)

            background_task_health.mark_success("agent_monitor")

            if marked_count:
                logger.info(
                    "Marked %s stale agent(s) as offline",
                    marked_count,
                )

        except Exception:
            logger.exception("Agent health monitoring cycle failed")

        await asyncio.sleep(interval)
