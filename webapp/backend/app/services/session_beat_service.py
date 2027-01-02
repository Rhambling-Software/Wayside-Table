"""Reading back the events a summary was built from (#332, #333, #424).

The write side lives in `recording_tasks._persist_summarisation_run`. This is the
read side: assembling a run's beats with their cited transcript lines resolved,
so a GM can see what the summary was made from and which events the validator
could not confirm.

Resolution happens here rather than in the router because a cited timestamp is
only meaningful against a transcript, and which lines a stamp maps to is the
same question `beat_service.build_transcript_index` answers for validation. One
notion of "what line is at this second", not two.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.session_beat import (
    GM_ACTION_REWRITTEN,
    GM_ACTION_STRUCK,
    SessionBeat,
    SummarisationRun,
)
from app.schemas.session_beat import (
    BeatAnchor,
    BeatEvidenceLine,
    SessionBeatResponse,
    SessionEventLogEntry,
    SessionEventLogResponse,
    SummarisationRunResponse,
)
from app.services import beat_service, summary_style


async def list_runs(db: AsyncSession, session_id: uuid.UUID) -> list[SummarisationRun]:
    """Every summarisation of a session, newest first.

    Plural on purpose. Reprocessing appends rather than replaces, and #423
    established two runs over the same audio genuinely differ — so comparing
    them is a real thing a GM will want to do.
    """
    rows = (
        (
            await db.execute(
                select(SummarisationRun)
                .options(selectinload(SummarisationRun.beats))
                .where(SummarisationRun.session_id == session_id)
                .order_by(SummarisationRun.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


async def latest_run(
    db: AsyncSession, session_id: uuid.UUID
) -> SummarisationRun | None:
    runs = await list_runs(db, session_id)
    return runs[0] if runs else None


async def latest_run_id(db: AsyncSession, session_id: uuid.UUID) -> uuid.UUID | None:
    """The id of *session_id*'s newest run, without loading any beats."""
    return await db.scalar(
        select(SummarisationRun.id)
        .where(SummarisationRun.session_id == session_id)
        .order_by(SummarisationRun.created_at.desc())
        .limit(1)
    )


async def get_run(
    db: AsyncSession, session_id: uuid.UUID, run_id: uuid.UUID
) -> SummarisationRun | None:
    """One run of *session_id*, beats loaded — or None if it is another
    session's, so a run id alone can never reach across sessions."""
    return await db.scalar(
        select(SummarisationRun)
        .options(selectinload(SummarisationRun.beats))
        .where(
            SummarisationRun.id == run_id,
            SummarisationRun.session_id == session_id,
        )
    )


def as_validation(beat: SessionBeat) -> beat_service.BeatValidation:
    """One stored row back into the shape the renderers and compose take.

    A GM-rewritten beat comes back ``ok`` whatever the validator said (#424):
    the GM vouched for it, and that is the whole meaning of rewriting one. Its
    ``problems`` stay on the row, where the record of what the machine concluded
    belongs; they are left off *this* value because every consumer of it reads
    ``ok`` as "narrate this", and a GM's correction that could not be narrated
    would be a correction that did nothing.

    A GM-emphasised beat (#607) is vouched for in the same way and for the same
    reason, and comes back with ``emphasised`` set, which is what puts it on top
    of the compose cap and marks it in the compose input. ``kind`` is the row's,
    which on a relabelled beat is the GM's label.
    """
    emphasised = bool(beat.gm_emphasised)
    vouched = beat.gm_action == GM_ACTION_REWRITTEN or emphasised
    problems = () if vouched else tuple(beat.problems or ())
    return beat_service.BeatValidation(
        beat=beat_service.Beat(
            t_start=int(beat.t_start),
            t_end=int(beat.t_end),
            actors=tuple(beat.actors or ()),
            kind=beat.kind,
            summary=beat.summary,
            evidence=tuple(int(seconds) for seconds in (beat.evidence_seconds or ())),
            narrated=bool(beat.narrated),
            emphasised=emphasised,
        ),
        problems=problems,
        repairs=tuple(beat.repairs or ()),
    )


def _as_validations(beats: list[SessionBeat]) -> list[beat_service.BeatValidation]:
    """Stored rows back into the shape the renderers take (#568).

    The renderers in ``beat_service`` are pure functions over
    ``BeatValidation``, and they are the only place that knows which stamp
    anchors a beat and which beats belong in a chronological list. Reading rows
    into that shape means the read path uses those answers instead of a second
    copy of them — ``to_response``'s ``anchors`` was such a copy, written inline
    because the types did not line up.

    Lossless in the direction that matters: every field a renderer touches comes
    off the row. ``t_start``/``t_end`` are floats in the database and whole
    seconds in the dataclass, which is the resolution
    ``format_timestamp`` prints anyway.

    A struck beat (#424) is left out: it is what a GM said did not happen, so it
    anchors nothing and is composed from nowhere. Every row a pipeline run
    produced has no ``gm_action``, so for those this is every row, as before.
    """
    return [as_validation(beat) for beat in beats if beat.gm_action != GM_ACTION_STRUCK]


