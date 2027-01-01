"""Are both of the server's workers running (#1877)?

Recordings have a worker of their own, and nothing else notices when it isn't
there: a bot test runs in the other one. Celery is asked which queues its
workers take. A server with one worker for everything has both.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)

#: How long the workers have to answer, in seconds. A busy one may miss the
#: first, and one missed answer must not read as a worker that isn't running.
_WAITS = (2.0, 6.0)


@dataclass(frozen=True)
class Running:
    everyday: bool
    recordings: bool


def _ask(wait: float) -> set[str] | None:
    """The queues the workers that answered take. None when nobody could be asked."""
    from app.tasks.celery_app import celery_app

    try:
        answers = celery_app.control.inspect(timeout=wait).active_queues()
    except Exception as exc:  # noqa: BLE001 - not knowing is an answer here
        logger.warning("Could not ask which workers are running: %s", exc)
        return None
    return {queue["name"] for queues in (answers or {}).values() for queue in queues}


async def running() -> Running | None:
    """Which workers are running, or None when that can't be told."""
    from app.tasks.celery_app import RECORDINGS, celery_app

    everyday = celery_app.conf.task_default_queue
    found: set[str] = set()
    for wait in _WAITS:
        queues = await asyncio.to_thread(_ask, wait)
        if queues is None:
            return None
        found |= queues
        if {everyday, RECORDINGS} <= found:
            break
    return Running(everyday=everyday in found, recordings=RECORDINGS in found)
