"""When trashed audio actually disappears — computed in exactly one place (#402).

Audio reaches deletion only through the trash now (#427), and the interval
between being trashed and being removed is the last window in which a recording
can still be saved. Three callers need to agree on when that window closes: the
admin recordings list, the GM-facing session detail, and the task that warns
before it does.

The arithmetic was already inline in the admin router, and the sweeper derives
the same boundary from the other direction (rows whose ``audio_trashed_at`` is
older than a cutoff). A third copy in the warning task is how the countdown a
GM is shown drifts away from the moment the sweep actually fires — which is a
worse failure than having no countdown, because it is believed.
"""

import calendar
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable

from sqlalchemy import select

from app.models.session import AudioProcessingStatus, Session


def trash_purge_at(deleted_at: datetime | None, retention_days: int) -> datetime | None:
    """When a soft-deleted record becomes eligible for permanent deletion (#408).

    The same shape as :func:`permanent_deletion_at` and here for the same
    reason: the countdown a GM is shown and the moment the purge actually fires
    must come from one piece of arithmetic, or the number they are told drifts
    from the thing it describes — which is worse than showing no number,
    because it is believed.

    ``None`` for a record that is not deleted: no countdown, and nothing for the
    purge to consider. Never "delete it now".
    """
    if deleted_at is None:
        return None
    return deleted_at + timedelta(days=retention_days)


def permanent_deletion_at(
    session: Session, trash_retention_days: int
) -> datetime | None:
    """When this session's trashed audio becomes eligible for deletion.

    ``None`` when nothing is pending: the audio is not in the trash, or it is
    trashed without a timestamp (an older row, or one trashed by a path that
    predates the stamp). ``None`` means "no countdown to show" and, for the
    warning task, "nothing to warn about" — never "delete it now".
    """
    if session.audio_processing_status != AudioProcessingStatus.trashed:
        return None
    if session.audio_trashed_at is None:
        return None
    return session.audio_trashed_at + timedelta(days=trash_retention_days)


# ── What a retention window catches — the sweep and its preview (#778) ─────────
#
# The nightly ``enforce_retention`` sweep and the campaign's retention preview
# ask the same question: *given this policy, which sessions lose their audio,
# and which lose their transcript?* The sweep acts on the answer; the preview
# shows it to a GM before they save a shorter window. They share the functions
# below and nothing else decides it, because a preview that can disagree with
# the sweep is worse than no preview: it is the sentence in front of deleting
# people's recorded voices, and it is believed.
#
# Only the two *policy-driven* passes are here. The sweep's first pass — the
# grace period for audio that is already in the trash — does not read the
# campaign's policy at all, so no retention change can add to or take from it.


def retention_now() -> datetime:
    """The instant a retention window is measured back from.

    One function, read by both the sweep and the preview, so a test can pin
    the clock for both at once and prove they agree at the same instant.
    """
    return datetime.now(timezone.utc)


def subtract_months(dt: datetime, months: int) -> datetime:
    """Return ``dt`` shifted back ``months`` calendar months (clamped day)."""
    month_index = dt.month - 1 - months
    year = dt.year + month_index // 12
    month = month_index % 12 + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def audio_retention_anchor(session: Session) -> datetime | None:
    """When an audio retention window starts counting for this session.

    Processing-complete for a processed session; the last update for a run
    whose processing failed (which never set ``transcript_updated_at``).
    ``None`` for anything else — still uploading, say — which no window
    catches.
    """
    if session.transcript_updated_at is not None:
        return session.transcript_updated_at
    if (
        session.audio_processing_status == AudioProcessingStatus.failed
        and session.updated_at is not None
    ):
        return session.updated_at
    return None


def transcribed_successfully(session: Session) -> bool:
    """Is this the state ``process_audio``'s success path leaves a session in?

    That path writes the transcript, stamps ``transcript_updated_at`` and sets
    the status to ``ready`` — and it is exactly there, and only there, that
    ``apply_post_processing_audio_retention`` bins the audio under
    ``trash_after_processing``. So this is "the audio the post-processing step
    would have binned, had the mode been set at the time".

    Both halves are needed. ``ready`` alone is also what an administrator's
    restore from the bin leaves, and that bin can hold a *failed* run's audio
    (pass 2 of the sweep bins those after the window) — which has no
    ``transcript_updated_at`` and must stay out of this. A failed or
    unfinished run (``failed``, ``processing``) is never ``ready``.
    """
    return (
        session.audio_processing_status == AudioProcessingStatus.ready
        and session.transcript_updated_at is not None
    )


