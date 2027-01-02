"""Schemas for the verified events behind a summary (#332, #333, #424).

Nothing a client sends can change what a run recorded, because the value of
these rows is precisely that they are what the machine actually did. A GM's
corrections (#424) respect that: they are applied to a *copy* of a run's beats,
which becomes a new run, and the one the model produced is left as it was.
"""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.text_version import PersonRef


class BeatEvidenceLine(BaseModel):
    """One transcript line a beat cited, resolved for display."""

    seconds: int
    timestamp: str
    """The `HH:MM:SS` form, so a client does not reimplement the formatting."""

    speaker: str | None = None
    text: str | None = None
    """Null when the cited line is not in the current transcript.

    A GM edit can remove a line a beat cited, and erasure redacts spoken text
    while keeping the timeline. Resolving to null rather than omitting the entry
    keeps the citation visible as a citation — "this beat pointed here, and
    here is now empty" is information, where a silently shorter list is not.
    """


class SessionBeatResponse(BaseModel):
    """One extracted event and the code validator's verdict on it."""

    id: uuid.UUID
    t_start: float
    t_end: float
    range_label: str
    actors: list[str]
    kind: str
    summary: str
    narrated: bool
    """The GM described this rather than a player performing it on-mic."""

    verified: bool
    repairs: list[str]
    """What the validator corrected so this beat could be trusted (#333).

    Non-empty with ``verified: true`` is normal and is the interesting case: the
    beat passed *because* the code fixed something the model got wrong. Usually a
    time range re-anchored onto the beat's own verified citations.
    """

    problems: list[str]
    """Why validation rejected it, in the validator's own words.

    Empty when verified. Carried to the client rather than reduced to a boolean
    because "'Kira' did not speak any cited line" tells a GM something
    actionable and `verified: false` does not.
    """

    evidence: list[BeatEvidenceLine]

    gm_action: str | None = None
    """``struck`` or ``rewritten`` on a recomposed run's copy of a beat a GM
    corrected (#424); null for a beat as the model extracted it. A rewritten
    beat is narrated whatever ``verified`` says — the GM vouched for it."""

    gm_original_summary: str | None = None
    """The model's wording, whenever ``gm_action`` is set."""

    gm_original_kind: str | None = None
    """The model's kind, on a beat a GM relabelled (#607) — ``kind`` is then the
    GM's. Null when ``kind`` is the model's own."""

    gm_original_actors: list[str] | None = None
    """Who the model said was involved, on a beat whose people a GM changed
    (#1190) — ``actors`` is then the GM's. Null when ``actors`` is the model's own."""

    gm_emphasised: bool = False
    """A GM marked this event as one the summary must include (#607). Composed
    on top of the compose cap, and narrated whatever ``verified`` says — the GM
    vouched for it."""

    model_config = {"from_attributes": True}


class BeatAnchor(BaseModel):
    """One point in the transcript a GM can jump to in order to check the summary."""

    timestamp: str
    summary: str
    actors: list[str] = Field(default_factory=list)
    """Who was involved, as the event stands now: the GM's list on an event whose
    people they corrected (#1190). Empty when the event has nobody."""

    model_config = {"from_attributes": True}


class SessionEventLogEntry(BaseModel):
    """One verified event, as the session page lists it (#568)."""

    timestamp: str
    """``HH:MM:SS`` of the first transcript line this event cited — where to
    look, not where the model claimed it was."""

    range_label: str
    """``HH:MM:SS-HH:MM:SS`` for the whole event; equal on both sides for a
    point event."""

    kind: str
    """``combat``, ``decision``, ``reveal``, ``travel``, ``social``, ``other``
    or ``table_admin``. A presentation hint, not a promise: anything the
    extractor returned outside that set was normalised to ``other``.

    ``table_admin`` (#596) is the table running the game — a rules call, a token
    moved on the map — rather than anything happening in it. It is a verified
    event like any other and is listed here, but it is never narrated in the
    summary, and the session page folds it. A free string rather than an enum
    so a client written against these kinds keeps rendering a new one."""

    actors: list[str]
    """Who did it, as validated — empty when the event had no attributable
    actor, which a client should render as "unclear" rather than as nobody."""

    summary: str
    """One sentence, past tense, as extracted and checked — or, on a
    recomposed run, as a GM corrected it (#424)."""

    beat_id: uuid.UUID | None = None
    """The stored beat this row renders, which is what a GM's correction names
    (#424). Null only if a row is ever rendered from something unstored."""

    gm_action: str | None = None
    """GM viewers only: ``struck`` for an event the GM kept out of the summary,
    ``rewritten`` for one whose text they corrected, otherwise null.

    Always null for a player, who never receives a struck event at all and sees
    a rewritten one as its corrected text and nothing more (#424)."""

    original_summary: str | None = None
    """GM viewers only: what the model wrote, on a ``rewritten`` row."""

    original_actors: list[str] | None = None
    """GM viewers only: who the model said was involved, on an event whose people
    the GM changed (#1190). ``actors`` is always the corrected list, for everyone.
    Null for a player and for an event whose people were not changed."""

    original_kind: str | None = None
    """GM viewers only: the model's kind, on an event the GM relabelled (#607).

    ``kind`` is always the GM's label, for everyone, so a player sees an event
    relabelled as a table note folded like any other and one relabelled as story
    as an ordinary row. What it used to be is the GM's marker, never the
    player's: always null for a player."""

    emphasised: bool | None = None
    """GM viewers only: true for an event the GM marked as one the summary must
    include (#607), false otherwise. Always null for a player, who sees the
    summary the emphasis produced and not the marking."""


