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

from sqlalchemy import func, select

from app.models.session import AudioProcessingStatus, Session

# How much notice a GM gets before a recording is permanently removed (#402).
# Long enough to survive a weekend and most of a working week, because the
# scenario this exists for is a GM who is away — a warning that lands after
# they have already stopped looking is the same as no warning.
AUDIO_DELETION_WARNING_LEAD_DAYS = 3


def _with_notice(due_at: datetime, warned_at: datetime | None) -> datetime:
    """*due_at*, moved back if its warning went out late (#1589).

    The warning promises :data:`AUDIO_DELETION_WARNING_LEAD_DAYS` days, and the
    date can come closer than that without anybody being told: an administrator
    shortens the grace, or the campaign spends the last days in the trash. The
    promise wins. The warning task runs once a day, so one sent up to a day
    into its window is on time and moves nothing.
    """
    if warned_at is None:
        return due_at
    lead = timedelta(days=AUDIO_DELETION_WARNING_LEAD_DAYS)
    if due_at - warned_at >= lead - timedelta(days=1):
        return due_at
    return warned_at + lead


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
    return _with_notice(
        session.audio_trashed_at + timedelta(days=trash_retention_days),
        session.audio_deletion_warned_at,
    )


def audio_deletion_due(
    session: Session, trash_retention_days: int, now: datetime
) -> bool:
    """May the sweep delete this session's trashed audio at *now*?

    Its date has passed **and** its GMs were warned (#1589). The warning is a
    condition, not a courtesy: the sweep and the warning are separate tasks,
    and whichever ran first used to decide whether anybody was told.
    """
    at = permanent_deletion_at(session, trash_retention_days)
    return at is not None and session.audio_deletion_warned_at is not None and at < now


# ── A transcript in the bin (#680) ────────────────────────────────────────────
#
# An expired transcript goes to the bin before it is destroyed, as audio has
# since #427. "In the bin" is one stamp, ``Session.transcript_trashed_at``: the
# words are still in ``sessions.transcript`` and ``transcript_segments`` (so a
# restore is whole, and nothing has to be copied anywhere), and every reader
# asks :func:`readable_transcript` instead of the column, so a transcript in the
# bin is served to nobody, found by no search and sent to no model. The two
# things that must still reach the stored words read the column itself, on
# purpose: the sweep that finally destroys them, and a member erase, which a
# bin must never be a way round.


def transcript_in_bin(session: Session) -> bool:
    """Has the retention sweep put this session's transcript in the bin?"""
    return session.transcript_trashed_at is not None


def readable_transcript(session: Session) -> str | None:
    """The transcript a reader may have: ``None`` while it is in the bin.

    Every reader that serves the transcript, searches it, cites it or hands it
    to a model goes through this, so "in the bin" means the same thing
    everywhere. It does not mean "gone" — see :func:`transcript_in_bin`.
    """
    if transcript_in_bin(session):
        return None
    return session.transcript


def transcript_permanent_deletion_at(
    session: Session, trash_retention_days: int
) -> datetime | None:
    """When this session's binned transcript becomes eligible for destruction.

    The same shape, and the same grace, as :func:`permanent_deletion_at`: the
    date a GM is shown, the warning's deadline and the sweep's cutoff are one
    piece of arithmetic. ``None`` when the transcript is not in the bin —
    never "delete it now".
    """
    if session.transcript_trashed_at is None:
        return None
    return _with_notice(
        session.transcript_trashed_at + timedelta(days=trash_retention_days),
        session.transcript_deletion_warned_at,
    )


def transcript_deletion_due(
    session: Session, trash_retention_days: int, now: datetime
) -> bool:
    """:func:`audio_deletion_due`, for a transcript in the bin."""
    at = transcript_permanent_deletion_at(session, trash_retention_days)
    return (
        at is not None
        and session.transcript_deletion_warned_at is not None
        and at < now
    )


# ── What a retention window catches — the sweep and its preview (#778) ─────────
#
# The nightly ``enforce_retention`` sweep and the campaign's retention preview
# ask the same question: *given this policy, which sessions' audio goes to the
# bin, and which sessions' transcripts?* The sweep acts on the answer; the preview
# shows it to a GM before they save a shorter window. They share the functions
# below and nothing else decides it, because a preview that can disagree with
# the sweep is worse than no preview: it is the sentence in front of deleting
# people's recorded voices, and it is believed.
#
# Only the two *policy-driven* passes are here. The sweep's grace passes — for
# audio and for transcripts already in the bin — are not a selection a GM
# previews: audio's does not read the campaign's policy at all, and the
# transcripts' reads it only to let a transcript back out (#680).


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


