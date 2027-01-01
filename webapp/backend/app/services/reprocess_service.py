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

from fastapi import HTTPException, status as http_status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import ai_use, recording_runs
from app.models.session import AudioProcessingStatus, Session

logger = logging.getLogger(__name__)

NO_RECORDING = "There is no recording to transcribe again."
DELETED = "The recording has been deleted, so it can't be transcribed again."
IN_BIN = (
    "The recording is in the trash. Restore it from the trash to transcribe it again."
)
PROCESSING = "This recording is already being processed."
APPROVED = "This session is approved. Withdraw the approval first."
ROOM = (
    "A recording from one microphone can't be transcribed again. "
    "Name its voices again to write a new summary."
)
TRANSCRIPT_IN_BIN = "The transcript is in the trash. Restore it from the trash first."
FILES_MISSING = (
    "The recording's files can't be found, so it can't be transcribed again."
)

NOT_FAILED = (
    "Wayside Table retries only audio that failed to process. Load the page again "
    "to see where this one is."
)
NOT_STUCK = "This recording isn't stuck, so there is nothing to stop."
STOPPED = "An administrator stopped processing this recording."
NO_SUMMARY = "This session has no summary yet."
NO_TRANSCRIPT = "This session has no transcript to write a summary from."
REWRITING = "The summary is being rewritten now. Wait until that is done."
SUMMARY_FAILED = (
    "The recording's last run failed. Choose Try again under The recording."
)
SUMMARY_NEEDS_RECORDING = (
    "The recording is no longer on this server, and a new summary needs it to "
    "know who was speaking."
)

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


def summary_refusal(session: Session) -> str | None:
    """Why a new summary can't be written from *session*'s transcript, or None.

    For a session that has a summary. One without is still being made: its
    recording is processed, or its voices are named, first.
    """
    from app.services import summary_recompose_service

    if session.audio_processing_status == AudioProcessingStatus.processing:
        return PROCESSING
    if summary_recompose_service.is_in_flight(session):
        return REWRITING
    if session.content_approved_at is not None:
        return APPROVED
    if session.transcript_trashed_at is not None:
        return TRANSCRIPT_IN_BIN
    if not (session.transcript or "").strip():
        return NO_TRANSCRIPT
    if not (session.summary or "").strip():
        return NO_SUMMARY
    if session.audio_processing_status == AudioProcessingStatus.failed:
        return SUMMARY_FAILED
    if (
        session.audio_processing_status != AudioProcessingStatus.ready
        or not session.audio_file_path
    ):
        return SUMMARY_NEEDS_RECORDING
    return None


