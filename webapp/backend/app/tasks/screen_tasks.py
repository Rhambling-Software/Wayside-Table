"""Celery tasks for the shared screen (#1552)."""

import asyncio
import logging
from datetime import datetime, timezone

from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="app.tasks.screen_tasks.sweep_screens")
def sweep_screens() -> dict:
    """Hourly: delete screens never paired whose code lapsed over a day ago, and
    revoke screens 12 hours after their session was played or cancelled.
    Idempotent."""
    return asyncio.run(_sweep_async(datetime.now(timezone.utc)))


async def _sweep_async(now: datetime) -> dict:
    from app.database import task_session
    from app.services import table_screen_service

    async with task_session() as db:
        counts = await table_screen_service.sweep(db, now)
        await db.commit()
    if counts["deleted"] or counts["revoked"]:
        logger.info(
            "Shared screens swept: %d deleted, %d revoked",
            counts["deleted"],
            counts["revoked"],
        )
    return counts