def first_processed_at(session: Session) -> datetime | None:
    """When this session's content was made: its first successful processing.

    The clock both retention windows count from (#791, the owner's R1).
    ``audio_processed_at`` is write-once — stamped the first time
    ``process_audio`` saves a transcript, before its summary (#1607) — so neither a member erase nor a
    reprocess moves it. Anchoring on ``transcript_updated_at``, which both of
    those rewrite, meant erasing one member from a session restarted the clock
    on everybody else's audio and words in it: a privacy control that caused
    more to be kept.

    Falls back to ``transcript_updated_at`` only for a row that has a
    transcript but was never stamped — one imported from an export written
    before the column existed. That is the best date such a row carries, and
    the alternative, no anchor, would keep its transcript for ever. The
    migration backfilled every existing row, so nothing else reaches the
    fallback. ``None`` means never successfully processed.
    """
    if session.audio_processed_at is not None:
        return session.audio_processed_at
    return session.transcript_updated_at


def in_flight(session: Session) -> bool:
    """Is this session's audio being processed right now? Never caught (#791).

    A reprocess runs in ``processing`` while still carrying its earlier run's
    dates, so without this the sweep could bin the audio out from under the
    run that is reading it, and clear the transcript it is about to replace.
    Whatever its dates, a session in flight waits for the run to land: its
    windows are measured again the next night. A run that dies is moved to
    ``failed`` by the stale-processing sweep, and is then caught as any failed
    run is — so this cannot hold audio for ever.
    """
    return session.audio_processing_status == AudioProcessingStatus.processing


def audio_retention_anchor(session: Session) -> datetime | None:
    """When an audio retention window starts counting for this session.

    The first successful processing for a processed session
    (:func:`first_processed_at`); for a run whose processing has only ever
    failed, when its audio was first received (``audio_received_at``, #798).
    Both are write-once. ``updated_at`` is the last fallback, for a failed row
    carrying neither (one imported from an older export): it moves on any
    write to the row, so it is never preferred. ``ready`` without a processing
    date is a failed run too, restored from the bin before #1589, and used to be
    kept for ever. ``None`` for anything else — still uploading, say — which no
    window catches.
    """
    processed_at = first_processed_at(session)
    if processed_at is not None:
        return processed_at
    if session.audio_processing_status in (
        AudioProcessingStatus.failed,
        AudioProcessingStatus.ready,
    ):
        if session.audio_received_at is not None:
            return session.audio_received_at
        if session.updated_at is not None:
            return session.updated_at
    return None


def transcribed_successfully(session: Session) -> bool:
    """Is this the state ``process_audio``'s success path leaves a session in?

    That path saves the transcript, stamping ``audio_processed_at`` (the first
    time) and ``transcript_updated_at``, then writes the summary and sets the
    status to ``ready``. A run whose summary failed has the stamps and is
    ``failed`` (#1607).
    Nothing bins audio at that point any more (#834): under
    ``trash_after_approval`` this is "the audio waiting on the GM's approval",
    which :func:`audio_window_catches` only catches once
    ``Session.content_approved_at`` is set or the instance's limit is reached.

    Both halves are needed. Until #1589 an administrator's restore from the bin
    left ``ready`` on everything, a *failed* run's audio included, and rows like
    that still exist: they were never processed successfully and must stay out
    of this. A failed or unfinished run (``failed``, ``processing``) is never
    ``ready``.

    Keyed on :func:`first_processed_at` since #791. That is not a change of
    meaning: the stamp is only ever set alongside ``transcript_updated_at``
    (when a transcript is saved, or copied from it by the migration), and neither is
    ever cleared, so one is present exactly when the other is.
    """
    return (
        session.audio_processing_status == AudioProcessingStatus.ready
        and first_processed_at(session) is not None
    )