async def transcript_edited(db: AsyncSession, session: Session) -> bool:
    """Has a GM changed the transcript since the events were found in it (#1868)?

    An edit moves neither the events nor the summary. A rewrite from the events
    doesn't read the transcript, so the run that counts is the newest that did.
    Put back to the text that run read, it is not edited.
    """
    from app.models.session_beat import SummarisationRun
    from app.models.session_transcript_version import (
        SOURCE_GM_EDIT,
        SessionTranscriptVersion as Version,
    )
    from app.models.text_version import SOURCE_PUT_BACK

    if not (session.transcript or "").strip() or session.transcript_trashed_at:
        return False
    read_at = await db.scalar(
        select(SummarisationRun.created_at)
        .where(
            SummarisationRun.session_id == session.id,
            SummarisationRun.recomposed_from_run_id.is_(None),
        )
        .order_by(SummarisationRun.created_at.desc())
        .limit(1)
    )
    if read_at is None:
        return False
    changed = await db.scalar(
        select(Version.id)
        .where(
            Version.session_id == session.id,
            Version.source.in_((SOURCE_GM_EDIT, SOURCE_PUT_BACK)),
            Version.created_at > read_at,
        )
        .limit(1)
    )
    if changed is None:
        return False
    was = await db.scalar(
        select(Version.text)
        .where(Version.session_id == session.id, Version.created_at <= read_at)
        .order_by(Version.created_at.desc(), Version.id.desc())
        .limit(1)
    )
    return was != session.transcript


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
    summary_only: bool = False,
) -> None:
    """Queue *session*'s audio for processing again, or raise ``ValueError``.

    *summary_only* writes the summary again from the transcript there is.

    The ``ValueError`` carries the sentence a GM reads. Audits as *event*,
    commits, then queues — the same order as the retry route, so a worker that
    picks the job up straight away finds the status already ``processing``.
    """
    from app.enqueue import enqueue
    from app.services import audit_service
    from app.services.audio_path_service import validate_audio_path

    reason = summary_refusal(session) if summary_only else refusal(session)
    if reason is not None:
        raise ValueError(reason)
    try:
        audio_path = validate_audio_path(
            session.audio_file_path, require_exists=True, require_directory=True
        )
    except ValueError:
        raise ValueError(
            SUMMARY_NEEDS_RECORDING if summary_only else FILES_MISSING
        ) from None
    duration_seconds = _recording_length(session, audio_path)
    await ai_use.recording_button(
        db,
        session,
        actor_id=actor_id,
        transcribe=not summary_only,
        seconds=duration_seconds,
    )

    previous = snapshot(session)
    session.audio_processing_status = AudioProcessingStatus.processing
    session.audio_processing_started_at = datetime.now(timezone.utc)
    session.audio_processing_error = None
    session.audio_processing_from_transcript = summary_only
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

    if summary_only and session.recording_source == "room":
        send = _room_job(session, enqueue, summary_only=True)
    else:
        send = await _process_audio_job(
            db,
            session,
            audio_path,
            duration_seconds,
            enqueue,
            **({"from_transcript": True} if summary_only else {}),
        )
    await publish(
        db,
        session,
        previous,
        send,
        "summarize the transcript again"
        if summary_only
        else "transcribe the recording again",
    )


async def stop(
    db: AsyncSession,
    session: Session,
    *,
    actor_id: uuid.UUID,
    event: str,
    description: str,
) -> None:
    """Stop a run that is stuck, or raise ``ValueError``. The recording stays,
    and the session is failed, so anyone who may can start it again. A worker
    that has the run after all finds out before it saves anything."""
    from app.services import audit_service, provider_slots

    if not recording_runs.is_stuck(session):
        raise ValueError(NOT_STUCK)
    session.audio_processing_status = AudioProcessingStatus.failed
    session.audio_processing_error = STOPPED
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
    await provider_slots.clear_session_wait(str(session.id))


def _recording_length(session: Session, audio_path) -> int:
    """The recording's length from its tracks, so the duration invariants run
    on a second attempt too (#421)."""
    from app.services.transcript_assembly import derive_session_duration

    seconds = derive_session_duration(audio_path)
    if not seconds:
        logger.warning(
            "reprocess: could not size session %s from its audio; the track and "
            "transcript coverage guards will not run",
            session.id,
        )
    return seconds


async def _process_audio_job(
    db: AsyncSession, session: Session, audio_path, duration_seconds, enqueue, **kwargs
):
    """The ``process_audio`` publish for *session*, ready for :func:`publish`."""
    from app.models.campaign import Campaign
    from app.tasks.recording_tasks import process_audio

    campaign = await db.get(Campaign, session.campaign_id)
    guild_id = (campaign.guild_id or "") if campaign else ""
    channel_id = (campaign.notification_channel_id or "") if campaign else ""

    async def send() -> None:
        await enqueue(
            process_audio,
            str(session.id),
            str(audio_path),
            guild_id,
            channel_id,
            duration_seconds,
            # replace_existing: replacing the transcript and summary is the
            # point, and both are kept as versions first (#397, #1491).
            True,
            run=recording_runs.name_of(session),
            **ai_use.from_admin(),
            **kwargs,
        )

    return send


