"""Which run a recording's worker is on, and whether anything is on it (#1396).

A run is known by ``sessions.audio_processing_started_at``, which its message
carries. An administrator can stop one that is stuck, or start another in its
place. If its message turns up after all, it finds that it is no longer the run
and changes nothing.

While a worker has a run, :func:`carry` moves ``audio_processing_progress_at``
every few minutes, for that run and for those in the queue behind it
(``audio_processing_waiting``, #1150). One that has been quiet for
:data:`STUCK_AFTER` has no worker.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
import uuid
from collections.abc import Awaitable
from datetime import datetime, timedelta, timezone

from celery.exceptions import Retry
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.session import AudioProcessingStatus, Session
from app.services import provider_slots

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
            # A row something else holds is skipped. The next beat comes soon enough.
            # Not through the model, which would move ``updated_at`` too.
            await db.execute(
                text(
                    "UPDATE sessions SET audio_processing_progress_at = now(), "
                    "audio_processing_waiting = audio_processing_waiting AND id <> :id "
                    "WHERE id IN (SELECT id FROM sessions "
                    "WHERE audio_processing_status = 'processing' "
                    "AND (id = :id OR (audio_processing_waiting "
                    "AND audio_processing_started_at > :oldest)) "
                    "FOR UPDATE SKIP LOCKED)"
                ),
                # One that should have given up by now has lost its message.
                {
                    "id": uuid.UUID(session_id),
                    "oldest": datetime.now(timezone.utc)
                    - provider_slots.ASR_QUEUE_MAX_WAIT,
                },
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


async def ahead_of(db: AsyncSession, session: Session, endpoint_url: str) -> int:
    """How many recordings that wait for the same server were handed in first."""
    from app.services.settings_service import get_whisper_config

    started = session.audio_processing_started_at
    if started is None:
        return 0
    campaigns = (
        await db.execute(
            select(Session.campaign_id, func.count())
            .where(
                Session.audio_processing_status == AudioProcessingStatus.processing,
                Session.audio_processing_waiting,
                Session.id != session.id,
                Session.audio_processing_started_at < started,
                Session.audio_processing_started_at
                > datetime.now(timezone.utc) - provider_slots.ASR_QUEUE_MAX_WAIT,
            )
            .group_by(Session.campaign_id)
        )
    ).all()
    ahead = 0
    for campaign_id, count in campaigns:
        # A campaign can have a server of its own.
        theirs = await get_whisper_config(db, campaign_id=campaign_id)
        if theirs is not None and theirs.endpoint_url == endpoint_url:
            ahead += count
    return ahead


#: How long a recording leaves a server that is off before it asks again.
OFF_RETRY_SECONDS = 120
#: Why it waits, as the log and the message after a day of it say it.
OFF = "the transcription server doesn't answer"


async def server_is_off(provider) -> bool:
    """Was *provider*'s transcription server asked, and did it stay silent?

    Only a server that can be asked is ever off. The answer is not kept, so the
    next one to ask gets a fresh one."""
    from app.providers.asr import forget_capabilities

    discover = getattr(provider, "discover_capabilities", None)
    if discover is None or getattr(await discover(), "answered", True):
        return False
    forget_capabilities(provider.endpoint_url)
    return True


async def waits_for_server(provider, session_id: str) -> bool:
    """True when this recording must wait because the server is off, which the
    session's page then says. It waits as long as it would for a turn."""
    if not await server_is_off(provider):
        return False
    await provider_slots.record_session_wait(
        session_id,
        kind=provider_slots.KIND_ASR,
        position=1,
        estimated_seconds=0,
        unanswered=True,
    )
    return True


async def was_off(session_id: str) -> bool:
    """Was the server off when this recording last asked?"""
    wait = await provider_slots.read_session_wait(session_id)
    return bool(wait and wait.get("unanswered"))


async def _back_in_line(session_id: str) -> bool:
    """Mark it as waiting again. False if it has waited too long."""
    from app.database import task_session

    async with task_session() as db:
        session = await db.get(Session, uuid.UUID(session_id))
        if session is None:
            return True  # the task finds out for itself
        since = session.audio_processing_started_at
        waited = datetime.now(timezone.utc) - since if since else timedelta()
        if waited >= provider_slots.ASR_QUEUE_MAX_WAIT:
            return False
        await db.execute(
            text(
                "UPDATE sessions SET audio_processing_waiting = true "
                "WHERE id = :id AND audio_processing_status = 'processing'"
            ),
            {"id": session.id},
        )
        await db.commit()
        return True


def wait_turn(task, session_id: str, reason: str, countdown: float | None) -> bool:
    """Put *task*'s message back in the queue, because the transcription server
    has no room (#356). Raises :class:`Retry`, which is how Celery ends a task that
    comes back; returns False when it has waited long enough, or can't be queued.

    *countdown* is the server's own ``Retry-After``: it knows when it will take the
    recording. It is bounded, since somebody else's server chose it. Without one
    the wait is short, and never grows, so that nobody is passed over because they
    waited longest. ``provider_slots.acquire_now`` keeps the order.

    Not ``task.retry``: its counter is the one for network errors, and a recording
    that waited its turn would have none of those tries left (#1150).
    """
    if not asyncio.run(_back_in_line(session_id)):
        return False
    if countdown is not None:
        seconds = int(
            min(max(countdown, 1), provider_slots.ASR_RETRY_AFTER_MAX_SECONDS)
        )
    else:
        seconds = random.randint(
            provider_slots.ASR_RETRY_MIN_SECONDS, provider_slots.ASR_RETRY_MAX_SECONDS
        )
    logger.info("session %s waits %d s for its turn: %s", session_id, seconds, reason)
    try:
        task.apply_async(
            args=task.request.args,
            kwargs=task.request.kwargs,
            task_id=task.request.id,
            retries=task.request.retries,
            countdown=seconds,
        )
    except Exception as exc:  # noqa: BLE001 - whatever the broker raises
        logger.error("session %s could not be queued again: %s", session_id, exc)
        return False
    raise Retry(reason, when=seconds)