def audio_expires_at(session: Session, policy: dict) -> datetime | None:
    """The moment this policy's window puts this session's audio in the bin.

    The date :func:`audio_window_catches` acts on, as a date: the sweep catches
    a session exactly when this is set and is earlier than *now* (#872). The
    admin recordings list reads it so "kept until 23 November" is the day the
    sweep acts and not a second piece of arithmetic that drifts from it.

    ``None`` when no window will ever catch it: no audio on disk, a run in
    flight, audio already in the bin (the grace pass owns that), a policy that
    keeps audio for good, or one with no anchor to count from. Under
    ``trash_after_approval`` an approved, successfully transcribed recording is
    due at its approval (the sweep catches it at once). One nobody has approved
    is due when it reaches the instance's limit in days, and never when the
    instance sets none (D414).
    """
    from app.services.settings_service import (
        AUDIO_RETENTION_RETAIN_INDEFINITELY,
        AUDIO_RETENTION_TRASH_AFTER_APPROVAL,
    )

    if not session.audio_file_path:
        return None
    if in_flight(session):
        return None
    if session.audio_processing_status == AudioProcessingStatus.trashed:
        return None
    mode = policy["audio_mode"]
    if mode == AUDIO_RETENTION_RETAIN_INDEFINITELY:
        return None
    if mode == AUDIO_RETENTION_TRASH_AFTER_APPROVAL and transcribed_successfully(
        session
    ):
        if session.content_approved_at is not None:
            return session.content_approved_at
        days = policy.get("audio_cap_days")
    else:
        days = policy["audio_days"]
    anchor = audio_retention_anchor(session)
    if anchor is None or days is None:
        return None
    return anchor + timedelta(days=days)


def audio_window_catches(session: Session, policy: dict, now: datetime) -> bool:
    """Would this policy move this session's audio to the trash at *now*?

    Only audio still on disk and **not already in the trash**: trashed audio
    belongs to the grace-period pass, not to the window (#427) — otherwise a
    recording trashed today whose window had already elapsed would lose its
    grace on the next Beat tick. ``retain_indefinitely`` catches nothing.

    ``trash_after_approval`` catches **every already-approved recording at
    once, with no window** (the owner's decision, 2026-09-26, #834): choosing
    the mode says "don't keep audio past the GM's sign-off", and the approval
    endpoint already bins each new one the moment it is approved — so this
    reaches only the backlog approved under another mode, or approved before
    the sweep next ran. A successfully transcribed recording nobody has
    approved yet stays until then, unless the instance sets a limit in days:
    that is the longest any audio is kept, approved or not (D414, #1590).

    A run that only ever *failed* (never ``transcribed_successfully``) is not
    "waiting on approval" — nothing will ever approve it — so it falls through
    to the generic window below and keeps its usual ``audio_days`` debug grace,
    exactly as it did before #834, so it can still be reprocessed.

    A session whose audio is being processed is never caught (#791), whatever
    its dates: see :func:`in_flight`.
    """
    from app.services.settings_service import AUDIO_RETENTION_TRASH_AFTER_APPROVAL

    expires_at = audio_expires_at(session, policy)
    if expires_at is None:
        return False
    if (
        policy["audio_mode"] == AUDIO_RETENTION_TRASH_AFTER_APPROVAL
        and transcribed_successfully(session)
        and session.content_approved_at is not None
    ):
        return True  # due at its approval; no window to wait out
    return expires_at < now


def transcript_window_elapsed(session: Session, policy: dict, now: datetime) -> bool:
    """Is this session's transcript older than this policy keeps one, at *now*?

    The window alone: whether the transcript is already in the bin, and whether
    a run is in flight, are the callers' questions. Two callers ask it —
    :func:`transcript_window_catches`, for a transcript that is not in the bin
    yet, and the sweep, which lets a transcript back **out** of the bin when
    its campaign's window has been lengthened so that this is no longer true
    (#680). The window counts from :func:`first_processed_at` — the same anchor
    as the audio's, so an erase or a reprocess restarts neither (#791).
    """
    from app.services.settings_service import TRANSCRIPT_RETENTION_RETAIN_MONTHS

    if session.transcript is None:
        return False
    anchor = first_processed_at(session)
    if anchor is None:
        return False
    if policy["transcript_mode"] != TRANSCRIPT_RETENTION_RETAIN_MONTHS:
        return False
    return anchor < subtract_months(now, policy["transcript_months"])


def transcript_window_catches(session: Session, policy: dict, now: datetime) -> bool:
    """Would this policy move this session's transcript to the bin at *now*?

    Only a session that still has transcript text, and whose transcript is
    **not already in the bin**: a binned transcript belongs to the grace-period
    pass, not to the window, exactly as trashed audio does (#427) — otherwise
    the sweep would re-stamp it every night and its grace would never end.
    A session in flight is never caught, since a reprocess is about to rewrite
    this transcript. The window itself is :func:`transcript_window_elapsed`.
    """
    if session.transcript is None:
        return False
    if transcript_in_bin(session):
        return False
    if in_flight(session):
        return False
    return transcript_window_elapsed(session, policy, now)


