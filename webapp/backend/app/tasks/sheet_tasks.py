"""Stat blocks at worker start (lane 11 PR 7, #737; D205).

Once each worker is ready it queues :func:`rebuild_sheet_projections`: the
pass ``python -m app.sheets.rebuild_projections`` runs — convert any old stat
envelope that arrived after the upgrade, rebuild every projection that isn't
its sheet's. Idempotent, and two queries when there is nothing to do, so
several workers may each queue it. When there is work, every page that needs
it is loaded and written in one transaction. Reads rebuild lazily in the
meantime anyway.
"""

from __future__ import annotations

import asyncio
import logging

from celery.signals import worker_ready

from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="app.tasks.sheet_tasks.rebuild_sheet_projections")
def rebuild_sheet_projections() -> dict:
    from app.database import task_session
    from app.sheets.rebuild_projections import run

    found = asyncio.run(run(session_factory=task_session))
    if found["converted"] or found["rebuilt"]:
        logger.info(
            "Stat blocks: converted %s, rebuilt %s projection(s) in %s ms",
            found["converted"],
            found["rebuilt"],
            found["ms"],
        )
    return {k: v for k, v in found.items() if k != "pages"}


@worker_ready.connect
def _on_worker_ready(**_kwargs) -> None:
    try:
        rebuild_sheet_projections.delay()
    except Exception:  # a broker hiccup must never stop a worker starting
        logger.warning("Could not queue the stat-block projection pass", exc_info=True)