def narratable_validations(
    beats: list[SessionBeat],
) -> list[beat_service.BeatValidation]:
    """What a corrected run's compose step is handed (#424).

    Struck beats never reach compose, and rewritten ones do as their new text.
    The same filter the anchors and the event log use, named for the caller
    that most needs it to be the same one.
    """
    return _as_validations(beats)


def event_log(
    run: SummarisationRun | None, *, is_gm: bool = False
) -> SessionEventLogResponse:
    """Every verified event of *run*, timestamped and in order (#568).

    Computed on read from the stored beats rather than stored as a rendered log
    at write time. The beats are already persisted per run with their ranges,
    actors, kinds, citations and verdicts (``session_beats`` exists precisely so
    they outlive the task that made them), so a second stored copy could only
    ever drift from them — and it would drift in the direction that matters,
    since a GM edit or an erasure changes what the beats mean without touching a
    frozen blob. Rendering costs one already-eager-loaded relationship and a
    sort.

    A run with no verified beat, and no run at all, both come back as an empty
    list rather than an error: a session summarised before beats were persisted
    has nothing to show and never will, and a client should read empty as "no
    log" and render nothing.

    **A GM's corrections (#424) are rendered for the audience reading them.**
    Everyone sees a rewritten event as its corrected text; it is listed even if
    the model's version failed validation, because it is in the summary now and
    the log is the summary's events. A struck event is *never* sent to a
    player. A GM (*is_gm*) gets it back marked ``struck`` — only if it would have
    been listed before it was struck — and gets a rewritten event's original
    wording, so what they corrected stays in front of them.

    **Relabels and emphasis (#607) are the same split.** Everyone gets the
    result: ``kind`` is the GM's label, so an event relabelled as a table note
    is folded like any table note and one relabelled as story is an ordinary
    row, and an emphasised event that failed validation is listed because it is
    in the summary now. Only a GM gets the markers — ``original_kind``, the
    model's kind, and ``emphasised``. Both are null for a player.
    """
    if run is None:
        return SessionEventLogResponse(run_id=None, created_at=None, events=[])

    listed: list[tuple[SessionBeat, beat_service.BeatValidation]] = []
    for beat in run.beats:
        # The model's verdict, not the GM's: a struck beat is listed for a GM
        # exactly when its unstruck self would have been, and never for anyone
        # else. `as_validation` reads a struck row's own problems, so the `ok`
        # test below does the first half.
        if beat.gm_action == GM_ACTION_STRUCK and not is_gm:
            continue
        validation = as_validation(beat)
        if validation.ok:
            listed.append((beat, validation))

    # Chronology from `beat_service`, never re-derived here. Every validation
    # handed over is `ok`, so the renderer keeps all of them in the order given
    # — which is what lets each rendered row be paired with the row it came from.
    by_identity = {id(validation): beat for beat, validation in listed}
    ordered = beat_service.in_time_order([validation for _, validation in listed])
    entries = beat_service.render_event_log(ordered)

    events: list[SessionEventLogEntry] = []
    for validation, entry in zip(ordered, entries):
        beat = by_identity[id(validation)]
        rewritten = beat.gm_action == GM_ACTION_REWRITTEN
        events.append(
            SessionEventLogEntry(
                timestamp=entry.timestamp,
                range_label=entry.range_label,
                kind=entry.kind,
                actors=list(entry.actors),
                summary=entry.summary,
                beat_id=beat.id,
                gm_action=beat.gm_action if is_gm else None,
                original_summary=(
                    beat.gm_original_summary if is_gm and rewritten else None
                ),
                original_kind=beat.gm_original_kind if is_gm else None,
                original_actors=(
                    list(beat.gm_original_actors)
                    if is_gm and beat.gm_original_actors is not None
                    else None
                ),
                emphasised=bool(beat.gm_emphasised) if is_gm else None,
            )
        )
    return SessionEventLogResponse(
        run_id=run.id, created_at=run.created_at, events=events
    )


async def latest_event_log(
    db: AsyncSession, session_id: uuid.UUID, *, is_gm: bool = False
) -> SessionEventLogResponse:
    """The event log of *session_id*'s most recent summarisation."""
    return event_log(await latest_run(db, session_id), is_gm=is_gm)


