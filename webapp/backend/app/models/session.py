"""ORM models for game sessions and their scheduling lifecycle.

The Session model captures a single planned game event.  Its lifecycle is
driven by SchedulingMode and SessionStatus:

  vote      → proposed → (players vote) → confirmed
  direct    → confirmed  (immediately, no voting needed)
  tentative → proposed  → confirmed
  any       → cancelled  (at any proposed/confirmed stage)
  any       → completed  (manually set after the session occurs)

Reminder notifications are delivered by the poll_session_reminders beat task
and deduplicated by session_reminders_sent rows.
"""

import enum
import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    column,
    func,
    select,
    table,
    text,
)
from sqlalchemy import event, inspect as sa_inspect
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, column_property, mapped_column, relationship
from sqlalchemy.orm.base import NO_VALUE

from app.database import Base

# The table note, as ``Session.session_notes`` reads it (D97). A lightweight
# table rather than the ``SessionNote`` model, whose import would be circular;
# aliased so the subquery's name never meets a query's own join to
# ``session_notes``.
_TABLE_NOTE = table(
    "session_notes",
    column("session_id", UUID(as_uuid=True)),
    column("visibility", Text),
    column("content", Text),
).alias("table_note")


class AudioProcessingStatus(str, enum.Enum):
    """Lifecycle state of the audio file associated with a session."""

    processing = "processing"  # Celery task running
    ready = "ready"  # Transcript saved; MP3 on disk; awaiting GM approval
    failed = "failed"  # Processing error; MP3 on disk; can be retried
    trashed = "trashed"  # MP3 in trash; within grace-period
    approved = "approved"  # MP3 permanently deleted (terminal)


class LoreGenerationStatus(str, enum.Enum):
    """Lifecycle state of the async lore proposal generation for a session."""

    pending = "pending"  # Task queued, not yet started
    extracting = "extracting"  # Multi-pass: chunk extraction phase running
    matching = "matching"  # Multi-pass: per-category match phase running
    ready = "ready"  # Proposals saved; awaiting GM review
    failed = "failed"  # Generation error; can be retried


class SchedulingMode(str, enum.Enum):
    """How a session is scheduled and confirmed."""

    vote = "vote"  # Multiple candidate slots; players vote; GM confirms winner
    direct = "direct"  # Single slot; session is confirmed on creation
    tentative = "tentative"  # Single slot; stays proposed until GM manually confirms


class SessionStatus(str, enum.Enum):
    """Current lifecycle state of a session."""

    proposed = "proposed"  # Created but not yet confirmed
    confirmed = "confirmed"  # Time is locked in; reminders are scheduled
    in_progress = "in_progress"  # Session has started; not yet wrapped up
    completed = "completed"  # Session has taken place
    cancelled = "cancelled"  # Session will not happen