class SessionEventLogResponse(BaseModel):
    """Everything that happened in a session, timestamped (#568).

    The complete counterpart to the prose summary. The summary is written from at
    most 30 events so it stays readable; this carries all of them, rendered in
    code from the stored beats, so capping the prose costs nothing.

    Verified events only. Never a beat the validator rejected — those quote
    transcript content in their reasons and stay on the GM-only
    ``summarisation-runs`` detail.
    """

    run_id: uuid.UUID | None
    """The summarisation this log came from, or null when none was recorded.

    Carried so a GM can line the log up against the run detail, and so a client
    can tell a re-summarised session's log from a stale copy of the old one.
    """

    created_at: datetime | None
    """When that run was made, or null when there is none."""

    events: list[SessionEventLogEntry]
    """Chronological. Empty for a session that was never summarised, one
    summarised before beats were persisted, or one whose every beat failed
    validation — a client should render nothing at all rather than an empty
    heading."""


class TranscriptionLossesOut(BaseModel):
    """The speech a transcript is missing (#1609): times, never words or names."""

    clips: int
    seconds: float
    speech_seconds: float
    spans: list[tuple[float, float]] = []


class SummarisationRunResponse(BaseModel):
    """One summarisation of a session, with the events it produced."""

    id: uuid.UUID
    created_at: datetime
    model: str | None
    beats_extracted: int
    beats_valid: int
    extraction_passes: int
    """How many passes the adaptive loop needed (#423). A run that took four is
    a run where the model was struggling."""

    used_beats: bool
    """False when this run fell back to prose (#333).

    The single most important field here for reading the rest: when it is False,
    chronology and attribution were trusted rather than checked, and `beats` is
    empty because there were none — not because none were found.
    """

    unsupported_sentences: int
    """Sentences the critic could not ground in a verified beat or speaker (#334).

    A tripwire, not a verdict. It never changed or withheld the summary.
    """

    schema_degraded: bool
    """The schema was not enforced for this run (#332, #358).

    Either the resolved provider declared it could not enforce one, or the
    extractor's JSON needed repair. Beats from such a run came from the tolerant
    parser rather than a decoding grammar, which is worth knowing before
    trusting them.
    """

    hallucinations_dropped: int = 0
    """Segments the hallucination filter removed before this run read the
    transcript (#569).

    Whisper writes text for near-silent audio, and a summary a GM is reading was
    written from a transcript with that text taken out. 0 covers both "nothing was
    dropped" and "this run predates the filter"; ``hallucination_drops`` is null
    only in the second case.
    """

    hallucination_drops: dict[str, int] | None = None
    """The same figure split by rule — ``artefact``, ``repetition``,
    ``prompt_echo``, ``script_mismatch``, ``no_speech``.

    Null means the run recorded nothing, an empty object that the filter ran and
    found nothing. Worth carrying separately from the total because the rules are
    not equally safe: ``prompt_echo`` is the one that could in principle remove
    real speech, so a run where it dominates is a run to look at.
    """

    transcription_losses: TranscriptionLossesOut | None = None
    """The speech missing from this run's transcript (#1609); null when none is."""

    name_snaps: dict[str, int] | None = None
    """Character names this run's transcript had to be corrected to, and how
    often (#579) — ``{"Viq": 22, "Idani": 5}``.

    A GM lists what a character's name is heard as and the pipeline snaps
    whole-word matches to the real name, because a decoder will not overturn a
    common English word the audio matches however the vocabulary is sent to it.
    This is how much that did: a large number is a name the transcriber never
    once got right, and a name that stops appearing here is one it has learned
    to hear — or an alias that can be deleted.

    Null means the run recorded nothing: it predates the column, or it did not
    transcribe. An empty object means the step ran and found nothing to fix.
    """

    windows_failed: list[int] | None = None
    """Extraction windows the summariser never returned anything for (#572).

    Beat extraction reads the session in consecutive windows; one that failed
    every call in every pass is a stretch the summary does not cover. The
    summary says so itself, in a sentence naming the time range; this is the
    same fact in the form a client can count.

    Null means the run recorded nothing: it predates the column, or its summary
    was written as prose rather than from beats, in which case the whole
    transcript was read in one piece and there were no windows to lose. An empty
    list means every window was read.
    """

    beats_collapsed: int | None = None
    """Beats deduplication removed across this run's extraction passes (#588):
    two copies citing one line for the same actor, or the same words at the same
    second.

    Null means the run recorded nothing: it predates the column, or it never
    extracted beats. 0 means dedupe ran and found nothing to collapse.
    """

    hook_dropped: bool = False
    """The summary ended on a bare "What's next?" heading with nothing after it,
    and the heading was removed (#595). A signal that this run's model did not
    follow the closing-paragraph instruction, not that anything is missing."""

    summary_length: str = "standard"
    summary_instructions: str | None = None
    """What the campaign asked for when this summary was written (#1869). A run
    from before the settings reads as the standard length with no instructions,
    which is what it was."""

    summary_settings_changed: bool = False
    """The campaign asks for something else now. Only ``/latest`` works it out."""

    vocabulary_style: str | None = None
    """Which mechanism the campaign's proper nouns were sent to the transcriber
    in (#577) — ``"initial_prompt"``, ``"hotwords"`` or ``"none"``.

    Null means the run recorded nothing: it predates the column, or it did not
    transcribe. ``"none"`` is the stronger claim that it transcribed with no
    vocabulary bias at all. A free-form string rather than a closed set, because
    the styles belong to the provider layer and a client written against three
    of them must not break on a fourth.
    """

    capability_gaps: list[dict] | None = None
    """What the configured providers could not do when this run was made (#358).

    Entries are ``{code, severity, title, consequence}``. Null means the run
    predates the record — not that there were no gaps, which is what an empty
    list says. Optional with a default so a client written against the older
    shape keeps working, and so a client can distinguish the two.
    """

    truncated: bool
    """The model ran out of output budget mid-summary (#338).

    True means the prose stops early — it is not a signal that the *events* are
    incomplete, which is what `beats_extracted` and `beats_valid` speak to. A
    client should say so plainly rather than casting doubt on the whole run.
    """

    anchors: list[BeatAnchor]
    """Timestamp anchors from the summary back into the transcript (#334).

    One per *verified* beat, chronological, pointing at the beat's first cited
    line. Optional by construction: a client renders them alongside the summary
    or not, and the summary text itself is untouched — the compose prompt
    forbids the model mentioning time ranges, and these are built in code from
    beats already checked against the transcript.
    """

    speaker_legend: list | None
    beats: list[SessionBeatResponse]

    recomposed_from_run_id: uuid.UUID | None = None
    """The run a GM corrected to make this one (#424); null for a pipeline run.
    A recomposed run re-ran only the compose step, over a copy of that run's
    beats with the corrections applied."""

    corrected_by_id: uuid.UUID | None = None
    """Who asked for the recompose. Null on pipeline runs."""

    previous_summary: str | None = None
    """The session summary this run replaced, hand edits included, which
    ``restore-previous-summary`` can put back. Null on pipeline runs."""

    model_config = {"from_attributes": True}


