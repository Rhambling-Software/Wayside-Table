import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.models.session import SchedulingMode, SessionStatus
from app.schemas.visible_link import VisibleLink
from app.schemas.world_calendar import WorldDate

#: The old page's two note kinds (before D97). ``/my-notes`` and ``/my-note``
#: still speak them: ``private`` is a player's "just me and the GM" note or a
#: GM's "GMs only" one, ``public`` is the table note.
LegacyNoteVisibility = Literal["private", "public"]


# ── Timeslot ──────────────────────────────────────────────────────────────────


class TimeSlotResponse(BaseModel):
    id: uuid.UUID
    proposed_time: datetime
    created_at: datetime

    model_config = {"from_attributes": True}


class TimeSlotCreate(BaseModel):
    proposed_time: datetime


# ── Session input ─────────────────────────────────────────────────────────────


class SessionCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    scheduling_mode: SchedulingMode
    # vote: 2–5 times  |  direct: exactly 1  |  tentative: 0 or 1
    proposed_times: list[datetime] = []
    end_time: datetime | None = None

    @model_validator(mode="after")
    def validate_proposed_times(self) -> "SessionCreate":
        times = self.proposed_times
        if self.scheduling_mode == SchedulingMode.vote:
            if len(times) < 2 or len(times) > 5:
                raise ValueError("Vote mode requires 2–5 proposed times")
        elif self.scheduling_mode == SchedulingMode.direct:
            if len(times) != 1:
                raise ValueError("Direct mode requires exactly 1 proposed time")
        elif len(times) > 1:
            # Tentative, and tentative alone, may have no time at all (#727,
            # IS-223). A one-shot created from "When, roughly: Sat 4 Oct,
            # afternoon" has a description of a date and no date — and it still
            # has to be a session on the board, because a one-shot with nothing
            # pencilled in is not what the preset promises. The other two modes
            # cannot do this: `direct` confirms the session at
            # `proposed_times[0]` as it creates it, and a vote with nothing to
            # vote on is not a vote.
            #
            # A timeless tentative session is `proposed` with no slots, which
            # every read path already copes with — `time_slots` is a list and
            # its two consumers iterate it. `confirm_session` refuses one until
            # a time exists; the GM adds it with the ordinary `proposed_times`
            # PATCH, the same control the edit form has always used.
            raise ValueError("Tentative mode takes at most 1 proposed time")
        return self


class SessionUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    session_notes: str | None = Field(
        default=None, max_length=50000
    )  # the table note (D97): saved as the notes panel saves it, versioned
    end_time: datetime | None = None
    # For editing proposed times on a non-confirmed session (vote mode)
    proposed_times: list[datetime] | None = None
    # For rescheduling a confirmed session to a new time
    reschedule_time: datetime | None = None
    # GM can manually edit the AI-generated summary and transcript before approving
    summary: str | None = Field(default=None, max_length=100000)
    transcript: str | None = Field(default=None, max_length=500000)
    # As on SessionNoteUpsert (#403): the version the editor loaded. Two GMs
    # editing the same summary, or a GM editing while process_audio finishes,
    # previously resolved to whoever committed last.
    expected_updated_at: datetime | None = None
    # In the story (#126, C7, Q184 a). GM only, like the rest of this update;
    # checked against the campaign's calendar. ``world_start: null`` clears all
    # of a session's dates. A start with no span means one day; a span alone
    # changes the span of the start the session already has.
    world_start: WorldDate | None = None
    world_span_amount: int | None = Field(default=None, ge=1, le=100000)
    world_span_unit: Literal["hours", "days"] | None = None
    # "Ran past midnight": moves the end of an under-24-hour session to the next day.
    world_past_midnight: bool | None = None


class ConfirmRequest(BaseModel):
    # Required for vote mode (the winning slot); omit for direct/tentative.
    time_slot_id: uuid.UUID | None = None


