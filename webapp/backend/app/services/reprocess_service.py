"""Process again: run a recorded session's audio through the pipeline once more (#1491).

A GM (``POST /sessions/{id}/audio/reprocess``) or an administrator
(``POST /admin/sessions/{id}/audio/reprocess``) asks for it. It takes the
retry route's steps — the stored path validated, the status set to
processing, the length recovered from the tracks, and ``process_audio``
queued with ``replace_existing`` — for a session whose last run *succeeded*
as well as one that failed.

Nothing is lost: the pipeline records the new transcript and summary as
versions (``transcript_versions``, ``summary_versions``), so the ones showing
now can be put back. The retention clock does not restart:
``audio_processed_at`` is write-once (#791).

:func:`refusal` is the one statement of when it is refused, read by both
routes and by the session response, so the button a GM sees and the answer
the route gives cannot disagree. A recording test (D150) is never a session,
so neither route can reach one.
"""

from __future__ import annotations

import logging
import math
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.session import AudioProcessingStatus, Session

logger = logging.getLogger(__name__)

NO_RECORDING = "There is no recording to process again."
DELETED = "The recording has been deleted, so it can't be processed again."
IN_BIN = "The recording is in the bin. Take it out of the bin to process it again."
PROCESSING = "This recording is already being processed."
APPROVED = "This session is approved. Withdraw the approval to process it again."
ROOM = (
    "A recording from one microphone can't be processed again. "
    "Name its voices again to write a new summary."
)
TRANSCRIPT_IN_BIN = (
    "The transcript is in the bin. Take it out of the bin to process the "
    "recording again."
)
FILES_MISSING = "The recording's files can't be found, so it can't be processed again."

#: How long processing takes against the recording's length, when this
#: session has never been timed: session 17's 94 minutes took about 36.
_SECONDS_PER_RECORDED_SECOND = 0.4


def refusal(session: Session) -> str | None:
    """Why Process again is refused for *session*, or None when it is allowed.

    From the row alone, so a session response can answer it without touching
    the disk; the route also checks that the files are there.
    """
    state = session.audio_processing_status
    if getattr(session, "recording_source", None) == "room":
        return ROOM
    if state == AudioProcessingStatus.approved:
        return DELETED
    if state == AudioProcessingStatus.trashed or session.audio_trashed_at:
        return IN_BIN
    if not session.audio_file_path or state is None:
        return NO_RECORDING
    if state == AudioProcessingStatus.processing:
        return PROCESSING
    if session.content_approved_at is not None:
        return APPROVED
    if session.transcript_trashed_at is not None:
        return TRANSCRIPT_IN_BIN
    return None


async def estimate_minutes(db: AsyncSession, session: Session) -> int | None:
    """About how long processing this recording again takes, in minutes.

    The last run of this session's own audio when there was one, else a ratio
    of the recording's length; rounded up to five minutes. None when neither
    is known.
    """
    from app.models.session_usage import SessionUsage

    seconds = await db.scalar(
        select(SessionUsage.wall_clock_seconds)
        .where(SessionUsage.session_id == session.id)
        .order_by(SessionUsage.started_at.desc())
        .limit(1)
    )
    if not seconds and session.recorded_seconds:
        seconds = session.recorded_seconds * _SECONDS_PER_RECORDED_SECOND
    if not seconds:
        return None
    return max(5, 5 * math.ceil(float(seconds) / 300))


async def start(
    db: AsyncSession,
    session: Session,
    *,
    actor_id: uuid.UUID,
    event: str,
    description: str,
) -> None:
    """Queue *session*'s audio for processing again, or raise ``ValueError``.

    The ``ValueError`` carries the sentence a GM reads. Audits as *event*,
    commits, then queues — the same order as the retry route, so a worker that
    picks the job up straight away finds the status already ``processing``.
    """
    from app.enqueue import enqueue
    from app.models.campaign import Campaign
    from app.services import audit_service
    from app.services.audio_path_service import validate_audio_path
    from app.services.audio_service import derive_session_duration
    from app.tasks.reminder_tasks import process_audio

    reason = refusal(session)
    if reason is not None:
        raise ValueError(reason)
    try:
        audio_path = validate_audio_path(
            session.audio_file_path, require_exists=True, require_directory=True
        )
    except ValueError:
        raise ValueError(FILES_MISSING) from None

    session.audio_processing_status = AudioProcessingStatus.processing
    session.audio_processing_started_at = datetime.now(timezone.utc)
    session.audio_processing_error = None
    session.audio_file_path = str(audio_path)
    await audit_service.log_event(
        db,
        event=event,
        description=description,
        actor_id=actor_id,
        target_type="session",
        target_id=str(session.id),
        campaign_id=session.campaign_id,
    )
    await db.commit()

    campaign = await db.get(Campaign, session.campaign_id)
    guild_id = (campaign.guild_id or "") if campaign else ""
    channel_id = (campaign.notification_channel_id or "") if campaign else ""

    # Recovered from the tracks, as on a retry, so the duration invariants run
    # (#421).
    duration_seconds = derive_session_duration(audio_path)
    if not duration_seconds:
        logger.warning(
            "reprocess: could not size session %s from its audio; the track and "
            "transcript coverage guards will not run",
            session.id,
        )

    await enqueue(
        process_audio,
        str(session.id),
        str(audio_path),
        guild_id,
        channel_id,
        duration_seconds,
        # replace_existing: replacing the transcript and summary is the point,
        # and both are kept as versions first (#397, #1491).
        True,
    )