def _resolve_evidence(
    beat: SessionBeat, index: dict[int, list]
) -> list[BeatEvidenceLine]:
    """Turn a beat's cited seconds into displayable lines.

    A stamp that no longer resolves still comes back, with null text: a GM edit
    can remove a cited line and erasure redacts spoken text while keeping the
    timeline, and in both cases "this beat cited here, and here is now empty" is
    worth seeing. Dropping the entry would quietly shorten the evidence list and
    make a beat look less supported than it was when it was validated.
    """
    lines: list[BeatEvidenceLine] = []
    for seconds in beat.evidence_seconds:
        matches = index.get(int(seconds)) or []
        if not matches:
            lines.append(
                BeatEvidenceLine(
                    seconds=int(seconds),
                    timestamp=beat_service.format_timestamp(int(seconds)),
                )
            )
            continue
        for line in matches:
            lines.append(
                BeatEvidenceLine(
                    seconds=int(seconds),
                    timestamp=beat_service.format_timestamp(int(seconds)),
                    speaker=line.speaker,
                    text=line.text,
                )
            )
    return lines


def to_response(
    run: SummarisationRun, transcript: str | None
) -> SummarisationRunResponse:
    """Render one run, resolving every citation against *transcript*."""
    index = beat_service.build_transcript_index(transcript or "")
    beats = sorted(run.beats, key=lambda b: (b.t_start, b.t_end))
    style = summary_style.of(run)
    return SummarisationRunResponse(
        id=run.id,
        created_at=run.created_at,
        model=run.model,
        beats_extracted=run.beats_extracted,
        beats_valid=run.beats_valid,
        extraction_passes=run.extraction_passes,
        truncated=run.truncated,
        used_beats=run.used_beats,
        unsupported_sentences=run.unsupported_sentences,
        schema_degraded=run.schema_degraded,
        # The total is derived from the stored per-rule counts rather than kept
        # beside them, so the two cannot disagree (#569).
        hallucinations_dropped=run.hallucinations_dropped,
        hallucination_drops=run.hallucination_drops,
        transcription_losses=run.transcription_losses,
        # As stored. The names are this run's — a character renamed since is
        # still what the transcript it produced was corrected to (#579).
        name_snaps=run.name_snaps,
        # Which windows produced nothing, as stored (#572). The summary carries
        # the same fact in prose; this is it in a form a client can count.
        windows_failed=run.windows_failed,
        # As stored (#588, #595): null for a run that never extracted beats.
        beats_collapsed=run.beats_collapsed,
        hook_dropped=run.hook_dropped,
        summary_length=style.length,
        summary_instructions=style.instructions,
        # Which field the campaign's names rode in on (#577), as stored. The
        # switch that chose it is an environment variable, so re-deriving it
        # here would answer for today's setting rather than for this run's.
        vocabulary_style=run.vocabulary_style,
        # As stored, never re-derived: the gaps that applied when this summary
        # was written, not the ones that apply now (#358).
        capability_gaps=run.capability_gaps,
        # Built from the stored rows rather than recomputed from the transcript,
        # so an anchor always points at a line this run actually cited — even
        # after a GM edit moved the surrounding text (#334).
        #
        # Through `beat_service` rather than inline (#568). This was its own
        # copy of "which stamp anchors a beat, and which beats count", which is
        # the same question the event log under the summary now asks; two copies
        # is how a GM comes to be sent to one timestamp by the anchor and a
        # different one by the log row beside it.
        anchors=[
            BeatAnchor(timestamp=timestamp, summary=summary, actors=list(actors))
            for timestamp, summary, actors in beat_service.render_summary_anchors_with_people(
                _as_validations(beats)
            )
        ],
        speaker_legend=run.speaker_legend,
        beats=[
            SessionBeatResponse(
                id=beat.id,
                t_start=beat.t_start,
                t_end=beat.t_end,
                range_label=(
                    f"{beat_service.format_timestamp(int(beat.t_start))}-"
                    f"{beat_service.format_timestamp(int(beat.t_end))}"
                ),
                actors=list(beat.actors),
                kind=beat.kind,
                summary=beat.summary,
                narrated=beat.narrated,
                verified=beat.ok,
                repairs=list(beat.repairs),
                problems=list(beat.problems),
                evidence=_resolve_evidence(beat, index),
                gm_action=beat.gm_action,
                gm_original_summary=beat.gm_original_summary,
                gm_original_kind=beat.gm_original_kind,
                gm_original_actors=(
                    None
                    if beat.gm_original_actors is None
                    else list(beat.gm_original_actors)
                ),
                gm_emphasised=bool(beat.gm_emphasised),
            )
            for beat in beats
        ],
        # Provenance of a GM-corrected run (#424); null on pipeline runs.
        recomposed_from_run_id=run.recomposed_from_run_id,
        corrected_by_id=run.corrected_by_id,
        previous_summary=run.previous_summary,
    )
