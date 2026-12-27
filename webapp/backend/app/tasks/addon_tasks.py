"""Hands the add-on's events over (#1143). Scheduled only for an add-on that
listens (``app.addons.loader.add_jobs``)."""

import asyncio

from app.tasks.celery_app import celery_app

DELIVER = "app.tasks.addon_tasks.deliver_events"
EVERY_SECONDS = 30.0


@celery_app.task(name=DELIVER, ignore_result=True)
def deliver_events() -> None:
    asyncio.run(_deliver())


async def _deliver() -> int:
    from app.addons import events
    from app.database import task_session

    async with task_session() as db:
        return await events.deliver(db)