def never_sent(session: Session) -> bool:
    """Is this trashed or restored audio an in-person recording nobody finished?

    The sweep gives such a session a path and a status so that it can go
    through the trash (#1590), but it was never sent to be transcribed, so out
    of the trash it goes back to having neither.
    """
    return (
        session.recording_source == "room"
        and session.audio_received_at is None
        and session.audio_processed_at is None
        and session.transcript is None
    )


async def _unfinished_room_recordings(
    db, *, campaign_id=None, session_id=None
) -> list[tuple[Session, datetime]]:
    """In-person recordings that were started and never sent (#1590).

    Parts are uploaded as they are recorded, before the GM presses Finish, and
    until then the session has no status and no audio path. A closed tab
    therefore left voices on the server that no window could see. Each comes
    with when its last part was recorded.
    """
    from app.models.room_recording import RoomRecordingPart

    last = (
        select(
            RoomRecordingPart.session_id,
            func.max(
                func.coalesce(RoomRecordingPart.closed_at, RoomRecordingPart.created_at)
            ).label("at"),
        )
        .group_by(RoomRecordingPart.session_id)
        .subquery()
    )
    query = (
        select(Session, last.c.at)
        .join(last, last.c.session_id == Session.id)
        .where(
            Session.audio_processing_status.is_(None),
            Session.audio_file_path.is_(None),
            Session.transcript.is_(None),
        )
    )
    if campaign_id is not None:
        query = query.where(Session.campaign_id == campaign_id)
    if session_id is not None:
        query = query.where(Session.id == session_id)
    return [(row[0], row[1]) for row in (await db.execute(query)).all()]


def _unfinished_expired(last_part_at: datetime, policy: dict, now: datetime) -> bool:
    """The same number of days a failed run gets, counted from its last part.

    Nobody will ever approve it, so under ``trash_after_approval`` it is
    treated as a failed run is.
    """
    from app.services.settings_service import AUDIO_RETENTION_RETAIN_INDEFINITELY

    if policy["audio_mode"] == AUDIO_RETENTION_RETAIN_INDEFINITELY:
        return False
    return last_part_at + timedelta(days=policy["audio_days"]) < now


async def audio_is_caught(db, session: Session, policy: dict, now: datetime) -> bool:
    """:func:`select_retention_catch`'s audio side, asked of one session.

    For the sweep, which asks again once it holds the row's lock (#1588), and
    for a restore, which says whether the audio will go straight back.
    """
    if audio_window_catches(session, policy, now):
        return True
    return any(
        _unfinished_expired(at, policy, now)
        for _, at in await _unfinished_room_recordings(db, session_id=session.id)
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
    """Which sessions' audio, and which sessions' transcripts, go to the bin at *now*.

    The one decision both callers make (#778):

    - ``enforce_retention`` passes every campaign's **effective** policy
      (``get_effective_retention``, clamped to the instance cap) and the ids
      of campaigns in the trash, whose sessions nothing may touch while they
      can still be restored whole (#405). It then puts the audio and the
      transcripts this returns in their bins (#427, #680); neither is
      destroyed until the bin's grace has also passed.
    - The retention preview passes one campaign and the policy a GM has
      *typed* — resolved and clamped by the same
      ``settings_service.effective_retention_from`` — and shows the result.

    ``policy_for`` is awaited with a session's ``campaign_id`` and returns the
    policy dict for it. Selecting never changes anything.
    """
    # Coarse prefilters only; the functions above decide. The transcript side
    # no longer filters on a date column, because its anchor is
    # :func:`first_processed_at`, which reads two.
    audio_query = select(Session).where(Session.audio_file_path.isnot(None))
    transcript_query = select(Session).where(
        Session.transcript.isnot(None), Session.transcript_trashed_at.is_(None)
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

    for session, last_part_at in await _unfinished_room_recordings(
        db, campaign_id=campaign_id
    ):
        if session.campaign_id in skip_campaign_ids:
            continue
        if _unfinished_expired(
            last_part_at, await policy_for(session.campaign_id), now
        ):
            catch.audio.append(session)

    for session in (await db.execute(transcript_query)).scalars().all():
        if session.campaign_id in skip_campaign_ids:
            continue
        if transcript_window_catches(
            session, await policy_for(session.campaign_id), now
        ):
            catch.transcripts.append(session)

    return catch
