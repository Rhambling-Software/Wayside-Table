"""Schemas for the verified events behind a summary (#332, #333, #424).

Read-only. Beats are produced by the pipeline and validated in code; nothing a
client sends should be able to change what a run recorded, because the value of
these rows is precisely that they are what the machine actually did.
"""

import uuid
from datetime import datetime

from pydantic import BaseModel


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

    model_config = {"from_attributes": True}


class BeatAnchor(BaseModel):
    """One point in the transcript a GM can jump to in order to check the summary."""

    timestamp: str
    summary: str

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
    """One sentence, past tense, as extracted and checked."""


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

    model_config = {"from_attributes": True}