class Session(Base):
    """A single planned game session within a campaign."""

    __tablename__ = "sessions"

    # Composite index for the hot scheduling paths that filter on both columns:
    # the poll_session_reminders minute-loop and the bot upcoming-session endpoint
    # scan for confirmed sessions ordered/filtered by confirmed_time (see #96).
    __table_args__ = (
        CheckConstraint(
            "recording_source IS NULL OR recording_source IN ('discord', 'room')",
            name="ck_sessions_recording_source",
        ),
        Index(
            "ix_sessions_summary_search_vector",
            "summary_search_vector",
            postgresql_using="gin",
        ),
        Index(
            "ix_sessions_transcript_search_vector",
            "transcript_search_vector",
            postgresql_using="gin",
        ),
        Index("ix_sessions_status_confirmed_time", "status", "confirmed_time"),
        # Idempotency for recurring-series materialization: at most one session
        # per (series, occurrence date). Partial so it only constrains rows that
        # actually belong to a series and never the far larger set of ad-hoc
        # sessions where series_id IS NULL.
        Index(
            "uq_session_series_occurrence",
            "series_id",
            "series_occurrence_date",
            unique=True,
            postgresql_where=text("series_id IS NOT NULL"),
        ),
        CheckConstraint(
            "summary_recompose_status IN ('pending', 'done', 'failed')",
            name="ck_sessions_summary_recompose_status",
        ),
        # A session's number is its campaign's to give, once (#760, D86).
        UniqueConstraint("campaign_id", "number", name="uq_sessions_campaign_number"),
        CheckConstraint(
            "world_span_unit IS NULL OR world_span_unit IN ('hours', 'days')",
            name="ck_sessions_world_span_unit",
        ),
        # The in-world order the Storyline sorts by (#126, C11).
        Index("ix_sessions_world_start_sort", "world_start_sort"),
        Index("ix_sessions_world_end_sort", "world_end_sort"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
    )
    # "Session 14" (#760, D86): given when the session is created, from the
    # campaign's own counter, and never changed or reused afterwards. A
    # cancelled session keeps its number, so a campaign's sequence has gaps —
    # a number that skips is honest, one that shifts would contradict every
    # recap and wiki page that already cites it. Allocated by
    # ``app.services.session_numbering``; nothing else writes it.
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    scheduling_mode: Mapped[SchedulingMode] = mapped_column(
        SAEnum(SchedulingMode, name="schedulingmode"), nullable=False
    )
    status: Mapped[SessionStatus] = mapped_column(
        SAEnum(SessionStatus, name="sessionstatus"),
        nullable=False,
        server_default=text("'proposed'"),
    )
    confirmed_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    end_time: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # When the session began to be played (D116, lane 5, #731). Stamped once,
    # by whichever comes first: the GM starting the recording on a confirmed
    # session (``now``, and the session goes ``in_progress`` with it), or the
    # lifecycle poller flipping it at its confirmed time (the confirmed time,
    # which is when it was due, not the minute the poller happened to run).
    # Cleared when the session goes back to a vote, or moves to a time still to
    # come (#1636). NULL for a session
    # never played, and for sessions played before the column existed that
    # were not in progress when it arrived.
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # ── In the story (#126, design C4, C7, C14) ─────────────────────────────────
    # The day the session started in the campaign's world calendar, as the GM
    # picked it ({y, m, d, precision: "day", about: false}), how much time it
    # covered, and whether it ran past midnight (Q184 a). ``world_start_sort``
    # and ``world_end_sort`` are derived from the calendar and kept beside
    # them for ordering; every write of the calendar or of these recomputes
    # them (``app.services.world_calendar_service``). All NULL for a session
    # with no dates, and always NULL for a cancelled one.
    world_start: Mapped[dict | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    world_span_amount: Mapped[int | None] = mapped_column(Integer, nullable=True)
    world_span_unit: Mapped[str | None] = mapped_column(Text, nullable=True)
    world_past_midnight: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    world_start_sort: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    world_end_sort: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # The table note's text (D97), read-only. Every reader that knew the old
    # column — the session response, the bot's recap, the export — gets the
    # note anyone at the table can edit, without a query of its own. The column
    # itself was dropped by e9a0b1c2d3f4, and its text became the table note.
    # Written through ``session_note_service`` only: setting this attribute
    # changes nothing in the database.
    session_notes: Mapped[str | None] = column_property(
        select(_TABLE_NOTE.c.content)
        .where(
            _TABLE_NOTE.c.session_id == id,
            _TABLE_NOTE.c.visibility == "table",
        )
        .correlate_except(_TABLE_NOTE)
        .scalar_subquery()
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # Bumped on every UPDATE (SQLAlchemy issues it automatically whenever the
    # row is flushed with changes). Drives the iCal SEQUENCE / LAST-MODIFIED
    # in the per-user calendar feed (issue #107 Phase A) so subscribers refresh
    # on reschedule/cancel.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
    # Legacy: IDs of ETA-scheduled reminder tasks.  Reminders are now delivered
    # by the poll_session_reminders beat task, so nothing writes this column.
    celery_task_ids: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    # When the vote that is open now closes by itself (#1673); NULL when it
    # won't. ``poll_votes`` closes it then.
    vote_closes_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # When the vote that is open now opened (#1636). The nudge below and the
    # "closes at" count from it: ``created_at`` is wrong for a vote that was
    # started again. ``session_clock.vote_opened_at`` reads it.
    voting_opened_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # A GM moved this session back from completed after its time was up
    # (#1636). The poller leaves it alone while this is set; moving the session
    # to a time still to come, recording it or putting it to a vote clears it.
    auto_complete_skipped_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Set after the one-time "please vote" nudge for non-responders is delivered.
    vote_reminder_sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # When the GM was told everyone has voted, once for each vote (#1643).
    # Starting the vote again clears it.
    all_voted_notified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The nudge to people who have not answered "Are you in?" (#1158, D302,
    # D303). ``rsvp_nudged_at`` is when one last went, from the GM's button or
    # the automatic one: the 12-hour limit's clock. ``rsvp_auto_nudged_for`` is
    # the confirmed_time the automatic one went out for, its once-only marker;
    # a session moved to another time differs from it and is nudged again.
    rsvp_nudged_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    rsvp_auto_nudged_for: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # v2.0 transcription fields — populated by the recording bot; null in v1.0
    recording_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    transcript: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_search_vector: Mapped[str | None] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('english'::regconfig, coalesce(summary, ''))",
            persisted=True,
        ),
        nullable=True,
    )
    transcript_search_vector: Mapped[str | None] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('english'::regconfig, coalesce(transcript, ''))",
            persisted=True,
        ),
        nullable=True,
    )
    canonical_names: Mapped[list] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'[]'::jsonb"),
    )
    # When the transcript was last *touched*: written by a processing run, or
    # rewritten by a member erase. Read by the upload guard (#397), the session
    # page and the attention feed. Not a retention anchor any more (#791) —
    # see ``audio_processed_at``.
    transcript_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # When this session's audio was **first** processed successfully (#791).
    # Write-once: stamped by ``process_audio``'s success path only while it is
    # NULL, so neither a reprocess nor a member erase moves it. It is the one
    # anchor both retention windows measure from (``app.retention``), which is
    # what the setting promises: how long we have held this recording. Anchoring
    # on ``transcript_updated_at`` instead meant erasing one member restarted
    # the clock on everybody else's audio and words.
    audio_processed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # When the bot's audio for this session was **first** accepted (#798).
    # Write-once, like ``audio_processed_at``: the retention anchor for a run
    # that has only ever failed, so a later write to the row (a member erase's
    # note, a title edit) cannot restart its clock the way ``updated_at`` did.
    audio_received_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # When the retention sweep put this transcript in the bin (#680). While it
    # is set the words are still here and in ``transcript_segments`` — nothing
    # has been destroyed — but every reader treats the transcript as absent
    # (``app.retention.readable_transcript``): it is not served, searched or
    # sent to a model. The sweep destroys it once the bin's grace has passed,
    # the same ``audio_trash_retention_days`` trashed audio waits out; until
    # then a GM can restore it, and the sweep lets it out by itself if the
    # campaign's window is lengthened so that it no longer catches it. NULL
    # means "not in the bin". A member erase still scrubs a transcript in the
    # bin, and never moves this stamp.
    transcript_trashed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # When the "this transcript is about to be deleted" warning went out —
    # the sent-marker ``audio_deletion_warned_at`` is for audio (#402), and
    # cleared the same way whenever the transcript leaves the bin.
    transcript_deletion_warned_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # True for sessions transcribed before the recording-clock fix (#320/#328).
    # Those recordings were captured before per-speaker tracks shared a session
    # clock, so their event ordering and speaker attribution are unreliable —
    # the transcript reads coherently but interleaves speakers by cumulative
    # talk time rather than wall time.
    #
    # They cannot be repaired: the source audio is long gone, and reprocessing
    # would only re-derive the same scrambled merge. The marker exists so a
    # reader knows not to trust the ordering, and so provenance survives into
    # everything downstream — these summaries have already fed the lore pipeline
    # into campaign canon.
    pre_timeline_fix: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )

    # ── Audio pipeline fields (recording refactor) ─────────────────────────────
    # Path on the shared audio_temp volume; null when no audio is on disk.
    audio_file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    audio_processing_status: Mapped[AudioProcessingStatus | None] = mapped_column(
        SAEnum(AudioProcessingStatus, name="audioprocessingstatus"), nullable=True
    )
    # Error message stored when status=failed so the admin panel can display it.
    audio_processing_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # When the status last became `processing` — the anchor for the session
    # page's elapsed timer (#381/#534). Set at hand-off and on retry, not when
    # the task picks the job up, so a Celery retry does not restart the clock.
    audio_processing_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The last sign of life of that run (#1396): moved by every change of the
    # status (see the listener below the class), and every few minutes by the
    # worker that has it. So it is also when a failed one failed.
    audio_processing_progress_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Its run is in the queue: not picked up yet, or handed back to wait for the
    # transcription server. The workers show the sign of life for these (#1150).
    audio_processing_waiting: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # The run writes only the summary, from the saved transcript (#1868). A Try
    # again after it fails must not transcribe over a GM's edits.
    audio_processing_from_transcript: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Set when GM moves status to trashed; used to calculate grace-period expiry.
    audio_trashed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The GM (or admin-GM) who approved; kept for the admin audit trail.
    audio_trashed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    # When the "this recording is about to be deleted" warning went out (#402).
    # A sent-marker, not a schedule: the warning task runs daily and would
    # otherwise re-announce the same recording every day of its grace period,
    # which trains a GM to ignore exactly the message they must not ignore.
    # Cleared whenever the audio leaves the trash, so a restored-then-retrashed
    # recording is warned about again.
    audio_deletion_warned_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # When the audio was removed from disk for good (SESS-3, #730): stamped
    # beside the move to the terminal ``approved`` state by the retention
    # sweep's first pass, the only thing that deletes it. The session page says "Deleted on 12 June". NULL for audio deleted
    # before the column existed — the date was never recorded — and for audio
    # that is still somewhere; it means something only while the status is
    # ``approved``.
    audio_deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ── Content approval (GM sign-off on transcript/summary) ───────────────────
    # Deliberately independent of audio_processing_status, which tracks only
    # where the audio file physically is. A default install jumps straight to
    # audio_processing_status=approved (audio deleted) right after processing,
    # so approval of the *content* — publishing highlights, journal generation,
    # title suggestions, the Discord summary re-post — cannot be gated on the
    # audio state without becoming permanently unreachable.
    content_approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    content_approved_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    # ── Line of the night (#1191) ──────────────────────────────────────────────
    # The one highlight marked as the best of the session, stored once so "one
    # per session" holds by construction and every surface that shows it reads
    # this column. A GM sets it directly, or, in a campaign where the table
    # votes, it is the winner written when voting closes. SET NULL: a re-run of
    # the summary replaces the session's highlights.
    best_highlight_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "session_highlights.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_sessions_best_highlight_id",
        ),
        nullable=True,
    )
    # When voting for the line of the night ended early (the GM closed it) or
    # was finished by the sweep. NULL while open or never opened; the window's
    # own end is ``content_approved_at`` plus three days.
    line_vote_closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Discord message ID of the session_summarised embed posted by the bot.
    # Written back by the bot after posting; used to delete+repost the approved
    # summary so Discord reflects the GM-edited version, not the raw draft.
    # Legacy since D96: no draft is posted any more, so this is only ever set
    # on sessions processed before it, and approval deletes that old draft.
    # It also marks the summary as public already, so cleared for Discord
    # without an approval (app.services.discord_summary). Nothing clears it.
    summary_discord_message_id: Mapped[str | None] = mapped_column(Text, nullable=True)

    # ── Lore generation pipeline ───────────────────────────────────────────────
    lore_generation_status: Mapped[LoreGenerationStatus | None] = mapped_column(
        SAEnum(LoreGenerationStatus, name="loregenerationstatus"), nullable=True
    )
    lore_generation_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Last sign of life from the current lore run (#416): stamped when queued
    # and at each phase transition. Deliberately not `updated_at`, which any
    # unrelated write to the session resets. NULL means no run has reported
    # progress since the column existed, and is read as "unknown, leave alone".
    lore_generation_progress_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ── Summary recompose job (#424) ───────────────────────────────────────────
    # A GM corrects the events behind a summary and asks for it to be composed
    # again. The same shape as the lore run above — status, error, a timestamp
    # the staleness rule reads — because it is the same kind of thing: a
    # GM-triggered LLM job the session page polls. TEXT + CHECK rather than a
    # PostgreSQL enum (see `summary_recompose_service` for the states). NULL
    # status means no recompose was ever asked for.
    summary_recompose_status: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_recompose_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # When the job was queued. Also the job's identity: a worker whose request
    # has since been superseded by a retry sees a different value here and
    # throws its result away rather than overwriting the newer one's.
    summary_recompose_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The run the last successful job wrote. Not a foreign key on purpose:
    # `summarisation_runs.session_id` already points here, and a key back would
    # make the two tables a cycle. See migration 9e0f1a2b3c4d.
    summary_recompose_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )

    # ── Post-session fan-out status (#380) ─────────────────────────────────────
    # One summary event fans out six downstream tasks. Two of them —
    # transcription and lore proposals — have had their own status columns for
    # a while; the other four (the storyline rebuild, the journal entry, the
    # next-session title suggestions and the party recap email) had none, so a
    # silent failure and "has not run" were the same nothing.
    #
    # One JSONB column rather than eight scalar ones: these are four instances
    # of a single shape, they are read together or not at all, and a fifth
    # fan-out task should cost a dict key rather than a migration. Shaped
    # ``{task: {status, error, at}}``; see app.services.post_session_tasks,
    # which owns every write to it and does them as an atomic ``jsonb ||``
    # merge because the four tasks run concurrently.
    #
    # NULL means the fan-out predates this column (or never happened), which is
    # rendered as "no record", not as failure.
    post_session_tasks: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # GM-only pre-session planning notes (intended outcome, planned encounters, hooks).
    beat_notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # ── Attendance auto-fill (#114) ────────────────────────────────────────────
    # Display names of captured speakers whose Discord account resolved to no
    # verified campaign member. Surfaced in the GM attendance banner so they can
    # be linked/added manually; never auto-applied. Self-contained on the session
    # so it survives session_dir cleanup and keeps the API off the audio volume.
    attendance_unmatched_speakers: Mapped[list | None] = mapped_column(
        JSONB, nullable=True
    )

    # ── Per-member erasure notes (#118) ────────────────────────────────────────
    # Accumulating list of notes recorded whenever a member's contributions are
    # scrubbed from this session's transcript/recording. Each entry is
    # {note, member_user_id, erased_at}. Read-only on the API; never contains
    # transcript or quote text. Null until the first erasure touches the session.
    erasure_notes: Mapped[list | None] = mapped_column(JSONB, nullable=True)

    # ── Recurring session series (#98) ─────────────────────────────────────────
    # Set when this session was materialized from a SessionSeries. SET NULL on
    # series delete (and on explicit detach) so the session survives on its own.
    series_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("session_series.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # The occurrence's calendar date in the campaign timezone; part of the
    # (series_id, series_occurrence_date) idempotency key.
    series_occurrence_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    # ── Why it was called off (D101) ───────────────────────────────────────────
    # Set together by a cancel, and kept by an uncancel: "why it was called off
    # stays in its history". A reinstated session therefore still carries its
    # last cancellation, and ``uncancelled_at`` says it was undone. Cancelling
    # again overwrites all three and clears ``uncancelled_at``, so only the
    # latest cancellation is kept — there is one "Why" on the page, not a log.
    # The reason is free text for the people being told, at most 500
    # characters (validated in the request schema).
    cancel_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cancelled_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    uncancelled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ── How long it ran (Q-14) ─────────────────────────────────────────────────
    # The recording's length in seconds, as the bot's audio upload reports it
    # (``duration_seconds``). Stored, not derived: the audio itself is deleted
    # once approved, and the page says "ran 3h 42m" long after that. NULL when
    # nothing was recorded or an older bot sent no length.
    recorded_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # When the recording's t0 happened, in UTC, as the bot sent it on the audio
    # handoff (``t0_utc``, #1382). The Foundry play record's offsets count from
    # here; NULL for an older bot or a session played without recording.
    recording_t0: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Where the audio came from (#1541): ``discord`` or ``room`` (one microphone,
    # voices named by the GM). NULL is a Discord-era row.
    recording_source: Mapped[str | None] = mapped_column(Text, nullable=True)
    # When the GM named the voices of a room recording and asked for the
    # summary (#1541). NULL until they do.
    voices_named_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # When the GM put the table's lines and veils on the shared screen (#1555,
    # D401). NULL while they are down.
    screen_lines_shown_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # When the GM paused the session for a break (#1555). NULL once it is over.
    break_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ── Relationships ──────────────────────────────────────────────────────────
    campaign: Mapped["Campaign"] = relationship(  # noqa: F821
        back_populates="sessions"
    )
    creator: Mapped["User"] = relationship(  # noqa: F821
        back_populates="created_sessions", foreign_keys=[created_by]
    )
    time_slots: Mapped[list["TimeSlot"]] = relationship(  # noqa: F821
        back_populates="session", cascade="all, delete-orphan"
    )
    notes: Mapped[list["SessionNote"]] = relationship(  # noqa: F821
        back_populates="session", cascade="all, delete-orphan"
    )
    attendance: Mapped[list["SessionAttendance"]] = relationship(  # noqa: F821
        back_populates="session", cascade="all, delete-orphan"
    )
    transcript_feedback: Mapped[list["TranscriptFeedback"]] = relationship(  # noqa: F821
        back_populates="session", cascade="all, delete-orphan"
    )
    # Structured form of `transcript` (#335). The text column stays the thing
    # the GM edits and the UI renders; these rows are what erasure, highlight
    # validation and per-speaker QA query instead of re-parsing that text.
    transcript_segments: Mapped[list["TranscriptSegment"]] = relationship(  # noqa: F821
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="TranscriptSegment.seq",
    )
    audio_trasher: Mapped["User | None"] = relationship(  # noqa: F821
        back_populates="trashed_sessions", foreign_keys=[audio_trashed_by_id]
    )
    # Who cancelled it (D101), for "Cancelled by Dana, 14 July". Loaded with
    # ``selectin`` because the response is built from the ORM object on every
    # session endpoint, and an async lazy load there would raise. It costs a
    # query only when a loaded row actually has a canceller.
    canceller: Mapped["User | None"] = relationship(  # noqa: F821
        foreign_keys=[cancelled_by_id], lazy="selectin"
    )

    @property
    def cancelled_by(self) -> dict | None:
        """``{id, name}`` of whoever cancelled it, or None (D101)."""
        if self.cancelled_by_id is None:
            return None
        # Read what is loaded rather than touching the attribute: an unloaded
        # relationship would lazy-load, which an async session cannot do here.
        # A missing name is better than a 500.
        user = sa_inspect(self).attrs.canceller.loaded_value
        if user is NO_VALUE:
            user = None
        return {
            "id": self.cancelled_by_id,
            "name": user.effective_display_name if user is not None else None,
        }


@event.listens_for(Session.audio_processing_status, "set")
def _audio_moved(session: Session, value, _old, _initiator) -> None:
    session.audio_processing_progress_at = datetime.now(timezone.utc)
    session.audio_processing_waiting = value == AudioProcessingStatus.processing
