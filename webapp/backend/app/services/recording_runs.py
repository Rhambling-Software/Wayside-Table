"""Which run a recording's worker is on, and whether anything is on it (#1396).

A run is known by ``sessions.audio_processing_started_at``, which its message
carries. An administrator can stop one that is stuck, or start another in its
place. If its message turns up after all, it finds that it is no longer the run
and changes nothing.

While a worker has a run, :func:`carry` moves ``audio_processing_progress_at``
every few minutes. One that has been quiet for :data:`STUCK_AFTER` has no worker.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Awaitable
from datetime import datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.session import AudioProcessingStatus, Session

logger = logging.getLogger(__name__)

STUCK_AFTER = timedelta(hours=2)
_BEAT_SECONDS = 300


class RunReplaced(Exception):
    """It was stopped, or another run took its place."""


def name_of(session: Session) -> str | None:
    """What its message carries. Read after ``audio_processing_started_at`` is set."""
    started = session.audio_processing_started_at
    return started.isoformat() if started else None


def last_moved(session: Session) -> datetime:
    """When its run last showed a sign of life, or ended."""
    return (
        session.audio_processing_progress_at
        or session.audio_processing_started_at
        or session.updated_at
    )


def is_stuck(session: Session, now: datetime | None = None) -> bool:
    return (
        session.audio_processing_status == AudioProcessingStatus.processing
        and (now or datetime.now(timezone.utc)) - last_moved(session) >= STUCK_AFTER
    )


async def is_replaced(db: AsyncSession, session: Session, run: str | None) -> bool:
    """Whether *run* is no longer *session*'s. None is a message from before
    messages carried one, or a run nobody could have stopped: never replaced."""
    if run is None:
        return False
    await db.refresh(
        session, ["audio_processing_status", "audio_processing_started_at"]
    )
    return (
        session.audio_processing_status != AudioProcessingStatus.processing
        or name_of(session) is None
        or session.audio_processing_started_at != datetime.fromisoformat(run)
    )


async def check(db: AsyncSession, session: Session, run: str | None) -> None:
    """Before a run saves something: raise :class:`RunReplaced` if it isn't one."""
    if await is_replaced(db, session, run):
        raise RunReplaced()


async def _beat(session_id: str) -> None:
    from app.database import task_session

    try:
        async with task_session() as db:
            # The run may hold the row. The next beat comes soon enough.
            await db.execute(text("SET LOCAL lock_timeout = '2s'"))
            # Not through the model, which would move ``updated_at`` too.
            await db.execute(
                text(
                    "UPDATE sessions SET audio_processing_progress_at = now() "
                    "WHERE id = :id AND audio_processing_status = 'processing'"
                ),
                {"id": uuid.UUID(session_id)},
            )
            await db.commit()
    except Exception as exc:  # noqa: BLE001 - only the sign is lost
        logger.warning(
            "could not mark session %s as moving: %s", session_id, type(exc).__name__
        )


async def carry(
    session_id: str, work: Awaitable[None], *, by_administrator: bool = False
) -> None:
    """Do a recording task's *work*, showing that it is being done."""
    from app.services import ai_use

    async def beats() -> None:
        while True:
            await asyncio.sleep(_BEAT_SECONDS)
            await _beat(session_id)

    with ai_use.for_administrator(by_administrator):
        await _beat(session_id)
        beating = asyncio.create_task(beats())
        try:
            await work
        finally:
            beating.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await beating