class ReopenForVotingRequest(BaseModel):
    """Put a session to a fresh vote: back to voting, pencilled in → a vote
    (D100), or starting an open vote again (Q-19).

    Replaces the existing time slots with new candidates and reopens the
    session for player voting instead of the GM picking a time directly. Two to
    five times; the count is checked by the service rather than here, so a
    wrong count is a 422 whose ``detail`` is the drawing's sentence rather than
    a validation list.
    """

    proposed_times: list[datetime]


class CancelRequest(BaseModel):
    """Cancel a session, optionally saying why (D101)."""

    # "Why, for the people you are telling." Optional: a GM may cancel without
    # a word, as ``DELETE`` always has.
    reason: str | None = Field(default=None, max_length=500)


# ── Moving a session, and the series after it (D99, #804) ─────────────────────


class RippleMoveItem(BaseModel):
    """One later session a move takes with it."""

    session_id: uuid.UUID
    # The session's number (D86) once numbering exists; null until then.
    number: int | None = None
    title: str | None = None
    from_: datetime | None = Field(default=None, alias="from")
    to: datetime

    model_config = {"populate_by_name": True}


class RippleStopItem(BaseModel):
    """The session the walk stopped at, without moving it, and why.

    ``reason`` is one of ``moved_by_hand`` (the GM already moved it off its
    slot), ``cancelled``, ``played`` (completed or being played), ``voting`` or
    ``pencilled`` (it has no fixed time to move). The GM can move it too.
    """

    session_id: uuid.UUID
    number: int | None = None
    title: str | None = None
    when: datetime | None = None
    reason: Literal["moved_by_hand", "cancelled", "played", "voting", "pencilled"]


class RippleSameDayItem(BaseModel):
    """Another session of the series already on the day a move lands on (D299)."""

    session_id: uuid.UUID
    number: int | None = None
    title: str | None = None
    when: datetime | None = None


class RipplePreview(BaseModel):
    """What moving a session to ``to`` does to the sessions after it.

    ``moves`` lists the later sessions that move, in date order — empty when
    nothing else moves. ``stopped_at`` is where the walk stopped without
    reaching the end of what needed to move, or null.
    """

    session_id: uuid.UUID
    from_: datetime | None = Field(default=None, alias="from")
    to: datetime
    moves: list[RippleMoveItem] = Field(default_factory=list)
    stopped_at: RippleStopItem | None = None
    # Other sessions of the same series on the day it lands on (D299). A nudge,
    # not a block: the form says so before saving.
    same_day: list[RippleSameDayItem] = Field(default_factory=list)

    model_config = {"populate_by_name": True}


class SessionPerson(BaseModel):
    """Who did something to a session, as the page names them."""

    id: uuid.UUID
    # Null when the account has since been deleted.
    name: str | None = None


class SessionAtRisk(BaseModel):
    """Why a confirmed session is at risk, in the two numbers a person reads.

    ``availability_service.evaluate_session_at_risk``'s own figures — the same
    ones This week's ``ThisWeekAtRisk`` and the Discord warning carry, so the
    three can never disagree about a session.
    """

    likely_attendance: int
    quorum_min_players: int


class RecapEmailForecast(BaseModel):
    """What the recap email would do if the GM approved right now (D162,
    #871). Before approval ``post_session_tasks.recap_email`` has no record —
    the task hasn't fired yet — so the checklist's "Recap email" row reads
    this instead of pretending nothing is known. Exactly one field is set:
    ``skip_reason`` names why sending it now would do nothing;
    ``recipient_count`` says how many it would reach.
    """

    skip_reason: str | None = None
    recipient_count: int | None = None


# ── Session output ────────────────────────────────────────────────────────────