def audio_window_catches(session: Session, policy: dict, now: datetime) -> bool:
    """Would this policy move this session's audio to the trash at *now*?

    Only audio still on disk and **not already in the trash**: trashed audio
    belongs to the grace-period pass, not to the window (#427) — otherwise a
    recording trashed today whose window had already elapsed would lose its
    grace on the next Beat tick. ``retain_indefinitely`` catches nothing.

    ``trash_after_processing`` catches **every already-transcribed recording at
    once, with no window** (the owner's decision, 2026-09-23, #778): choosing
    the mode says "don't keep audio", and the success path already bins each
    new one the moment its transcript is written — so this reaches the backlog
    transcribed under another mode, which used to wait out ``audio_days``.
    "Already transcribed" is :func:`transcribed_successfully`, the success
    path's own state. Anything else — a failed run kept so it can be
    reprocessed, above all — keeps exactly what it had before: swept after
    ``audio_days``, like a ``retain_days`` window.
    """
    from app.services.settings_service import (
        AUDIO_RETENTION_RETAIN_INDEFINITELY,
        AUDIO_RETENTION_TRASH_AFTER_PROCESSING,
    )

    if not session.audio_file_path:
        return False
    if session.audio_processing_status == AudioProcessingStatus.trashed:
        return False
    mode = policy["audio_mode"]
    if mode == AUDIO_RETENTION_RETAIN_INDEFINITELY:
        return False
    if mode == AUDIO_RETENTION_TRASH_AFTER_PROCESSING:
        if transcribed_successfully(session):
            return True
    anchor = audio_retention_anchor(session)
    if anchor is None:
        return False
    return anchor < now - timedelta(days=policy["audio_days"])


def transcript_window_catches(session: Session, policy: dict, now: datetime) -> bool:
    """Would this policy clear this session's transcript at *now*?

    Only a session that still has transcript text: the sweep selects on the
    column, and clears the structured rows alongside it.
    """
    from app.services.settings_service import TRANSCRIPT_RETENTION_RETAIN_MONTHS

    if session.transcript is None or session.transcript_updated_at is None:
        return False
    if policy["transcript_mode"] != TRANSCRIPT_RETENTION_RETAIN_MONTHS:
        return False
    return session.transcript_updated_at < subtract_months(
        now, policy["transcript_months"]
    )


@dataclass
class RetentionCatch:
    """The sessions a retention policy reaches, per side."""

    audio: list[Session] = field(default_factory=list)
    transcripts: list[Session] = field(default_factory=list)


async def select_retention_catch(
    db,
    *,
    now: datetime,
    policy_for: Callable[[object], Awaitable[dict]],
    campaign_id=None,
    skip_campaign_ids: frozenset | set = frozenset(),
) -> RetentionCatch:
    """Which sessions lose their audio, and which their transcript, at *now*.

    The one decision both callers make (#778):

    - ``enforce_retention`` passes every campaign's **effective** policy
      (``get_effective_retention``, clamped to the instance cap) and the ids
      of campaigns in the trash, whose sessions nothing may touch while they
      can still be restored whole (#405). It then trashes the audio and clears
      the transcripts this returns.
    - The retention preview passes one campaign and the policy a GM has
      *typed* — resolved and clamped by the same
      ``settings_service.effective_retention_from`` — and shows the result.

    ``policy_for`` is awaited with a session's ``campaign_id`` and returns the
    policy dict for it. Selecting never changes anything.
    """
    audio_query = select(Session).where(Session.audio_file_path.isnot(None))
    transcript_query = select(Session).where(
        Session.transcript.isnot(None),
        Session.transcript_updated_at.isnot(None),
    )
    if campaign_id is not None:
        audio_query = audio_query.where(Session.campaign_id == campaign_id)
        transcript_query = transcript_query.where(Session.campaign_id == campaign_id)

    catch = RetentionCatch()

    for session in (await db.execute(audio_query)).scalars().all():
        if session.campaign_id in skip_campaign_ids:
            continue
        if audio_window_catches(session, await policy_for(session.campaign_id), now):
            catch.audio.append(session)

    for session in (await db.execute(transcript_query)).scalars().all():
        if session.campaign_id in skip_campaign_ids:
            continue
        if transcript_window_catches(
            session, await policy_for(session.campaign_id), now
        ):
            catch.transcripts.append(session)

    return catch
