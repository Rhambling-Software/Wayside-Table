"""The verified events a summary was written from (#332, #333).

Beats were computed inside one Celery task and thrown away the moment the prose
was written. That made the summary the only artifact of a run: the events behind
it, whether each one was checked, and why any failed, all existed for a few
seconds and then did not.

Three things wanted them and could not have them:

* **The GM.** A beat that failed validation is flagged rather than dropped
  (#333) precisely so a real event with a bad citation does not vanish — but
  "flagged" meant a line in a worker log, which no GM reads. Showing someone the
  events behind their summary is #424.
* **Accuracy tracking.** #333 asks for validation results recorded per session
  so quality can be watched over time. Without rows there is nothing to watch;
  the #349 harness can only measure fixtures on demand.
* **Everything downstream.** #332 lists a timeline UI, highlight input, lore
  extraction and the `/ask` index as things beats would serve. None of them can
  be built against a value that does not outlive the task that made it.

## Why rows rather than a JSON column on the session

Beats are queried by properties, not fetched whole: everything for a speaker,
everything that failed validation, everything in a time range. A JSONB blob
would make each of those a scan and a parse, which is the mistake #335 corrected
for the transcript.

## Runs, not last-write-wins

A session can be summarised more than once — retry, admin reprocess, an erasure
regenerate — and #423 established that two runs over the same audio genuinely
differ. So beats belong to a **run**, and a run belongs to a session. That keeps
the previous run's evidence when a GM reprocesses, which is exactly when they
most want to compare, and it means a reprocess cannot silently replace the
record of what an earlier summary was built from.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

# What a GM can have done to a beat before it was composed again (#424). The
# CHECK on ``session_beats.gm_action`` spells the same two values.
GM_ACTION_STRUCK = "struck"
GM_ACTION_REWRITTEN = "rewritten"


class SummarisationRun(Base):
    """One end-to-end summarisation of a session.

    Carries what the run was *given* as well as what it produced, because a
    beat is only interpretable against the speaker legend it was validated
    under — #329's legend was likewise computed and discarded, so a reprocess
    or an external tool had to recompute it and hope it matched.
    """

    __tablename__ = "summarisation_runs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
    )

    model: Mapped[str | None] = mapped_column(Text, nullable=True)
    """The LLM this run used, so a quality change can be attributed to a swap."""

    speaker_legend: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    """The resolved identities, as `speaker_service` produced them (#329).

    Stored as written rather than recomputed later: a member's character can
    change (#330), so re-deriving the legend for an old run would describe the
    session with names nobody used at the time.
    """

    beats_extracted: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    beats_valid: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    """Counts kept alongside the rows so the validation *rate* — the cheapest
    ongoing model-quality signal there is (#333) — is a column read rather than
    an aggregate over beats."""

    extraction_passes: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="1"
    )
    """How many passes the adaptive loop took (#423). A run that needed four is
    a run where the model was struggling, which is worth being able to see."""

    used_beats: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    """False when the run fell back to prose (#333).

    Worth recording in its own right: it means chronology and attribution were
    *trusted* for this session rather than checked, which is precisely the
    property this milestone exists to remove. `SummarisationRecord.used_beats`
    carried it and nothing wrote it down, so "how many sessions actually got the
    verified path" — the question that says whether any of this is working — was
    unanswerable.
    """

    unsupported_sentences: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    """How many composed sentences the critic could not ground (#334).

    A count, never the sentences — this table must not become a second place the
    prose summary is stored. Log-only before, despite #334's commit message
    saying it landed here.
    """

    schema_degraded: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    """The schema grammar was not enforced for this run (#332, #358).

    Set two ways, and the earlier one matters more. **Up front**, when the
    resolved provider *declares* it cannot enforce a schema — that is knowable
    before a single token is generated, and #351 left it deliberately unread.
    **At repair time**, when the tolerant parser had to fix the extractor's
    output, which is the symptom rather than the cause: it fires only on the
    runs where an unenforced schema happened to produce visibly broken JSON,
    and says nothing about the runs where it produced plausible, wrong JSON.

    Either way these beats came from the tolerant parser rather than from a
    guarantee.
    """

    capability_gaps: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    """What the configured providers could not do when this run was made (#358).

    A list of ``{code, severity, title, consequence}`` as
    ``capability_service.derive_capability_gaps`` produced it, stored rather
    than re-derived for the same reason ``speaker_legend`` is: the answer
    changes when an operator changes a setting, and a summary read six months
    later should be explained by the configuration that wrote it, not by the
    one in force when someone opened the page.

    NULL means "not recorded" — every run made before this column existed, and
    any run whose capabilities could not be resolved. An empty list is the
    different, stronger claim that the configuration had no gaps at all.
    """

    truncated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    """The model hit its output cap while writing this summary's prose (#338).

    Prose truncated at ``max_tokens`` is returned rather than raised — half a
    summary a GM can read and correct beats no summary at all — but that is only
    defensible if they can *tell*. Before this the sole trace was a line in a
    worker log, so a summary that stopped mid-sentence was indistinguishable
    from one that ended there, and the GM's reasonable reading of the second is
    "the model missed the last hour".

    Structured output never reaches here: it raises instead, because a partial
    JSON object cannot be trusted. See ``llm_service._reject_if_truncated`` for
    why the two differ.
    """

    hallucination_drops: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    """What the hallucination filter removed from this run's transcript, as
    ``{reason: count}`` (#569).

    Whisper writes text for near-silent audio — caption credits, bare
    "Thank you.", lone dots, terms echoed back out of the vocabulary prompt — and
    a deterministic filter now drops those before the merge. A GM who reads a
    summary should be able to see that 143 lines were removed from it, and
    nobody watching the pipeline can tell an over-eager rule from a quiet session
    without the per-rule split.

    A dict rather than a column per rule because the rule set is the part expected
    to move: ``artefact``, ``repetition``, ``prompt_echo``, ``script_mismatch``,
    ``no_speech`` today, and a column per rule would make each addition a
    migration. The total is :attr:`hallucinations_dropped`.

    NULL means "not recorded" — every run made before this column existed, and any
    run that did not transcribe (a re-summarisation reads an already-filtered
    transcript). An empty dict is the different, stronger claim that the filter ran
    and removed nothing.
    """

    transcription_losses: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    """The speech missing from the transcript this run read (#1609): clips the
    speech server refused, as ``{clips, seconds, speech_seconds, spans}``.

    Times only, never a word or a name. NULL when nothing was lost, and for runs
    older than this column. A summary written again from corrected events keeps
    its source run's record: it is the same transcript.
    """

    windows_failed: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    """Which extraction windows the summariser never returned anything for, by
    index (#572).

    Beat extraction reads a session in consecutive windows, and a window whose
    every call failed was logged and skipped — one warning per pass, ending in
    the provider's message, which for the failure that motivated this was the
    empty string. On the replayed session that was window 4 of 5, the payoff,
    absent from the summary with nothing anywhere to say a stretch was missing.

    A list of indices rather than a count, because "which part" is the question
    a GM has, and rather than time ranges because the index is what the logs and
    the pass loop name. The range is resolved from the window at the point the
    summary is written, and the summary itself says so in a plain sentence — this
    column is for the run history, not for the person reading the prose.

    NULL means "not measured": every run made before this column existed, and
    every run whose summary was written as prose rather than from beats — the
    prose path reads the whole transcript in one piece, so it has no windows to
    lose, and a run that tried beats and gave up unsets this on its way past.
    An empty list is the different, stronger claim that every window was read,
    which is the convention ``hallucination_drops`` set.
    """

    windows_read: Mapped[int | None] = mapped_column(Integer, nullable=True)
    """How many windows the transcript was read in for this summary (#1187).

    1 when it went in whole. The session page says "Summarised in parts" only
    when this is above 1. NULL means "not measured": every run made before this
    column existed.
    """

    prompt_truncated: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    """The start of the prompt was detected as cut off on this run (#1187).

    The check that logs "the prompt may have been truncated": a provider
    reported consuming far fewer prompt tokens than were sent. NULL means "not
    measured" (older runs); False is "checked, not detected". Not the same as
    ``truncated``, which is the *output* cap.
    """

    name_snaps: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    """Which character names the transcript had to be corrected to, and how
    often, as ``{canonical name: count}`` (#579).

    A GM lists what a character's name is *heard as* — "Vic", "Vick", "Nick" for
    Viquilonto — and the pipeline snaps whole-word matches to the real name
    before anything reads the transcript. This is the record of how much work
    that did: 22 against one name is a name the decoder never once got right,
    and 0 for a name that has been listed for months is an alias to delete.

    Keyed by the canonical name rather than by the alias, because the question a
    reader has is "how wrong was this session about Viq", and because the alias
    that produced a snap is already visible on the character.

    NULL means "not measured" — every run made before this column existed, and
    any run that did not transcribe. An empty dict is the stronger claim that
    the step ran and changed nothing, which is the convention
    :attr:`hallucination_drops` set.
    """

    vocabulary_style: Mapped[str | None] = mapped_column(Text, nullable=True)
    """Which mechanism the campaign's proper nouns were sent to the ASR in
    (#577) — ``initial_prompt``, ``hotwords``, or ``none``.

    The bundled server takes the same list of names two ways and they are not
    the same mechanism, so which one a deployment uses is an operator switch
    (``QB_ASR_VOCABULARY_STYLE``). A switch whose effect nobody can attribute
    afterwards is not an experiment, it is a change of mind: this column is what
    lets "were the names better after I moved to hotwords" be answered from the
    runs rather than from a memory of when the setting changed.

    Text rather than an enum, and deliberately not constrained. The set of
    styles belongs to the provider layer and is expected to gain members; a
    CHECK or a PostgreSQL enum here would make each one a migration, and nothing
    joins or branches on this value — it is read by a human comparing runs.

    NULL means "not recorded": every run made before this column existed, and
    every run that did not transcribe, since a re-summarisation reads a
    transcript somebody else's ASR produced. ``"none"`` is the different,
    stronger claim that this run transcribed with no vocabulary bias at all.
    """

    hook_dropped: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    """The summary ended on a bare "What's next?" heading, which was removed (#595).

    Every summary prompt asked for "a short 'What's next?' hook", and Gemma 4
    26B printed the quoted phrase as a heading and stopped — both reruns of one
    session ended on it with nothing underneath. The prompts now ask for what
    the paragraph must say, and a guard strips an empty heading that gets
    through anyway. This column says the guard fired: the prompt did not hold
    for this run's model, which is worth seeing across runs before it is worth
    anything else.

    Never set for a hook with something after it, or for "what's next" in the
    middle of the text. False on every run made before this column existed,
    which is literally true — nothing was removed from them — though it does not
    claim their summaries ended well.
    """

    summary_length: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary_instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    """What the campaign asked for when this summary was written (#1869), kept
    because a GM changes it. NULL length: a run from before the settings, which
    is the standard length with no instructions (``summary_style.of``)."""

    beats_collapsed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    """How many beats deduplication removed across this run's passes (#588).

    The total of both rules: two beats citing one transcript line for the same
    actor (#423), and — new with #588 — the same words at the same second, which
    a real run kept three pairs of because the copies' citations or actors had
    drifted apart. The split between the two is in the worker log.

    NULL means "not measured": every run made before this column existed, and
    every run that never extracted beats (prose mode, or no resolved speakers).
    A run that extracted beats and then fell back to prose still carries a
    number, because its beats are still stored and this describes them. 0 is the
    stronger claim that dedupe ran and found nothing to collapse — the
    convention :attr:`hallucination_drops` set.
    """

    recomposed_from_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("summarisation_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    """The run a GM corrected to produce this one (#424), or NULL for a run the
    pipeline made from the transcript.

    A recomposed run never re-extracts: its beats are the source run's, copied,
    with the GM's strikes and rewrites applied, and only the compose step ran
    again. The source is left exactly as the model produced it, so this pointer
    is what pairs the model's reading with the GM's verdict on it.
    """

    corrected_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    """The GM who asked for the recompose (#424). NULL on every pipeline run."""

    previous_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    """The session summary this run replaced, whoever wrote it (#424).

    A regenerate replaces hand edits along with the model's prose, and #401 is
    the record of what happens when something a GM wrote disappears with no way
    back. This is the way back: ``restore-previous-summary`` puts it on the
    session again. NULL on pipeline runs, which never kept one.

    The one place summary prose is stored on this table, deliberately and only
    for this purpose — see :attr:`unsupported_sentences` for why the table
    otherwise keeps counts, never text.
    """

    fact_suggestions: Mapped[dict | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    """What the fact-suggestion pass did after this run (#1280): ``{pages_asked,
    suggested, dropped_no_quote, dropped_unsupported, dropped_same, failed_calls}``. Counts only, no
    text. NULL means nobody has asked about this session (every run before
    #1280), which is what the backfill looks for; written on the session's
    newest run.
    """

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        # clock_timestamp(), not now(): now() is transaction-start time, so two
        # runs written in one transaction tie and "newest first" stops meaning
        # anything. In production each run is its own task and the distinction
        # never shows, which is exactly how a sort key like this stays wrong
        # until something depends on it.
        server_default=text("clock_timestamp()"),
        nullable=False,
    )

    beats: Mapped[list["SessionBeat"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="SessionBeat.t_start, SessionBeat.t_end",
    )

    @property
    def hallucinations_dropped(self) -> int:
        """How many segments the filter removed in total, 0 when nothing is recorded.

        Derived rather than stored: a second column holding the sum of the first is
        a thing that can disagree with it. 0 reads correctly for both "nothing was
        dropped" and "this run predates the filter" — the distinction is
        ``hallucination_drops is None``, which a reader that needs it can ask.
        """
        return sum((self.hallucination_drops or {}).values())

    __table_args__ = (
        Index("ix_summarisation_runs_session", "session_id", "created_at"),
    )


class SessionBeat(Base):
    """One extracted event, and the verdict the code validator reached on it."""

    __tablename__ = "session_beats"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("summarisation_runs.id", ondelete="CASCADE"),
        nullable=False,
    )

    t_start: Mapped[float] = mapped_column(Float, nullable=False)
    t_end: Mapped[float] = mapped_column(Float, nullable=False)
    actors: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default="{}"
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)

    evidence_seconds: Mapped[list[int]] = mapped_column(
        ARRAY(Integer), nullable=False, server_default="{}"
    )
    """The transcript timestamps this beat cited.

    Kept as the numbers rather than as rendered text so tracing a beat back to
    its lines stays a lookup, and does not depend on the rendered transcript
    format — which #345 changed once already.
    """

    narrated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )

    problems: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default="{}"
    )
    """Why validation rejected it, in the validator's own words — empty when it
    passed. This is the column that makes a flagged beat visible to someone
    other than a log reader, which is the whole point of flagging rather than
    dropping (#333)."""

    repairs: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default="{}"
    )
    """What the validator corrected so this beat could be trusted (#333).

    Distinct from ``problems``: a repaired beat *passed*. The commonest entry is
    a range re-anchored onto the beat's own verified citations, because the model
    declared a time its evidence does not support — the failure the
    ``scrambled_chronology`` eval fixture was built to demonstrate.

    Recorded because a silent correction is indistinguishable from a correct
    answer, and a GM comparing a summary against their memory of the session
    deserves to know which timestamps the model got right and which the code
    fixed for it.
    """

    gm_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    """What a GM did to this beat before it was composed (#424): ``struck``
    (kept out of the prose), ``rewritten`` (its ``summary`` is now the GM's
    text), or NULL for a beat as the model extracted it.

    Only ever set on a *recomposed* run's copy. The run the model produced is
    never edited, so a beat with this set always has a counterpart without it on
    the run named by ``SummarisationRun.recomposed_from_run_id``.

    A rewritten beat is narrated even if the original failed validation: the GM
    vouches for it. Its ``problems`` stay as the validator wrote them, so the
    record still says what the machine concluded.
    """

    gm_original_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    """The model's wording of this beat, kept whenever :attr:`gm_action` is set.

    For a rewritten beat it is what the GM replaced; for a struck one it is the
    text that was struck. Either way the model's claim and the GM's verdict sit
    on one row, which is also the labelled false-event data #586 wants.
    """

    gm_original_actors: Mapped[list[str] | None] = mapped_column(
        ARRAY(Text), nullable=True
    )
    """Who the model said was involved, kept when a GM changed the people (#1190).

    The model's own list, so what the GM corrected stays in front of them and the
    pair is labelled attribution data (#349, #586). NULL when :attr:`actors` is the
    model's own, which includes people set back to what the model said, and an
    event the GM left alone. An empty list is the stronger claim that the model
    named nobody and the GM added people. Independent of :attr:`gm_action`; only
    ever set on a recomposed run's copy.
    """

    gm_original_kind: Mapped[str | None] = mapped_column(Text, nullable=True)
    """The model's kind, kept when a GM relabelled this beat (#607) — story to
    table note, table note to story, or one story kind to another.

    NULL when :attr:`kind` is the model's own, which includes a beat relabelled
    back to what the model said. Independent of :attr:`gm_action`: a relabel
    changes what an event *is*, not whether it happened or how it is worded, so
    a beat can be rewritten and relabelled at once. Only ever set on a
    recomposed run's copy.
    """

    gm_emphasised: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    """A GM said the summary must include this event (#607).

    An emphasised beat is composed *on top of* the compose cap rather than
    competing for one of its slots (``beat_service.select_beats_for_compose``),
    is marked as essential in the compose prompt, and counts as required by the
    dropped-event retry. Like a rewrite, the GM vouches for it, so it is narrated
    even if the validator rejected it; its ``problems`` stay as written. Never
    true of a table note or a struck beat — a correction that makes a beat one
    of those drops its emphasis. Only ever set on a recomposed run's copy.
    """

    run: Mapped["SummarisationRun"] = relationship(back_populates="beats")

    @property
    def ok(self) -> bool:
        return not self.problems

    __table_args__ = (
        CheckConstraint(
            "gm_action IN ('struck', 'rewritten')",
            name="ck_session_beats_gm_action",
        ),
        Index("ix_session_beats_run", "run_id", "t_start"),
        # Finding every beat that failed, across a campaign's sessions, is the
        # accuracy-over-time query #333 asks for; without this it is a scan.
        Index(
            "ix_session_beats_problems",
            "run_id",
            postgresql_where=text("array_length(problems, 1) > 0"),
        ),
    )