class SessionListItem(BaseModel):
    """Lightweight representation returned in campaign session lists."""

    id: uuid.UUID
    campaign_id: uuid.UUID
    # "Session 14" (#760, D86): per campaign, given at creation, never changed.
    number: int
    title: str | None
    scheduling_mode: SchedulingMode
    status: SessionStatus
    confirmed_time: datetime | None
    end_time: datetime | None = None
    created_at: datetime
    has_summary: bool = False
    # How many times a vote is choosing between (#729). The list does not load
    # the slots themselves, so this is counted for it: without it the sessions
    # list said "0 times" under every open vote (J1 found it).
    time_slot_count: int = 0
    # The concurrency token (#403), so an editor working from a list does not
    # need a second round trip just to learn the version it is editing — and
    # cannot save unconditionally in the window before that trip returns.
    updated_at: datetime | None = None
    # The summary's first sentence (D91) — the same cut Home's card shows.
    # Null when there is no summary yet.
    recap_line: str | None = None
    # The in-story range ("3–5 Mirtul, 1492 DR") of a dated session, worked
    # out from the campaign's calendar (#126). Null with no dates or no calendar.
    world_range: str | None = None

    model_config = {"from_attributes": True}

    @classmethod
    def from_session(
        cls, session: object, time_slot_count: int = 0
    ) -> "SessionListItem":
        # Local import: home_service is where the summary-to-recap-line cut
        # lives, and the sessions list must not answer that question
        # differently than Home's card does (see home_service module docstring).
        from app.services.home_service import first_sentence

        data = cls.model_validate(session)
        data.has_summary = bool(session.summary)
        data.time_slot_count = time_slot_count
        data.recap_line = first_sentence(session.summary)
        return data


class TranscriptFeedbackCounts(BaseModel):
    """The table's answers to "Does this look right?" about a summary (D96).

    Each member's latest answer counts once. Answers given in Quest Board and
    the older 👍 / ⚠️ / ❌ reactions on a Discord draft land in the same rows,
    so this is one tally whichever way people answered.
    """

    accurate: int = 0
    issues: int = 0
    wrong: int = 0


#: The three answers, in the words the API uses. ``TranscriptRating``'s values.
TranscriptRatingValue = Literal["accurate", "issues", "wrong"]


class TranscriptFeedbackUpsert(BaseModel):
    """``PUT /api/sessions/{id}/transcript-feedback`` — the caller's answer."""

    rating: TranscriptRatingValue


class TranscriptFeedbackMine(BaseModel):
    """The caller's answer, as stored."""

    rating: TranscriptRatingValue


class NameOption(BaseModel):
    name: str
    description: str = ""


class SessionCanonicalName(BaseModel):
    category: str
    prompt: str
    selected_name: str
    options: list[NameOption] = Field(default_factory=list)
    updated_at: datetime | None = None


class SummaryNote(BaseModel):
    """What applied to the latest summary that a member should know (#1187).

    ``truncated``: the start of the transcript was detected as cut off before
    the AI read it. ``parts``: how many windows the transcript was read in, or
    null for an older run that did not record it but is known to have needed
    chunking.
    """

    truncated: bool = False
    parts: int | None = None