# ── Correcting a summary's events (#424) ─────────────────────────────────────

# One beat is one sentence. Generous enough for a GM who needs a clause more
# than the model used; small enough that a correction cannot become a place to
# paste a paragraph of new plot the transcript never supported.
MAX_REWRITE_CHARS = 500

# Who can be named on one event, and how long a name may be (#1190). An event is
# one thing that happened; a dozen people is a party and a half.
MAX_EVENT_ACTORS = 12
MAX_ACTOR_CHARS = 100


class BeatCorrection(BaseModel):
    """One GM correction to one beat of a run.

    A beat may be named by several entries when the combination makes sense —
    at most one of each action, a strike alone, and no emphasis on a beat that
    ends up a table note (#607). The rules are in
    ``summary_recompose_service.apply_corrections``.
    """

    beat_id: uuid.UUID
    action: Literal["strike", "rewrite", "relabel", "emphasise", "unemphasise"]
    summary: str | None = None
    """The corrected text, for ``rewrite``; must be absent for every other
    action. Checked in the service rather than here, so the refusal is one
    readable sentence instead of a validation trace."""

    kind: str | None = None
    """The new kind, for ``relabel`` (#607) — one of ``beat_service.BEAT_TYPES``,
    where ``table_admin`` is a table note; must be absent for every other
    action. Checked in the service, for the same reason as ``summary``."""

    actors: list[str] | None = Field(default=None, max_length=50)
    """Who was involved, for ``rewrite`` (#1190). Absent or null leaves the
    event's people as they are; an empty list is a choice (nobody, as for
    scenery or a narrated happening). Must be absent for every other action.
    Names, as extraction names people: a character, a member, an NPC."""


