"""Facts the session may have changed (#1280, D323-D326).

``suggest_fact_changes`` is queued once a session's transcript and summary are
saved (``process_audio``); it asks the campaign's LLM, page by page, which
allowed facts changed and keeps the ones whose quote is in the transcript
(:mod:`app.services.fact_suggestions`). Safe to run again: a re-run replaces a
session's pending suggestions and never touches a decided one.

``suggest_fact_changes_backfill`` is run by hand once after the deploy (D325),
for the sessions processed before this existed::

    celery -A app.tasks.celery_app call app.tasks.fact_tasks.suggest_fact_changes_backfill

It walks processed sessions newest first, one at a time, and skips a session
whose newest run already carries ``fact_suggestions``, so it can be run again.
``force_zero_asked=True`` also takes sessions whose newest run asked about no
page (#1342, once pages named in the transcript began to count)::

    celery -A app.tasks.celery_app call app.tasks.fact_tasks.suggest_fact_changes_backfill --kwargs='{"force_zero_asked": true}'
"""

from __future__ import annotations

import asyncio
import logging
import uuid

from app.database import task_session
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="app.tasks.fact_tasks.suggest_fact_changes")
def suggest_fact_changes(session_id: str) -> dict:
    """Never raises: a failure here is logged and the session is left as it was
    (it must not touch the summarisation path that queued it)."""
    try:
        return asyncio.run(_suggest(session_id))
    except Exception as exc:  # noqa: BLE001
        logger.warning("suggest_fact_changes failed: session=%s: %s", session_id, exc)
        return {"status": "failed"}


async def _suggest(session_id: str) -> dict:
    from app.services import fact_suggestions

    async with task_session() as db:
        counts = await fact_suggestions.suggest_for_session(db, uuid.UUID(session_id))
    if counts is None:
        return {"status": "skipped"}
    return {"status": "done", **counts}


@celery_app.task(name="app.tasks.fact_tasks.suggest_fact_changes_backfill")
def suggest_fact_changes_backfill(
    campaign_id: str | None = None, force_zero_asked: bool = False
) -> dict:
    return asyncio.run(_backfill(campaign_id, force_zero_asked))


async def _backfill(campaign_id: str | None, force_zero_asked: bool = False) -> dict:
    from app.services import fact_suggestions

    async with task_session() as db:
        ids = await fact_suggestions.sessions_to_backfill(
            db,
            uuid.UUID(campaign_id) if campaign_id else None,
            force_zero_asked=force_zero_asked,
        )
    done = skipped = failed = 0
    for session_id in ids:
        try:
            async with task_session() as db:
                counts = await fact_suggestions.suggest_for_session(db, session_id)
        except Exception as exc:  # noqa: BLE001 - go on to the next session
            logger.warning("fact backfill: session=%s failed: %s", session_id, exc)
            failed += 1
            continue
        if counts is None:
            skipped += 1
        else:
            done += 1
    logger.info("fact backfill: %d done, %d skipped, %d failed", done, skipped, failed)
    return {"sessions": len(ids), "done": done, "skipped": skipped, "failed": failed}
