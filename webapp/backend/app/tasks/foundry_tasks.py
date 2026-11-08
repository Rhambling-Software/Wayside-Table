"""Celery tasks for the Foundry push (#9).

``expire_foundry_commands`` runs daily from Beat: a command not done within its
lifetime (``foundry_push.COMMAND_LIFETIME``) fails with ``expired``. A holder
also expires its own campaign's commands on every heartbeat, so this sweep is
for the campaigns whose world has been closed the whole time.
"""

import asyncio
import logging
from datetime import datetime, timezone

from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="app.tasks.foundry_tasks.expire_foundry_commands")
def expire_foundry_commands() -> int:
    """Fail every queued or sent command past its ``expires_at``. Idempotent."""
    return asyncio.run(_expire_async(datetime.now(timezone.utc)))


async def _expire_async(now: datetime) -> int:
    from app.database import task_session
    from app.services import foundry_push

    async with task_session() as db:
        count = await foundry_push.expire_commands(db, now)
        await db.commit()
    if count:
        logger.info("Foundry commands expired: %d", count)
    return count