class SessionResponse(BaseModel):
    """Full session detail including time slots."""

    id: uuid.UUID
    campaign_id: uuid.UUID
    # "Session 14" (#760, D86): per campaign, given at creation, never changed.
    number: int
    title: str | None
    description: str | None
    scheduling_mode: SchedulingMode
    status: SessionStatus
    confirmed_time: datetime | None
    end_time: datetime | None = None
    # When it began to be played (D116, #731): the recording's start on a
    # confirmed session, or the confirmed time when the poller flipped it.
    # Null until it has started, and for sessions played before this existed.
    started_at: datetime | None = None
    session_notes: str | None
    # Recurring-series linkage (#98) — null for one-off sessions. Exposed so the
    # planning UI can offer per-occurrence title suggestions (#191).
    series_id: uuid.UUID | None = None
    series_occurrence_date: date | None = None
    created_by: uuid.UUID
    created_at: datetime
    time_slots: list[TimeSlotResponse]
    # v2.0 transcription fields — null until the recording bot populates them
    recording_url: str | None = None
    transcript: str | None = None
    summary: str | None = None
    # The wiki links in ``summary`` that THIS reader may open (D296, #1135).
    summary_links: list[VisibleLink] = Field(default_factory=list)
    canonical_names: list[SessionCanonicalName] = Field(default_factory=list)
    transcript_updated_at: datetime | None = None
    # True when this session was transcribed before the recording-clock fix
    # (#320/#328): its event ordering and speaker attribution are unreliable and
    # it cannot be repaired, because the source audio is gone.
    pre_timeline_fix: bool = False
    # Audio pipeline status (null = no recording ever submitted)
    audio_processing_status: str | None = None
    audio_processing_error: str | None = None
    # When the latest processing run was handed off (#534) — the elapsed
    # timer's anchor. Only meaningful while the status is "processing".
    audio_processing_started_at: datetime | None = None
    # Why "processing" has not finished yet, when the answer is "it is queued"
    # (#356). Null whenever nothing is waiting, which is almost always. Shaped
    # {kind, position, estimated_seconds, since} — additive, and read from Redis
    # rather than the session row, so no migration and nothing to clean up when
    # the wait ends.
    #
    # A burst of Saturday recordings against a one-slot transcriber used to be
    # indistinguishable from a hung pipeline: same spinner, same silence, for
    # twenty minutes. This is the difference.
    processing_wait: dict | None = None
    # When this session's trashed audio becomes eligible for permanent deletion
    # (#402). Null when nothing is pending. Previously computed only on the
    # admin recordings page, so the GM whose recording it is had no way to see
    # the countdown — least of all for a failed transcription, where the audio
    # is the only copy of anything for that session.
    audio_permanent_deletion_at: datetime | None = None
    # A transcript in the bin (#680). The retention sweep puts an expired
    # transcript there rather than destroying it: ``transcript`` is then null
    # for everyone, GMs included, ``transcript_trashed_at`` says since when,
    # and ``transcript_permanent_deletion_at`` when it is destroyed unless a
    # GM restores it (``POST /sessions/{id}/transcript/restore``) or the
    # campaign's window is lengthened. Both are the GM's, like ``transcript``
    # itself: null for anyone else, and null when the transcript is not in
    # the bin. The date is filled by ``GET /sessions/{id}`` only.
    transcript_trashed_at: datetime | None = None
    transcript_permanent_deletion_at: datetime | None = None
    # GM sign-off on the transcript/summary content — independent of
    # audio_processing_status (see app.models.session.Session).
    content_approved_at: datetime | None = None
    content_approved_by_id: uuid.UUID | None = None
    # The table's accuracy check (D96). The tally is the GM's, for deciding
    # whether to approve: always a counts object for a GM (zeros before anyone
    # has answered), and null for everyone else, because D96 gives it to the
    # GM reviewing the summary. `my_feedback` is the caller's own answer, for
    # every member, null until they give one; it is what "Does this look
    # right?" draws as already chosen.
    transcript_feedback_counts: TranscriptFeedbackCounts | None = None
    my_feedback: TranscriptRatingValue | None = None
    # Status of the four post-session tasks that had none (#380): the
    # campaign-storyline rebuild, the journal entry, the next-session title
    # suggestions and the party recap email. Shaped
    # {task: {status, error, at}}; null when this session's fan-out predates
    # the column, and a missing key means "no record", never "failed".
    #
    # The other two of the six report through audio_processing_status and
    # lore_generation_status above — they are not duplicated here, so there is
    # exactly one source for each fact.
    post_session_tasks: dict | None = None
    # Lore generation pipeline status (null = never triggered)
    lore_generation_status: str | None = None
    lore_generation_error: str | None = None
    # Last sign of life from the lore run (#416) — lets the UI stop hiding the
    # re-run action once a run has clearly stalled. Null when unknown.
    lore_generation_progress_at: datetime | None = None
    # GM-only pre-session planning notes (#454). Stripped for non-GMs by
    # build_session_response, exactly as `transcript` is — the session detail
    # endpoint is member-readable, and beat notes are the GM's plan for the
    # evening, not something players should be able to read ahead.
    #
    # There was no read path for this field at all before #454, which is why
    # the beat-notes editor opened empty and "Append" silently replaced.
    beat_notes: str | None = None
    # The version token for conditional writes (#403). Present on the model
    # since #107 but never exposed, so no client could compare-and-swap even if
    # it wanted to — send it back as `expected_updated_at` on a PATCH.
    updated_at: datetime | None = None
    # True when this confirmed session's likely attendance is below the
    # campaign quorum (see availability_service.evaluate_session_at_risk).
    # Always False for non-confirmed sessions or campaigns with no quorum set.
    at_risk: bool = False
    # The numbers behind ``at_risk``, from the same evaluation (lane 4, #730):
    # the session page says "below the four you set". Filled only by ``GET
    # /sessions/{id}``, and only while ``at_risk`` is true there; null
    # everywhere else. The shape is This week's ``at_risk``.
    at_risk_detail: SessionAtRisk | None = None
    # When a nudge to the people who have not answered last went (D302, D303),
    # by the GM's button or the automatic one. The GM's alone: the button reads
    # it for its 12-hour limit. Null for everyone else, and until one has gone.
    rsvp_nudged_at: datetime | None = None
    # Accumulating per-member erasure notes (#118); read-only. Each entry is
    # {note, member_user_id, erased_at}. Null/empty when nothing was erased.
    # A note without words is the pipeline's own, for a recording still to be
    # transcribed, and is left out of here (#1582).
    erasure_notes: list[dict] | None = None
    # Why it was called off, when, and by whom (D101). Kept when the session is
    # put back on the calendar — "why it was called off stays in its history" —
    # so a reinstated session still carries them, and ``uncancelled_at`` says
    # the cancellation was undone. All null for a session never cancelled.
    cancel_reason: str | None = None
    cancelled_at: datetime | None = None
    cancelled_by: SessionPerson | None = None
    uncancelled_at: datetime | None = None
    # How long the recording ran, in seconds, as the bot reported it (Q-14).
    recorded_seconds: int | None = None
    # Where the recording came from (#1541): ``discord``, ``room`` (one
    # microphone or a file), or null for a Discord-era row.
    recording_source: str | None = None
    # When the GM put the lines and veils on the shared screen (#1555); None while down.
    screen_lines_shown_at: datetime | None = None
    # When the GM named the voices of a room recording and the summary was
    # asked for (#1541, D394). Null until then, and for Discord recordings.
    voices_named_at: datetime | None = None
    # When the recording was deleted for good (SESS-3, #730): "Deleted on 12
    # June". Null for audio deleted before this was recorded, and for audio that
    # still exists; read it only while ``audio_processing_status`` is
    # ``approved``, the terminal deleted state.
    audio_deleted_at: datetime | None = None
    # Only on the response to a move (``PATCH`` with ``reschedule_time``): what
    # the move did to the series sessions after it (#804), so the page can say
    # what else moved and where the walk stopped. Null everywhere else.
    ripple: RipplePreview | None = None
    # Whether the GM may delete this session outright (D298, #1156): nothing
    # has happened on it and nobody was told about it. Set only by ``GET
    # /sessions/{id}``, and only for a GM; False everywhere else. The answer is
    # ``session_deletion.not_empty_reason``, the same one the delete route asks.
    can_delete: bool = False
    # Two facts about the *reader* and the *campaign*, not the session, filled
    # in only by ``GET /sessions/{id}`` — the one read the session page makes
    # (lane 4, #730). Null on every other response, which is why they are not
    # in ``build_session_response``.
    #
    # ``campaign_timezone`` is what D17's reconciling line is drawn from: the
    # page prints every time in the reader's own zone and says which day the
    # table calls it only when the two differ. Without it the page made a
    # second request for the whole campaign to read one string.
    campaign_timezone: str | None = None
    # ``gm`` or ``player``: which of the page's two drawings the reader gets.
    # Every write is still GM-gated on the server; this only decides what is
    # drawn, without a request for the whole member list to find one row.
    my_role: Literal["gm", "player"] | None = None
    # Two more of the page's own (SESS-3, #730), filled only by ``GET
    # /sessions/{id}``:
    #
    # ``audio_retention_days`` is the "90" in "Deleted on 12 June, after the 90
    # days this campaign keeps recordings" — the campaign's effective audio
    # window, capped as the sweep caps it. Set only once the recording has been
    # deleted, only when the campaign keeps recordings for a number of days,
    # and never when the recording is known to have gone sooner than that (an
    # approval's trash, not the window, removed it), so the sentence is never
    # a false one.
    audio_retention_days: int | None = None
    # What applied to THIS summary, for every member (#1187): null when
    # nothing worth a note did. Renamed from ``summary_limits``, which was a
    # list of every capability gap's title, because the type changed too.
    summary_note: "SummaryNote | None" = None
    # Three for the GM's Review tab (SESS-4, #730), filled only by ``GET
    # /sessions/{id}`` and only for a GM; null for anyone else. Approving is
    # one act with several consequences (D95), and its question names each in
    # its real numbers:
    #
    # ``audio_bin_days`` — "The audio moves to the bin; it can be restored for
    # seven days": the trash grace, set only while the audio is ``ready``, the
    # one state in which approving bins it.
    audio_bin_days: int | None = None
    # ``posts_to_discord`` — whether approving posts the summary to the
    # campaign's channel: the campaign has a server and a channel to post to.
    posts_to_discord: bool | None = None
    # ``wiki_suggestion_count`` — "3 suggested wiki updates ready": the entries
    # proposed from this session still waiting, counted as the bell counts them.
    wiki_suggestion_count: int | None = None
    # ``fact_suggestions_waiting`` (#1280): facts a session may have changed,
    # waiting for a GM. The GM's alone, on ``GET /sessions/{id}``.
    fact_suggestions_waiting: int | None = None
    # The checklist's pre-approval read of the recap email (D162, #871), filled
    # only by ``GET /sessions/{id}``, only for a GM, and only while
    # ``post_session_tasks`` has no ``recap_email`` entry yet — once it does,
    # that record is the truth and this goes back to null.
    recap_email_forecast: RecapEmailForecast | None = None
    # In the story (#126, C7 to C9). The dates are on every response that
    # builds a session; the rest are worked out from the campaign's calendar
    # and filled only by ``GET /sessions/{id}`` and ``PATCH /sessions/{id}``.
    world_start: dict | None = None
    world_span_amount: int | None = None
    world_span_unit: Literal["hours", "days"] | None = None
    world_past_midnight: bool = False
    # The last day of the range, as a day date.
    world_end: dict | None = None
    # "3–5 Mirtul, 1492 DR", as the calendar reads it.
    world_range: str | None = None
    # Each moon's phase on the start day: [{name, phase, fraction}].
    world_moons: list[dict] = Field(default_factory=list)
    # Whether the campaign has a calendar at all (so the page knows whether to
    # offer the row, or "Set up the calendar" to a GM).
    world_calendar: bool = False
    # For a GM, on a session with no dates: the day the previous dated session
    # ended (by session number), to prefill the picker (Q185). Null otherwise.
    world_default_start: dict | None = None
    # Foundry's clock, read only (#1382, D387, D388). ``foundry_date`` is the
    # campaign's latest Foundry date as its own display writes it, on the session
    # being played or played last, for every member; ``foundry_span`` is what its
    # clock moved during this finished session, ``{amount, unit}``, for a GM only,
    # and only when it is worth offering.
    foundry_date: str | None = None
    foundry_span: dict | None = None

    model_config = {"from_attributes": True}