def _room_job(session: Session, enqueue, *, summary_only: bool):
    """The publish for a room recording, whose two halves are two tasks (#1606)."""
    from app.tasks.room_tasks import process_room_audio, summarise_session

    task = summarise_session if summary_only else process_room_audio
    from_admin = ai_use.from_admin()

    async def send() -> None:
        await enqueue(
            task, str(session.id), run=recording_runs.name_of(session), **from_admin
        )

    return send


def snapshot(session: Session) -> tuple:
    """The processing state to go back to if a job can't be queued."""
    return (
        session.audio_processing_status,
        session.audio_processing_error,
        session.audio_processing_started_at,
        session.audio_processing_from_transcript,
    )


async def publish(
    db: AsyncSession, session: Session, previous: tuple, send, action: str
) -> None:
    """Queue a recording's job with *send*, or put *session* back and say so.

    The status is committed as ``processing`` before the job is queued, so a
    queue that is down would leave the session processing for hours with no way
    to press the button again (#1605). *previous* is :func:`snapshot`, taken
    before the change. Raises a 503 whose sentence names *action*.
    """
    session_id = session.id
    try:
        await send()
    except Exception as exc:
        logger.error(
            "could not queue the recording job for session %s: %s",
            session_id,
            type(exc).__name__,
        )
        (
            session.audio_processing_status,
            session.audio_processing_error,
            session.audio_processing_started_at,
            session.audio_processing_from_transcript,
        ) = previous
        await db.commit()
        raise HTTPException(
            status_code=http_status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                f"Wayside Table couldn't {action} just now. The recording is safe. "
                "Try again in a few minutes."
            ),
        ) from exc


async def retry(
    db: AsyncSession,
    session: Session,
    *,
    enqueue,
    actor_id: uuid.UUID | None = None,
    before_commit=None,
) -> None:
    """Try again after a failed run, for the GM's route and the admin's.

    Runs the half that failed, by the task that does it. A room recording has
    its own two tasks (#1606): ``process_audio`` looks for one track per person
    and finds none. A recording whose transcript was saved before the summary
    failed gets the summary only (#1607). *before_commit* is awaited just
    before the commit, for the admin route's audit entry.
    """
    from app.services.audio_path_service import validate_audio_path
    from app.tasks.recording_tasks import transcript_saved_by_run

    if session.audio_processing_status != AudioProcessingStatus.failed:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=NOT_FAILED,
        )
    if not session.audio_file_path:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="Wayside Table has no audio file for this session, so it can't retry.",
        )
    try:
        audio_path = validate_audio_path(
            session.audio_file_path, require_exists=True, require_directory=True
        )
    except ValueError as exc:
        logger.warning("retry: session %s: %s", session.id, exc)
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=(
                "This session's stored audio path isn't valid, so Wayside Table "
                "can't retry. Ask whoever runs this server to check its log."
            ),
        ) from exc

    # A retry writes a new summary, so it keeps Process again's two guards.
    if session.content_approved_at is not None:
        raise HTTPException(status_code=http_status.HTTP_409_CONFLICT, detail=APPROVED)
    if session.transcript_trashed_at is not None:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT, detail=TRANSCRIPT_IN_BIN
        )

    if session.recording_source == "room":
        resume = session.transcript_updated_at is not None
        send = _room_job(session, enqueue, summary_only=resume)

    else:
        # Asked before the clock restarts below: it is dated from this run.
        resume = await transcript_saved_by_run(db, session)
        send = await _process_audio_job(
            db,
            session,
            audio_path,
            _recording_length(session, audio_path),
            enqueue,
            **({"from_transcript": True} if resume else {}),
        )
    await ai_use.recording_button(db, session, actor_id=actor_id, transcribe=not resume)

    previous = snapshot(session)
    session.audio_processing_status = AudioProcessingStatus.processing
    session.audio_processing_started_at = datetime.now(timezone.utc)
    session.audio_processing_error = None
    session.audio_processing_from_transcript = resume
    session.audio_file_path = str(audio_path)
    if before_commit is not None:
        await before_commit()
    await db.commit()
    await publish(db, session, previous, send, "try this recording again")
