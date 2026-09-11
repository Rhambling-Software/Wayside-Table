"""Reading back the events a summary was built from (#332, #333, #424).

The write side lives in `reminder_tasks._persist_summarisation_run`. This is the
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

from app.models.session_beat import SessionBeat, SummarisationRun
from app.schemas.session_beat import (
    BeatAnchor,
    BeatEvidenceLine,
    SessionBeatResponse,
    SessionEventLogEntry,
    SessionEventLogResponse,
    SummarisationRunResponse,
)
from app.services import beat_service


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
    """
    return [
        beat_service.BeatValidation(
            beat=beat_service.Beat(
                t_start=int(beat.t_start),
                t_end=int(beat.t_end),
                actors=tuple(beat.actors or ()),
                kind=beat.kind,
                summary=beat.summary,
                evidence=tuple(
                    int(seconds) for seconds in (beat.evidence_seconds or ())
                ),
                narrated=bool(beat.narrated),
            ),
            problems=tuple(beat.problems or ()),
            repairs=tuple(beat.repairs or ()),
        )
        for beat in beats
    ]


def event_log(run: SummarisationRun | None) -> SessionEventLogResponse:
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
    """
    if run is None:
        return SessionEventLogResponse(run_id=None, created_at=None, events=[])
    return SessionEventLogResponse(
        run_id=run.id,
        created_at=run.created_at,
        events=[
            SessionEventLogEntry(
                timestamp=entry.timestamp,
                range_label=entry.range_label,
                kind=entry.kind,
                actors=list(entry.actors),
                summary=entry.summary,
            )
            for entry in beat_service.render_event_log(_as_validations(list(run.beats)))
        ],
    )


async def latest_event_log(
    db: AsyncSession, session_id: uuid.UUID
) -> SessionEventLogResponse:
    """The event log of *session_id*'s most recent summarisation."""
    return event_log(await latest_run(db, session_id))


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
        # As stored. The names are this run's — a character renamed since is
        # still what the transcript it produced was corrected to (#579).
        name_snaps=run.name_snaps,
        # Which windows produced nothing, as stored (#572). The summary carries
        # the same fact in prose; this is it in a form a client can count.
        windows_failed=run.windows_failed,
        # As stored (#588, #595): null for a run that never extracted beats.
        beats_collapsed=run.beats_collapsed,
        hook_dropped=run.hook_dropped,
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
            BeatAnchor(timestamp=timestamp, summary=summary)
            for timestamp, summary in beat_service.render_summary_anchors(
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
            )
            for beat in beats
        ],
    )