class LoreProposalGenerationResponse(BaseModel):
    detail: str
    count: int
    new_count: int = 0
    updated_count: int = 0
    skipped_existing: int = 0


class NameGenerationRequest(BaseModel):
    """A set of names for a sheet (#1257): a kind of page, a style, how many.

    Validated as the ``names`` tool's own params are (see ``NamesParams``).
    """

    kind: str = Field(min_length=1, max_length=50)
    style: str = Field(min_length=1, max_length=50)
    count: int = Field(default=10, ge=1, le=10)
    place: str | None = Field(default=None, max_length=80)


class NameGenerationResponse(BaseModel):
    options: list[NameOption]
    # The ``names`` run these options are (lane 6, #693), so the set can be
    # inserted into a sheet and found in History.
    result_id: uuid.UUID | None = None


class CanonicalNameSelectRequest(BaseModel):
    category: str = Field(min_length=1, max_length=50)
    prompt: str | None = Field(default=None, max_length=500)
    selected_name: str = Field(min_length=1, max_length=120)
    selected_description: str = Field(default="", max_length=5000)
    options: list[NameOption] = Field(default_factory=list)


# ── Session notes, as the old page speaks them ─────────────────────────────────
#
# Kept until lane 4's pages replace the old session page. The notes themselves
# are D97's three audiences now (``app.schemas.session_note``).


