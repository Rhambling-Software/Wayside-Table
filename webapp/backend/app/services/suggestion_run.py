"""Asking for a session's wiki suggestions, by a GM or an administrator."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.session import LoreGenerationStatus, Session
from app.models.user import User
from app.retention import readable_transcript
from app.services import ai_use

# How long a lore run may go without reporting progress before a GM may
# supersede it (#416). Generous enough to sit well clear of a slow multi-pass
# extraction on a local model, and short enough that a GM is not staring at a
# spinner for the rest of the evening. The pipeline stamps
# ``lore_generation_progress_at`` at every phase change, so a long *healthy*
# run keeps resetting this rather than ageing into it.
LORE_GENERATION_STALE_AFTER = timedelta(minutes=30)

# The three states that mean "a run is in flight". Kept next to the threshold
# because the guard and the UI's hide rule have to agree on the same set.
LORE_GENERATION_IN_PROGRESS = frozenset(
    {
        LoreGenerationStatus.pending,
        LoreGenerationStatus.extracting,
        LoreGenerationStatus.matching,
    }
)


async def start(db: AsyncSession, session: Session, *, enqueue, actor: User) -> None:
    """Queue it, or raise the ``HTTPException`` that says why not."""
    from app.routers.campaign_common import require_llm
    from app.tasks.wiki_tasks import generate_lore_proposals as lore_task

    # A transcript in the bin is not there to analyse (#680).
    if not (session.summary or readable_transcript(session)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This session doesn't have a summary or transcript to analyze yet.",
        )

    if session.lore_generation_status in LORE_GENERATION_IN_PROGRESS:
        progress = session.lore_generation_progress_at
        if progress is not None and progress.tzinfo is None:
            progress = progress.replace(tzinfo=timezone.utc)
        # A run predating this column reports no progress at all. Treat that as
        # "still running" rather than "stuck": refusing costs a GM one more
        # click, while guessing the other way silently pays for a second
        # extraction. The watchdog still frees it either way.
        fresh = (
            progress is None
            or datetime.now(timezone.utc) - progress < LORE_GENERATION_STALE_AFTER
        )
        if fresh:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Wayside Table is already generating lore for this session.",
            )

    await require_llm(db, session.campaign_id, "wiki.suggestions", actor)

    session.lore_generation_status = LoreGenerationStatus.pending
    session.lore_generation_error = None
    session.lore_generation_progress_at = datetime.now(timezone.utc)
    await db.commit()

    # #413 — the broker is deliberately configured to fail fast (2s timeouts,
    # no retry), so an unreachable broker is a routine event, not an edge case.
    # Left unhandled it commits `pending` and queues nothing: the session shows
    # "queued…" with no work behind it, and the guard above then treats that
    # ghost as a live run.
    #
    # The status is written before the enqueue on purpose. Reversing the order,
    # as the issue suggests, races the worker: the task does not require
    # `pending` on pickup, so a fast worker can set `extracting` before the
    # commit lands and have it overwritten. Marking `failed` on the way out is
    # the same repair without the race, and it is immediate rather than waiting
    # on the staleness threshold (#416) or the watchdog (#398).
    try:
        await enqueue(lore_task, str(session.id), **ai_use.from_admin())
    except Exception as exc:
        session.lore_generation_status = LoreGenerationStatus.failed
        session.lore_generation_error = (
            "Could not queue lore generation — the task broker was unreachable. "
            "Nothing was lost; run it again."
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Wayside Table couldn't start lore generation. Nothing was lost. Try again in a few minutes."
            ),
        ) from exc