class RecomposeRequest(BaseModel):
    """``POST .../summarisation-runs/{run_id}/recompose``.

    An empty list is a plain regenerate: the same beats, composed again.

    ``use_pending: true`` (D31) applies the session's saved corrections
    instead, and the job deletes them once the new summary is saved. It is an
    alternative to ``corrections``, not an addition: sending both is refused.
    """

    corrections: list[BeatCorrection] = Field(default_factory=list, max_length=1000)
    use_pending: bool = False


class SummaryRecomposeStatusResponse(BaseModel):
    """Where a session's summary recompose job is (#424)."""

    status: Literal["pending", "done", "failed"] | None = None
    """Null when no recompose was ever asked for."""

    error: str | None = None
    """Why the last job failed. The summary on the session is untouched when it
    does, so this is the only place the failure is visible — which is the
    point of keeping it."""

    requested_at: datetime | None = None
    run_id: uuid.UUID | None = None
    """The run the last successful job wrote."""

    stale: bool = False
    """``pending`` for longer than a job can plausibly take. The backend will
    accept a new request over it, so a client may offer one."""


# ── Saved corrections (D31) ──────────────────────────────────────────────────


class PendingCorrectionItem(BaseModel):
    """One correction to the beat a ``PUT .../pending-corrections/{beat_id}``
    names. The same fields as :class:`BeatCorrection` less the beat, which is
    the URL's."""

    action: Literal["strike", "rewrite", "relabel", "emphasise", "unemphasise"]
    summary: str | None = None
    kind: str | None = None
    actors: list[str] | None = Field(default=None, max_length=50)
    """Who was involved, on a ``rewrite`` (#1190); see :class:`BeatCorrection`."""


class PendingCorrectionsPut(BaseModel):
    """Replace one beat's saved corrections. An empty list clears the beat,
    which is how Undo works."""

    # A beat takes at most one of each of the five; the service says so in a
    # sentence, this only stops an absurd payload.
    corrections: list[PendingCorrectionItem] = Field(
        default_factory=list, max_length=10
    )


class PendingCorrectionResponse(BaseModel):
    beat_id: uuid.UUID
    action: str
    summary: str | None = None
    kind: str | None = None
    actors: list[str] | None = None
    """The people the GM set on a ``rewrite`` (#1190); null when it left them."""

    created_by: PersonRef | None = None
    """Null once the account that made it has gone."""

    created_at: datetime
    updated_at: datetime


class PendingCorrectionsResponse(BaseModel):
    """``GET /sessions/{id}/pending-corrections`` — the saved set, one per
    session and shared by every GM of the campaign."""

    base_run_id: uuid.UUID | None = None
    """The run the corrections were made against; null when there are none."""

    stale: bool = False
    """True when the session's latest run is no longer ``base_run_id`` — a
    reprocess, or another regenerate, since. The corrections were made against
    an older summary: they are kept, to be seen and discarded, but cannot be
    added to or applied."""

    corrections: list[PendingCorrectionResponse] = Field(default_factory=list)
    updated_at: datetime | None = None
    """When the set last changed; null when it is empty."""


# ── Who can be named on an event (#1190) ─────────────────────────────────────


class EventPerson(BaseModel):
    """One name the Reword picker offers."""

    name: str
    """What is stored on the event: the name extraction would write."""

    kind: Literal["character", "member", "npc"]
    detail: str | None = None
    """A short line to tell two apart: who plays a character, the character a
    member runs, or an NPC page's type. Display only."""


class EventPeopleResponse(BaseModel):
    """``GET /sessions/{id}/event-people`` — characters and members first, then
    NPC pages, each group by name."""

    people: list[EventPerson]