class SessionNoteUpsert(BaseModel):
    content: str = Field(max_length=50000)
    visibility: LegacyNoteVisibility = "private"
    # The updated_at the client last saw (#403). Optional: the bot appends
    # server-side and needs no token, and older clients keep working. Sent by
    # any client that replaces the whole note, which is what could clobber a
    # Discord-captured line. A mismatch is a 409, never a silent overwrite.
    expected_updated_at: datetime | None = None


class SessionNoteResponse(BaseModel):
    id: uuid.UUID
    session_id: uuid.UUID
    user_id: uuid.UUID
    content: str
    visibility: LegacyNoteVisibility
    created_at: datetime
    updated_at: datetime


# ── Attendance ──────────────────────────────────────────────────────────────────


class AttendanceEntry(BaseModel):
    user_id: uuid.UUID
    display_name: str
    attended: bool

    model_config = {"from_attributes": True}


class AttendanceUpsert(BaseModel):
    attended: bool


# ── RSVP (#370) ────────────────────────────────────────────────────────────────


class RsvpEntry(BaseModel):
    """One member's answer to "are you coming?", or the absence of one.

    ``status`` is None when that member has not answered. The roster returns an
    entry for every campaign member precisely so the un-answered are visible —
    the party can see who is still to reply, not only who replied.
    """

    user_id: uuid.UUID
    display_name: str
    status: Literal["yes", "maybe", "no"] | None = None
    responded_at: datetime | None = None
    # Who the row is, as the roster prints it (lane 4, #730) — the shape
    # ``ThisWeekRsvp`` has, from the same builder: the *person's* pronouns and
    # role, and the character they play with its own pronouns, because a
    # player's pronouns are not their character's (IS-231). Null on the answer
    # ``PUT /rsvp`` echoes back, which is about the answer, not the row.
    pronouns: str | None = None
    role: Literal["gm", "player"] | None = None
    character_name: str | None = None
    character_pronouns: str | None = None

    model_config = {"from_attributes": True}


