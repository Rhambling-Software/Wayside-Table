"""Correct the events behind a summary, then compose it again (#424).

Some errors are true to the transcript, so no model and no detector can catch
them. The GM said "You're in Ironroot Hold", meaning "you were"; the event
verified, because it was said; every summary since has put the party there. The
GM is the only party who knows, so the GM can strike an event or rewrite it, and
have the summary composed again from the corrected list.

Rules this module keeps, all owner-approved:

* **Runs are append-only.** A correction never edits the run the model produced.
  Regenerating writes a *new* run: a copy of the source's beats with the
  corrections applied, plus ``recomposed_from_run_id`` and ``corrected_by_id``.
* **Compose only.** No re-extraction, no transcription. The header is built the
  way process_audio builds it, with the *source run's* stored speaker legend,
  and the compose step is ``summary_writer.compose_from_validations`` — the same
  function process_audio calls, not a copy of it.
* **Every correction keeps the original.** ``gm_action`` plus
  ``gm_original_summary`` on the copied beat. A rewritten beat is narrated even
  if it failed validation (the GM vouches for it) and keeps its ``problems``;
  a struck beat is copied and never reaches compose.
* **The summary being replaced is kept** on the new run as ``previous_summary``.
* **A failure leaves ``sessions.summary`` untouched** and is recorded on the
  session, where the page shows it.

Two more corrections since #607, independent of ``gm_action``:

* **Relabel** changes a beat's ``kind`` — story to table note (``table_admin``,
  never narrated) or back, with a story kind — and keeps the model's kind in
  ``gm_original_kind``.
* **Emphasise** marks a beat the summary must include (``gm_emphasised``). It is
  composed on top of the compose cap and marked in the compose input, and like a
  rewrite it is narrated even if it failed validation. ``unemphasise`` takes a
  carried-over emphasis off again.

One beat may take several corrections at once if they make sense together — see
:func:`apply_corrections` for the rules.

The job's status lives on the session, in the shape the lore run uses (#416):
a status, an error, and a timestamp the staleness rule reads.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import ai_use, usage_service
from app.enqueue import off_loop
from app.models.session import Session
from app.models.session_beat import (
    GM_ACTION_REWRITTEN,
    GM_ACTION_STRUCK,
    SessionBeat,
    SummarisationRun,
)
from app.models.session_pending_correction import SessionPendingCorrection
from app.models.session_summary_version import SessionSummaryVersion
from app.models.session_summary_version import SOURCE_REWRITE
from app.models.text_version import SOURCE_PUT_BACK
from app.schemas.session_beat import (
    MAX_ACTOR_CHARS,
    MAX_EVENT_ACTORS,
    MAX_REWRITE_CHARS,
)
from app.services import beat_service, session_beat_service, summary_versions

log = logging.getLogger(__name__)

STATUS_PENDING = "pending"
STATUS_DONE = "done"
STATUS_FAILED = "failed"

ACTION_STRIKE = "strike"
ACTION_REWRITE = "rewrite"
ACTION_RELABEL = "relabel"
ACTION_EMPHASISE = "emphasise"
ACTION_UNEMPHASISE = "unemphasise"

# How long a recompose may sit at `pending` before a GM may ask again over it.
#
# The job is one compose call, at most one retry for dropped events, and — only
# for a run too long for the context — a condensing pass first. Each prose call
# is bounded by the provider's prose timeout (10 minutes on a GPU), so two of
# them is twenty; thirty minutes sits clear of that without leaving a GM staring
# at a spinner all evening. The same figure as LORE_GENERATION_STALE_AFTER, and
# twice DRAFT_STALE_AFTER, which guards a single call.
RECOMPOSE_STALE_AFTER = timedelta(minutes=30)

# Enough of a provider's error to act on, not enough to become a place a
# provider's whole response body is stored.
_MAX_ERROR_CHARS = 500


class CorrectionError(ValueError):
    """A correction the request itself makes impossible. Maps to 422."""


class RecomposeError(RuntimeError):
    """The job could not produce a summary. Recorded on the session as failed."""


@dataclass(frozen=True)
class Correction:
    beat_id: uuid.UUID
    action: str
    summary: str | None = None
    kind: str | None = None
    actors: tuple[str, ...] | None = None
    """Who was involved, on a rewrite (#1190). None leaves the people alone;
    an empty tuple is the event with nobody."""

    @classmethod
    def from_payload(cls, raw) -> "Correction":
        """From a request model or from the task's JSON arguments.

        A payload queued before #607 has no ``kind``, and one queued before #1190
        no ``actors``; both read as None, which is what every action it could
        have carried expects.
        """
        get = raw.get if isinstance(raw, dict) else lambda key: getattr(raw, key, None)
        actors = get("actors")
        return cls(
            beat_id=uuid.UUID(str(get("beat_id"))),
            action=get("action"),
            summary=get("summary"),
            kind=get("kind"),
            actors=None if actors is None else tuple(actors),
        )

    def as_payload(self) -> dict:
        """JSON-safe, for the Celery task's arguments."""
        return {
            "beat_id": str(self.beat_id),
            "action": self.action,
            "summary": self.summary,
            "kind": self.kind,
            "actors": None if self.actors is None else list(self.actors),
        }


# ── Status ────────────────────────────────────────────────────────────────────


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def is_stale(session: Session, *, now: datetime | None = None) -> bool:
    """Pending for longer than a job can take — safe to supersede."""
    if session.summary_recompose_status != STATUS_PENDING:
        return False
    requested = _aware(session.summary_recompose_requested_at)
    if requested is None:
        # A pending row with no stamp is "unknown", read as still running, as
        # the lore guard reads a run with no progress stamp: refusing costs a
        # GM one click, guessing the other way pays for a second compose.
        return False
    return (now or datetime.now(timezone.utc)) - requested >= RECOMPOSE_STALE_AFTER


def is_in_flight(session: Session, *, now: datetime | None = None) -> bool:
    """A job is pending and not yet stale: a second request must be refused."""
    return session.summary_recompose_status == STATUS_PENDING and not is_stale(
        session, now=now
    )


def status_payload(session: Session) -> dict:
    """What the page polls, as the status response carries it."""
    return {
        "status": session.summary_recompose_status,
        "error": session.summary_recompose_error,
        "requested_at": session.summary_recompose_requested_at,
        "run_id": session.summary_recompose_run_id,
        "stale": is_stale(session),
    }


def mark_pending(session: Session) -> datetime:
    """Stamp a new job on *session*; returns the stamp, which is its identity."""
    requested_at = datetime.now(timezone.utc)
    session.summary_recompose_status = STATUS_PENDING
    session.summary_recompose_error = None
    session.summary_recompose_requested_at = requested_at
    session.summary_recompose_run_id = None
    return requested_at


def mark_failed(session: Session, message: str) -> None:
    session.summary_recompose_status = STATUS_FAILED
    session.summary_recompose_error = (message or "")[:_MAX_ERROR_CHARS] or (
        "The summary could not be regenerated."
    )


# ── Applying corrections ─────────────────────────────────────────────────────


def _model_wording(beat: SessionBeat) -> str:
    """What the model wrote — on a copy of a copy, the first model's words."""
    return beat.gm_original_summary or beat.summary


def _model_kind(beat: SessionBeat) -> str:
    """The model's kind — on a copy of a copy, the first model's label."""
    return beat.gm_original_kind or beat.kind


def _model_actors(beat: SessionBeat) -> list[str]:
    """Who the model said was involved — on a copy of a copy, the first model's."""
    if beat.gm_original_actors is not None:
        return list(beat.gm_original_actors)
    return list(beat.actors or [])


def clean_actors(raw) -> tuple[str, ...]:
    """*raw* as the people an event is stored with (#1190).

    Names trimmed, blanks and repeats (ignoring case) dropped, the first
    spelling kept, order kept. Raises :class:`CorrectionError` for a name too
    long or more people than one event holds. Pure; an empty list is allowed.
    """
    seen: set[str] = set()
    cleaned: list[str] = []
    for name in raw or ():
        name = " ".join(str(name).split())
        if not name or name.casefold() in seen:
            continue
        if len(name) > MAX_ACTOR_CHARS:
            raise CorrectionError(
                f"A name on an event is at most {MAX_ACTOR_CHARS} characters."
            )
        seen.add(name.casefold())
        cleaned.append(name)
    if len(cleaned) > MAX_EVENT_ACTORS:
        raise CorrectionError(
            f"An event names at most {MAX_EVENT_ACTORS} people; this one has "
            f"{len(cleaned)}."
        )
    return tuple(cleaned)


def _describe_kind(kind: str) -> str:
    return "a table note" if kind == beat_service.TABLE_ADMIN else f"'{kind}'"


def _check_entry(correction: Correction, beat: SessionBeat) -> None:
    """The rules one entry must meet on its own, against the beat it names."""
    action = correction.action
    if correction.summary is not None and action != ACTION_REWRITE:
        if action == ACTION_STRIKE:
            raise CorrectionError("A struck event takes no replacement text.")
        raise CorrectionError(
            f"Only a rewrite takes replacement text; {action} does not."
        )
    if correction.actors is not None and action != ACTION_REWRITE:
        raise CorrectionError(
            f"Only a reword sets who was involved; {action} does not. Reword the "
            "event to change its people."
        )
    if correction.kind is not None and action != ACTION_RELABEL:
        raise CorrectionError(
            f"Only a relabel takes a kind; {action} does not. Send a separate "
            "relabel for the same event to change its kind."
        )

    if action == ACTION_STRIKE:
        if beat.gm_action == GM_ACTION_STRUCK:
            raise CorrectionError("That event is already struck.")
    elif action == ACTION_REWRITE:
        clean_actors(correction.actors)
        text = (correction.summary or "").strip()
        if not text:
            raise CorrectionError("A corrected event needs its corrected text.")
        if len(text) > MAX_REWRITE_CHARS:
            raise CorrectionError(
                f"A corrected event is one sentence — keep it under "
                f"{MAX_REWRITE_CHARS} characters."
            )
    elif action == ACTION_RELABEL:
        if correction.kind not in beat_service.BEAT_TYPES:
            raise CorrectionError(
                "A relabeled event needs its new kind: one of "
                f"{', '.join(beat_service.BEAT_TYPES)} "
                f"({beat_service.TABLE_ADMIN} is a table note)."
            )
        if correction.kind == beat.kind:
            raise CorrectionError(
                f"That event is already {_describe_kind(correction.kind)}."
            )
    elif action == ACTION_EMPHASISE:
        if beat.gm_emphasised:
            raise CorrectionError("That event is already emphasised.")
    elif action == ACTION_UNEMPHASISE:
        if not beat.gm_emphasised:
            raise CorrectionError(
                "That event is not emphasised, so there is no emphasis to remove."
            )
    else:  # pragma: no cover — the request schema admits only the five
        raise CorrectionError(f"Unknown correction {action!r}.")


def _grouped(
    by_id: dict[uuid.UUID, SessionBeat], corrections: list[Correction]
) -> dict[uuid.UUID, dict[str, Correction]]:
    """*corrections* by beat, then by action — every entry and combination
    rule checked on the way (#607).

    Combinations are checked before each entry on its own, so a request that
    pairs two things that cannot go together is told that, rather than
    whichever of the pair happened to fail first on its own terms.
    """
    grouped: dict[uuid.UUID, dict[str, Correction]] = {}
    for correction in corrections:
        if correction.beat_id not in by_id:
            raise CorrectionError(
                f"Event {correction.beat_id} isn't part of this summary run."
            )
        actions = grouped.setdefault(correction.beat_id, {})
        if correction.action in actions:
            raise CorrectionError(
                f"Each event takes at most one {correction.action} per regenerate "
                f"— {correction.beat_id} is given it more than once."
            )
        actions[correction.action] = correction

    for beat_id, actions in grouped.items():
        if ACTION_STRIKE in actions and len(actions) > 1:
            others = ", ".join(
                sorted(action for action in actions if action != ACTION_STRIKE)
            )
            raise CorrectionError(
                "A struck event takes no other correction — it is kept out of "
                f"the summary whatever else is done to it. {beat_id} is also "
                f"given: {others}."
            )
        if ACTION_EMPHASISE in actions and ACTION_UNEMPHASISE in actions:
            raise CorrectionError(
                f"An event cannot be emphasised and un-emphasised at once — "
                f"{beat_id} is given both."
            )

    for correction in corrections:
        _check_entry(correction, by_id[correction.beat_id])
    return grouped


def apply_corrections(
    beats: list[SessionBeat], corrections: list[Correction]
) -> list[SessionBeat]:
    """Copies of *beats* with *corrections* applied, ready for a new run.

    Pure apart from constructing transient rows: nothing is added to a
    database session here, so the endpoint can call this to validate a request
    and the task can call it to build the run, and both get the same answer.

    **Several corrections may name one beat** (#607), when they make sense
    together:

    * at most one of each action per beat — one rewrite, one relabel, one
      emphasis;
    * a **strike excludes everything else**, because a struck event is not
      narrated whatever else is done to it;
    * **emphasis on a beat that ends up a table note is refused**, since a table
      note is never narrated — whether the same request relabels it or it
      already was one. For the same reason a struck beat (carried over from an
      earlier correction and not rewritten back) cannot be emphasised.

    A correction that takes a beat out of the story — a strike, or a relabel to
    a table note — drops an emphasis carried over from an earlier regenerate
    rather than refusing, because the GM has just said the event is not to be
    narrated and the emphasis could never be honoured.

    Raises :class:`CorrectionError` for anything the request makes impossible —
    a beat that is not this run's, the same action twice on one beat, a
    combination above, a rewrite with no text or too much, text or a kind on an
    action that takes neither, a relabel to an unknown kind or to the kind it
    already has, emphasising what is emphasised or un-emphasising what is not,
    striking what is already struck, or a set of corrections that leaves
    nothing to compose.
    """
    by_id = {beat.id: beat for beat in beats}
    grouped = _grouped(by_id, corrections)

    copies: list[SessionBeat] = []
    for beat in beats:
        actions = grouped.get(beat.id, {})
        gm_action = beat.gm_action
        gm_original = beat.gm_original_summary
        summary = beat.summary
        kind = beat.kind
        gm_original_kind = beat.gm_original_kind
        gm_original_actors = beat.gm_original_actors
        people = list(beat.actors or [])
        emphasised = bool(beat.gm_emphasised)

        if ACTION_STRIKE in actions:
            gm_original = _model_wording(beat)
            gm_action = GM_ACTION_STRUCK
            emphasised = False
        if ACTION_REWRITE in actions:
            gm_original = _model_wording(beat)
            gm_action = GM_ACTION_REWRITTEN
            summary = actions[ACTION_REWRITE].summary.strip()
            if actions[ACTION_REWRITE].actors is not None:
                # The GM's people (#1190). Set back to what the model said is no
                # change at all, as a relabel back to the model's kind is not.
                model_people = _model_actors(beat)
                people = list(clean_actors(actions[ACTION_REWRITE].actors))
                gm_original_actors = (
                    None
                    if [p.casefold() for p in people]
                    == [p.casefold() for p in model_people]
                    else model_people
                )
        if ACTION_RELABEL in actions:
            model_kind = _model_kind(beat)
            kind = actions[ACTION_RELABEL].kind
            # Relabelled back to what the model said is no relabel at all.
            gm_original_kind = None if kind == model_kind else model_kind
            if kind == beat_service.TABLE_ADMIN:
                emphasised = False
        if ACTION_EMPHASISE in actions:
            if kind == beat_service.TABLE_ADMIN:
                raise CorrectionError(
                    "A table note is never narrated, so it cannot be emphasised "
                    "— mark it as story as well, or leave the emphasis off."
                )
            if gm_action == GM_ACTION_STRUCK:
                raise CorrectionError(
                    "A struck event is never narrated, so it cannot be "
                    "emphasised — correct its text to bring it back first."
                )
            emphasised = True
        if ACTION_UNEMPHASISE in actions:
            emphasised = False

        copies.append(
            SessionBeat(
                t_start=beat.t_start,
                t_end=beat.t_end,
                actors=people,
                kind=kind,
                summary=summary,
                evidence_seconds=list(beat.evidence_seconds or []),
                narrated=bool(beat.narrated),
                # The validator's verdict travels with the copy unchanged. A
                # rewrite or an emphasis is narrated despite it (rule 6, #607)
                # but does not erase it: "the model's version failed, and the GM
                # vouched for it" is exactly the pair #586 wants labelled.
                problems=list(beat.problems or []),
                repairs=list(beat.repairs or []),
                gm_action=gm_action,
                gm_original_summary=gm_original,
                gm_original_kind=gm_original_kind,
                gm_original_actors=(
                    None if gm_original_actors is None else list(gm_original_actors)
                ),
                gm_emphasised=emphasised,
            )
        )

    narratable = [
        validation
        for validation in session_beat_service.narratable_validations(copies)
        if validation.ok and validation.beat.kind != beat_service.TABLE_ADMIN
    ]
    if not narratable:
        raise CorrectionError(
            "Nothing would be left to summarize — every event is struck or "
            "unverified. Correct an event instead of striking it, or keep one."
        )
    return copies


# ── Composing ─────────────────────────────────────────────────────────────────


def identities_from_legend(legend: list | None) -> list:
    """The source run's stored speaker legend, back as ``SpeakerIdentity``s.

    Stored rather than re-resolved (the run's own reason for keeping it): a
    member's active character can change (#330), and composing an old session
    with today's names would describe it with names nobody used at the time.

    ``character_name`` is not stored; the first of ``characters`` stands in for
    it, which is the active character — what ``resolve_speakers`` picks when no
    per-session override applies. The legend text only asks *whether* a player
    has a character, and the critic reads ``characters`` itself, so an override
    naming a different one changes nothing either reads.
    """
    from app.services.speaker_service import SpeakerIdentity

    identities = []
    for entry in legend or []:
        characters = tuple(entry.get("characters") or ())
        identities.append(
            SpeakerIdentity(
                owner_id=str(entry.get("owner_id") or ""),
                label=entry.get("label") or "",
                role=entry.get("role") or "unknown",
                display_name=entry.get("display_name") or "",
                character_name=characters[0] if characters else None,
                characters=characters,
            )
        )
    return identities


async def _compose(
    db: AsyncSession, session: Session, source: SummarisationRun, copies: list
):
    """Compose a summary from *copies* exactly as process_audio would.

    Returns ``(summary, record, model)``. Raises :class:`RecomposeError` when
    there is nothing to compose with or nothing came back.
    """
    from app.services import (
        campaign_service,
        llm_service,
        settings_service,
        summary_style,
        summary_writer,
        transcript_assembly,
    )
    from app.services.game_system_service import resolve_system_prompt_context
    from app.services.speaker_service import format_legend

    # The same assembly as process_audio, in the same order (see
    # recording_tasks, "campaign = await campaign_service.get_live_campaign").
    campaign = await campaign_service.get_live_campaign(db, session.campaign_id)
    campaign_name = campaign.name if campaign else "Wayside Table"
    game_system = (
        await resolve_system_prompt_context(db, campaign) if campaign else None
    )
    llm_cfg = await settings_service.get_llm_config(db, campaign_id=session.campaign_id)
    await ai_use.ask(db, session.campaign_id, "summary.regenerate", llm_cfg)
    if llm_cfg is None:
        raise RecomposeError(
            "No LLM endpoint is configured, so there is nothing to write the "
            "summary with. An admin can set one under Admin → AI models."
        )

    identities = identities_from_legend(source.speaker_legend)
    # Pronouns are read now, not taken from the source run (#999): the run
    # never stored any, on purpose, and someone who has changed theirs since
    # should be written about as they are now. A member who has left is not
    # in the roster, so the legend's old name for them brings nothing back.
    from app.retention import readable_transcript
    from app.services import pronoun_context

    # A transcript in the bin (#680) is read for nothing, this included: the
    # pages it names are then not looked up, and people's own pronouns still go.
    transcript = readable_transcript(session)
    header = summary_writer.summary_header(
        campaign_name,
        game_system,
        session.canonical_names or [],
        format_legend(identities),
        await pronoun_context.notes(
            db,
            session.campaign_id,
            world_text=transcript,
            identities=identities,
            context=f"recompose session={session.id}",
        ),
    )

    # The stretches the source run never read are still unread: the beats are
    # its beats. Resolved to time ranges the way the beats path resolves them,
    # from windows over the same compacted transcript under the same header. A
    # transcript edited since can move the boundaries; an index that no longer
    # exists is skipped, as it is there.
    missing_ranges: list[str] = []
    # Not from a transcript in the bin (#680): the stretches are then
    # simply not named, as for a session whose transcript has gone.
    if source.windows_failed and (transcript or "").strip():
        windows = summary_writer.extraction_windows(
            transcript_assembly.compact_transcript(transcript),
            header,
            llm_service.resolve_window(llm_cfg.context_tokens),
        )
        missing_ranges = [
            windows[index].range_label
            for index in source.windows_failed
            if 0 <= index < len(windows)
        ]

    record = summary_writer.SummarisationRecord(
        extraction_passes=source.extraction_passes,
        used_beats=True,
        # These describe the *beats*, which are the source's — no extraction
        # ran here, so nothing about them was measured again.
        schema_degraded=bool(source.schema_degraded),
        capability_gaps=source.capability_gaps,
        windows_failed=source.windows_failed,
        # The same transcript windows the source read (#1187).
        windows_read=source.windows_read,
        prompt_truncated=source.prompt_truncated,
        beats_collapsed=source.beats_collapsed,
        # The same transcript, missing the same speech (#1609).
        transcription_losses=source.transcription_losses,
        # hallucination_drops / name_snaps / vocabulary_style stay None: this
        # run did not transcribe, and None is "not measured on this run".
    )
    async with usage_service.recorded(
        session.campaign_id, "summary.regenerate", llm_cfg
    ):
        summary = await summary_writer.compose_from_validations(
            session_beat_service.narratable_validations(copies),
            header=header,
            identities=identities,
            target=llm_cfg,
            record=record,
            missing_ranges=missing_ranges,
            # The campaign's as they are now, which is how an older summary
            # comes to use settings changed since (#1869).
            style=summary_style.of(campaign),
        )
    if not (summary or "").strip():
        raise RecomposeError(
            "The model returned an empty summary — check the model and endpoint "
            "configuration."
        )
    return summary, record, llm_cfg.model


def _persist_run(
    db: AsyncSession,
    session: Session,
    *,
    source: SummarisationRun,
    copies: list[SessionBeat],
    record,
    model: str | None,
    corrected_by_id: uuid.UUID | None,
) -> SummarisationRun:
    """The new run and its copied beats. The caller flushes and commits."""
    run = SummarisationRun(
        session_id=session.id,
        model=model or None,
        # As the source stored it: the legend these beats were validated under.
        speaker_legend=source.speaker_legend,
        beats_extracted=len(copies),
        # The validator's verdicts, not the GM's. A rewrite does not make a
        # failed beat count as a validated one; the rate stays the machine's.
        beats_valid=sum(1 for beat in copies if not beat.problems),
        extraction_passes=source.extraction_passes,
        used_beats=True,
        unsupported_sentences=int(record.unsupported_sentences or 0),
        schema_degraded=bool(source.schema_degraded),
        capability_gaps=source.capability_gaps,
        truncated=bool(record.truncated),
        windows_failed=source.windows_failed,
        windows_read=record.windows_read,
        prompt_truncated=record.prompt_truncated,
        transcription_losses=record.transcription_losses,
        beats_collapsed=source.beats_collapsed,
        hook_dropped=bool(record.hook_dropped),
        summary_length=record.style.length if record.style else None,
        summary_instructions=record.style.instructions if record.style else None,
        recomposed_from_run_id=source.id,
        corrected_by_id=corrected_by_id,
        previous_summary=session.summary,
    )
    db.add(run)
    for copy in copies:
        copy.run = run
        db.add(copy)
    return run


async def run_recompose(
    db: AsyncSession,
    *,
    session_id: uuid.UUID,
    source_run_id: uuid.UUID,
    corrections: list,
    corrected_by_id: uuid.UUID | None,
    requested_at: datetime,
    expected_latest_run_id: uuid.UUID | None,
    pending_correction_ids: list[uuid.UUID] | None = None,
) -> None:
    """The Celery job's body: compose, and only then write anything.

    *pending_correction_ids* are the session's saved corrections this job was
    asked to apply (D31, ``use_pending``). They are deleted in the same
    transaction as the new summary is written, and only then: a job that fails
    — or is superseded, or finds the session summarised again — leaves them
    exactly where the GM left them, which is what "The summary was not
    changed" has to mean.

    Every LLM call happens before a single row is written, so a failure at any
    point before the final block leaves the session exactly as it was — summary
    included — apart from the status saying so.

    Three things can make a finished result unwanted, and all are checked under
    a row lock at the end rather than at the start, because a compose takes
    minutes:

    * **A newer request superseded this one** — a GM retried over a stale
      pending job. *requested_at* is this job's identity; if the session now
      carries a different one, this result is discarded and nothing is written,
      status included, because the status belongs to the newer job.
    * **The session was summarised again meanwhile** — an admin reprocess
      finished. Writing a summary composed from the older run's events over it
      would quietly undo the reprocess, so the job fails instead and says why.
    * **Somebody edited the summary meanwhile** (#1694) — their words stay, and
      the job says so.
    """
    session = await db.get(Session, session_id)
    if session is None:
        log.warning("recompose: session %s no longer exists", session_id)
        return
    if _aware(session.summary_recompose_requested_at) != _aware(requested_at):
        log.info("recompose: session %s — superseded before it started", session_id)
        return
    if session.summary_recompose_status == STATUS_DONE:
        # The same message delivered twice: its work is done and paid for.
        log.info("recompose: session %s — already done", session_id)
        return
    written_over = session.summary

    try:
        source = await session_beat_service.get_run(db, session.id, source_run_id)
        if source is None:
            raise RecomposeError("That summary run no longer exists.")
        try:
            copies = apply_corrections(
                list(source.beats), [Correction.from_payload(c) for c in corrections]
            )
        except CorrectionError as exc:
            raise RecomposeError(str(exc)) from exc
        summary, record, model = await _compose(db, session, source, copies)
    except Exception as exc:  # noqa: BLE001 — shown on the page, never swallowed
        log.warning("recompose: session %s failed: %s", session_id, type(exc).__name__)
        await _record_failure(
            db, session_id, requested_at, str(exc) or type(exc).__name__
        )
        return

    # ── Everything below writes; nothing below calls a model ────────────────
    locked = await db.scalar(
        select(Session)
        .where(Session.id == session_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        return
    if _aware(locked.summary_recompose_requested_at) != _aware(requested_at):
        log.info("recompose: session %s — superseded; result discarded", session_id)
        return
    if locked.summary_recompose_status == STATUS_DONE:
        return  # a second delivery got here first
    if (
        await session_beat_service.latest_run_id(db, session_id)
        != expected_latest_run_id
    ):
        mark_failed(
            locked,
            "This session was summarized again while the regeneration was "
            "running, so nothing was changed. Correct the new summary's events "
            "instead.",
        )
        await db.commit()
        return
    if locked.summary != written_over or await _edited_since(
        db, session_id, requested_at
    ):
        mark_failed(
            locked,
            "The summary was edited while it was being regenerated, so the edit "
            "was kept. Regenerate it again to replace the edit.",
        )
        await db.commit()
        return

    try:
        async with db.begin_nested():
            run = _persist_run(
                db,
                locked,
                source=source,
                copies=copies,
                record=record,
                model=model,
                corrected_by_id=corrected_by_id,
            )
            await db.flush()
            locked.summary = summary
            # A version of every write (IS-379), in this same savepoint, so a
            # summary is never saved without its history row or the reverse.
            summary_versions.record(
                db,
                locked,
                source=SOURCE_REWRITE,
                created_by_id=corrected_by_id,
                run_id=run.id,
                correction_count=len(corrections),
            )
            # The #403 concurrency token, stamped from the wall clock as the
            # hand-edit path does, so a GM with the editor open gets a 409
            # rather than silently overwriting what this just wrote.
            locked.updated_at = datetime.now(timezone.utc)
            locked.summary_recompose_status = STATUS_DONE
            locked.summary_recompose_error = None
            locked.summary_recompose_run_id = run.id
            if pending_correction_ids:
                # Applied, so no longer pending (D31). By id, not "all of this
                # session's": a row saved while this job ran was not in it.
                await db.execute(
                    delete(SessionPendingCorrection).where(
                        SessionPendingCorrection.session_id == session_id,
                        SessionPendingCorrection.id.in_(pending_correction_ids),
                    )
                )
            await db.flush()
    except Exception as exc:  # noqa: BLE001 — the savepoint kept the summary
        log.warning(
            "recompose: session %s could not be saved: %s",
            session_id,
            type(exc).__name__,
        )
        await _record_failure(
            db, session_id, requested_at, "The regenerated summary could not be saved."
        )
        return
    await db.commit()
    log.info(
        "recompose: session %s — run %s from %s, %d beat(s), %d struck, "
        "%d rewritten, %d relabelled, %d emphasised",
        session_id,
        run.id,
        source.id,
        len(copies),
        sum(1 for beat in copies if beat.gm_action == GM_ACTION_STRUCK),
        sum(1 for beat in copies if beat.gm_action == GM_ACTION_REWRITTEN),
        sum(1 for beat in copies if beat.gm_original_kind),
        sum(1 for beat in copies if beat.gm_emphasised),
    )

    # A summary changed after the fact, exactly as a hand edit changes it: the
    # storyline and title suggestions follow it; the once-only side
    # effects (recap email, lore proposals) do not fire again.
    await announce_summary_changed(db, locked)


async def _edited_since(
    db: AsyncSession, session_id: uuid.UUID, requested_at: datetime
) -> bool:
    """Whether the summary was written after this job was asked for, and so
    perhaps before a worker picked it up."""
    return bool(
        await db.scalar(
            select(SessionSummaryVersion.id)
            .where(
                SessionSummaryVersion.session_id == session_id,
                SessionSummaryVersion.created_at > requested_at,
            )
            .limit(1)
        )
    )


async def _record_failure(
    db: AsyncSession, session_id: uuid.UUID, requested_at: datetime, message: str
) -> None:
    """Mark the job failed — unless a newer one has taken its place."""
    session = await db.scalar(
        select(Session)
        .where(Session.id == session_id)
        .execution_options(populate_existing=True)
    )
    if session is None:
        return
    if _aware(session.summary_recompose_requested_at) != _aware(requested_at):
        return
    mark_failed(session, message)
    await db.commit()


async def announce_summary_changed(db: AsyncSession, session: Session) -> None:
    """The fan-out a GM's hand edit fires, for a summary changed another way."""
    from app.services import post_session_tasks
    from app.services.summary_events import on_session_summary_available

    failed = await off_loop(
        on_session_summary_available,
        str(session.id),
        str(session.campaign_id),
        first_time=False,
    )
    await post_session_tasks.record_fanout(
        db, session.id, first_time=False, failed=failed
    )


async def restore_previous_summary(
    db: AsyncSession,
    session: Session,
    run: SummarisationRun,
    *,
    actor_id: uuid.UUID | None = None,
) -> None:
    """Put *run*'s ``previous_summary`` back on *session*.

    The run is not touched: runs are append-only, and the summary being
    replaced here is the one the regenerate wrote (plus any edits since), which
    the GM can produce again by regenerating from the same corrected events.

    Recorded as a ``put_back`` version (IS-379), naming the version it copied
    when the history has one — the newest with that text from before the run.
    Kept until the old session page goes; the versions list's put-back is its
    replacement.
    """
    restored = await summary_versions.version_restored_by(
        db, session.id, run.previous_summary, before=run.created_at
    )
    session.summary = run.previous_summary
    summary_versions.record(
        db,
        session,
        source=SOURCE_PUT_BACK,
        created_by_id=actor_id,
        restored_from_id=restored.id if restored is not None else None,
    )
    session.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await announce_summary_changed(db, session)