class RsvpUpsert(BaseModel):
    status: Literal["yes", "maybe", "no"]


# ── Attendance proposals (#114) ────────────────────────────────────────────────


class AttendanceProposalEntry(BaseModel):
    user_id: uuid.UUID
    display_name: str
    source: str  # "spoke" | "in_channel_silent"


class AttendanceProposalsResponse(BaseModel):
    proposals: list[AttendanceProposalEntry]
    unmatched_speakers: list[str]


class ApplyAttendanceProposalsResponse(BaseModel):
    applied: int
    skipped_existing: int


# ── Campaign notes (aggregated journal) ────────────────────────────────────────


class GmPublicNote(BaseModel):
    """One GM's public note for a session, with who wrote it (#411).

    Attributed because a campaign may have co-GMs. Two unattributed notes
    stacked under one "GM Notes" heading read as one person contradicting
    themselves.
    """

    author: str
    content: str


class CampaignNoteEntry(BaseModel):
    session_id: uuid.UUID
    session_title: str | None
    confirmed_time: datetime | None
    my_notes: list[str]  # the reader's own "just me and the GM" note (D97)
    # Every GM's public note, not one (#411). This was a single field, and the
    # query behind it used scalar_one_or_none() against a per-GM row set — so
    # any campaign with co-GMs 500'd the whole journal for every member.
    gm_public_notes: list[GmPublicNote] = Field(default_factory=list)

    model_config = {"from_attributes": True}
