"""Structured session beats, validated in code before any prose is written.

The session summary was free prose with no timestamps, no citations and no
required evidence — nothing let a reader, or a downstream check, verify a claimed
action against the transcript. That is why a total corruption of the input
(#320) produced output that read fine to a human for months.

This module makes both reported failure modes *checkable* rather than trusted:

* **Chronology** is applied by ``sorted()`` over beat start times, in code. The
  model is never asked to order the session and is never in a position to
  reorder it.
* **Attribution** is verified against the transcript. A beat claims actors and
  cites the lines that support them; a beat whose actor never spoke a cited line
  is flagged rather than believed.

The codebase already proves the pattern works: ``extract_highlights`` validates
every quote by normalised substring match against the transcript and drops what
it cannot find. The summary was the one artifact with no such grounding.

Crucially the validator is **pure code and free**. It behaves identically on a
9B model running on a self-hoster's CPU and on a frontier hosted model — a small
model loses more beats to validation, but it cannot produce a confidently wrong
summary. That property is what makes a local-model tier honest, and it is why
correctness here does not ride on model size.

Beats that fail validation are **flagged, not silently dropped**. Silently
dropping them would trade one invisible failure for another: a real event with a
bad citation would simply vanish from the summary with nothing to show for it.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from app.providers.llm import LLMConfig
from app.services.speaker_service import GM_LABEL, SpeakerIdentity

log = logging.getLogger(__name__)

# The kind for anything that is not part of the story. First, the table running
# the game rather than anything happening in it (#596): a rules call, which check
# to roll, a token dragged on the map, a character-sheet fix, "what do you do?".
# Since #603, also talk that is not about the game at all — another video game,
# dinner, a joke that happens at the table rather than in the fiction — which a
# rule telling the model to leave it out likewise failed to keep out of the
# prose. Every one of those is honestly cited —
# the GM really said it — so the validator passes it, and before this kind existed
# they reached the event log and competed for the summary's thirty slots as if
# they were story ("the group received an explanation regarding what a thresher
# is"). A prompt rule telling the model to *omit* them did not hold on the model
# that produced that sentence, so the model labels them instead, and code decides
# what a label means: never narrated (see ``select_beats_for_compose``), folded in
# the event log. A mislabel therefore costs a folded row, never a lost event.
TABLE_ADMIN = "table_admin"

# Beat kinds the extractor may use. Anything else is normalised to "other"
# rather than rejected — the kind is a presentation hint, with one exception:
# ``TABLE_ADMIN`` keeps a beat out of the prose summary. The extraction prompt's
# shape line and ``EXTRACT_SCHEMA``'s enum are both built from this tuple, so the
# three cannot disagree — and on llama.cpp the enum is enforced, so a kind
# missing from it is a kind the model cannot emit at all.
BEAT_TYPES = (
    "combat",
    "decision",
    "reveal",
    "travel",
    "social",
    "other",
    # Last on purpose. The prompt's one-of list is built from this tuple, and
    # local models lean towards the first option in a list like that; leading
    # with the kind that keeps a beat out of the summary would push real events
    # into it and make the label measure worse than it is.
    TABLE_ADMIN,
)

# Every kind that is part of the story — all of them but ``TABLE_ADMIN``. What a
# GM may relabel a table note *to* (#607); the session page offers the same set.
STORY_KINDS = tuple(kind for kind in BEAT_TYPES if kind != TABLE_ADMIN)

# Group 1 captures the whole bracket content, which is either a plain
# ``HH:MM:SS`` stamp or an ``HH:MM:SS-HH:MM:SS`` overlap range (#345) — the
# audio_service form written for a line that overlapped a line from a
# different track. ``parse_timestamp`` finds the leading (start) time in
# either case, so every caller of LINE_RE keys off the start automatically.
LINE_RE = re.compile(r"^\[(\d{2}:\d{2}:\d{2}(?:-\d{2}:\d{2}:\d{2})?)\]\s(.+?):\s(.*)$")
_STAMP_RE = re.compile(r"(\d{2}):(\d{2}):(\d{2})")


def parse_timestamp(value) -> int | None:
    """Return *value* as whole seconds, or None if it is not a timestamp.

    Tolerant of the bracketed form the transcript uses, since a model asked for
    ``01:12:41`` will sometimes return ``[01:12:41]``.
    """
    if not isinstance(value, str):
        return None
    match = _STAMP_RE.search(value)
    if not match:
        return None
    h, m, s = (int(part) for part in match.groups())
    return h * 3600 + m * 60 + s


def format_timestamp(seconds: int) -> str:
    h, rem = divmod(max(0, int(seconds)), 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


@dataclass(frozen=True)
class TranscriptLine:
    seconds: int
    speaker: str
    text: str
    end: int | None = None
    """The end second of a line written as a ``[start-end]`` range (#345), else
    None. A range is a claim that the speaker was talking for all of it, which is
    what lets a citation inside it resolve to this line (#1189)."""

    @property
    def last_second(self) -> int:
        return self.end if self.end is not None else self.seconds


def transcript_lines(transcript: str) -> list[TranscriptLine]:
    """Every parseable transcript line, in the order it was written.

    Order is the thing the index below throws away, and one check needs it: what
    was said *just before* a line is not recoverable from a mapping keyed by
    timestamp when several speakers share a second (see
    :func:`answer_shaped_beats`). Both callers parse the transcript the same way
    so that a line one of them can resolve is a line the other can too.
    """
    lines: list[TranscriptLine] = []
    for raw in transcript.splitlines():
        match = LINE_RE.match(raw.strip())
        if not match:
            continue
        seconds = parse_timestamp(match.group(1))
        if seconds is None:
            continue
        _, _, tail = match.group(1).partition("-")
        end = parse_timestamp(tail) if tail else None
        lines.append(
            TranscriptLine(
                seconds=seconds,
                speaker=match.group(2).strip(),
                text=match.group(3).strip(),
                # Only a range that goes forwards spans anything.
                end=end if end is not None and end > seconds else None,
            )
        )
    return lines


def build_transcript_index(transcript: str) -> dict[int, list[TranscriptLine]]:
    """Index transcript lines by their timestamp in seconds.

    A list per timestamp, because the rendered format truncates to whole seconds
    and several speakers can legitimately land on the same one. A line rendered
    as an overlap range (#345) is indexed by its *start* second only — the same
    key an old-form, single-stamp transcript would use — so evidence citing
    either form resolves the same way.
    """
    index: dict[int, list[TranscriptLine]] = {}
    for line in transcript_lines(transcript):
        index.setdefault(line.seconds, []).append(line)
    return index


def lines_spanning(stamp: int, ranged: list[TranscriptLine]) -> list[TranscriptLine]:
    """The range lines (#345) that were being spoken at *stamp* but did not start
    there: ``start < stamp <= end`` (#1189).

    *ranged* is the transcript's range lines sorted by start. A session has one
    or two thousand
    lines and a few hundred citations, so a scan cut off at the first line
    starting at or after *stamp* is plenty; a per-second index would cost memory
    in proportion to how long the ranges are, which a malformed transcript does
    not bound.
    """
    found: list[TranscriptLine] = []
    for line in ranged:
        if line.seconds >= stamp:
            break
        if line.end is not None and stamp <= line.end:
            found.append(line)
    return found


@dataclass(frozen=True)
class Beat:
    """One event the extractor claims happened, with the lines that support it."""

    t_start: int
    t_end: int
    actors: tuple[str, ...]
    kind: str
    summary: str
    evidence: tuple[int, ...]
    narrated: bool = False
    """True when the action was described by the GM rather than performed on-mic."""

    emphasised: bool = False
    """A GM marked this event as one the summary must include (#607).

    Only ever true of a beat read back from a GM-corrected run
    (``session_beat_service.as_validation``); the extractor never sets it. It
    puts the beat on top of the compose cap in :func:`select_beats_for_compose`,
    marks it in :func:`render_beats_for_compose`, and makes it required in
    :func:`unrepresented_beats`.
    """

    @property
    def range_label(self) -> str:
        return f"{format_timestamp(self.t_start)}-{format_timestamp(self.t_end)}"


@dataclass(frozen=True)
class BeatValidation:
    beat: Beat
    problems: tuple[str, ...] = field(default_factory=tuple)
    """Reasons this beat cannot be trusted. Non-empty means it does not reach
    compose."""

    repairs: tuple[str, ...] = field(default_factory=tuple)
    """Corrections applied so that it *can* be trusted — deliberately separate
    from ``problems`` and deliberately not affecting ``ok``.

    A beat the validator could fix from verified data is not a beat that failed.
    Rejecting it would lose a real event over a field the model got wrong and
    the transcript can correct, which is the trade this milestone exists to
    refuse. But a silent fix is how a repair becomes indistinguishable from a
    correct answer, so every one is named here and shown to the GM (#333).
    """

    @property
    def ok(self) -> bool:
        return not self.problems


def _coerce_beat(raw: dict, transcript_seconds: int) -> tuple[Beat | None, tuple]:
    """Turn one raw extractor object into a Beat and the repairs it needed.

    Returns ``(beat, repairs)``. ``repairs`` describes every value this function
    had to change to make the object usable, in the validator's own vocabulary,
    so :func:`validate_beats` can record them as problems.

    Repairing silently was the bug (#333). A beat whose range this function
    rewrote is *evidence the model is confused about time*, and time ordering is
    the one guarantee this pipeline makes in code — but the repair happened here
    and the beat then presented to the validator as if the model had produced it
    correctly. Worse, the clamp below made the validator's own
    "starts after the session ends" check unreachable: it compared against the
    value this function had already clamped to that same bound.

    Repair rather than reject, still. A beat with a mangled range may be a real
    event, and dropping it trades a visible wrong timestamp for an invisible
    missing one — the trade #333 exists to refuse.
    """
    if not isinstance(raw, dict):
        return None, ()

    summary = str(raw.get("summary") or "").strip()
    if not summary:
        return None, ()

    t_start = parse_timestamp(raw.get("t_start"))
    t_end = parse_timestamp(raw.get("t_end"))
    if t_start is None:
        return None, ()

    repairs: list[str] = []
    if t_end is None:
        # Simply absent. Not a defect — the model was not asked for a duration
        # it could not see — so collapse to a point and say nothing.
        t_end = t_start
    elif t_end < t_start:
        repairs.append("ends before it starts")
        t_end = t_start

    if transcript_seconds and t_start > transcript_seconds:
        # The check that used to live in validate_beats, moved to where the
        # value is actually known to be wrong. There it ran *after* this clamp
        # and could never fire.
        repairs.append("starts after the session ends")

    raw_actors = raw.get("actors")
    if isinstance(raw_actors, str):
        raw_actors = [raw_actors]
    actors = tuple(str(a).strip() for a in (raw_actors or []) if str(a or "").strip())

    raw_evidence = raw.get("evidence")
    if isinstance(raw_evidence, str):
        raw_evidence = [raw_evidence]
    evidence = tuple(
        stamp
        for stamp in (parse_timestamp(e) for e in (raw_evidence or []))
        if stamp is not None
    )

    # "table-admin" and "table admin" are what a model writes when no grammar
    # holds it to the enum (#332); read them as the kind they obviously are
    # rather than letting a spelling put table admin back into the story.
    kind = (
        str(raw.get("type") or "other")
        .strip()
        .lower()
        .replace("-", "_")
        .replace(" ", "_")
    )
    if kind not in BEAT_TYPES:
        kind = "other"

    return (
        Beat(
            t_start=min(t_start, transcript_seconds) if transcript_seconds else t_start,
            t_end=min(t_end, transcript_seconds) if transcript_seconds else t_end,
            actors=actors,
            kind=kind,
            summary=summary,
            evidence=evidence,
            narrated=bool(raw.get("narrated")),
        ),
        tuple(repairs),
    )


# On since #1189; off, an actor must have spoken a cited line, as since #332.
#
# Asked for how an action turned out, the model folds the GM's set-up and
# outcome into the player's beat and cites those two GM lines rather than the
# player's own line between them: "Astrid split the ooze" citing the GM's
# 00:01:05 (the ooze rises) and 00:01:58 (it collapses), while Astrid's swing at
# 00:01:22 goes uncited. The actor is right and the exchange is right; only the
# citation missed her line, and the beat was rejected for it.
#
# On, such an actor is credited from their own line inside the cited exchange,
# and the beat is made to cite it. All four conditions, or the beat is rejected
# exactly as before:
#
# 1. the beat cites at least two distinct lines, every one of them real, so the
#    exchange has two ends and both are in the transcript;
# 2. those ends are at most CITED_SPAN_MAX_SECONDS apart;
# 3. the actor (by label, or a character they play) spoke a line between them;
# 4. *nobody else* spoke between them: every line in the span is the GM's or one
#    of this beat's own actors'.
#
# Condition 4 is the one that keeps misattribution shut. Without it, a player
# who merely reacted inside the exchange could be credited with it, and that is
# precisely the bystander of the `misattributed_actor` fixture (Fenwick's "Nice
# work!") and of test_an_actor_who_never_spoke_a_cited_line_is_flagged (Bryn's
# aside between Kira's two lines). With it, the only people a span can credit
# are people the beat already names, alone in the exchange with the GM.
#
# Deliberately *not* a window around the citations: the line just after a cited
# GM outcome is where a bystander's reaction sits (Fenwick, 00:02:05, straight
# after the ooze collapses at 00:01:58), so "the line before or after" would
# credit exactly the wrong person. A beat citing one line has no span and is
# never rescued.
CREDIT_ACTOR_INSIDE_CITED_SPAN = True
CITED_SPAN_MAX_SECONDS = 120


def _credit_from_cited_span(
    actor: str,
    beat: Beat,
    lines: list[TranscriptLine],
    index: dict[int, list[TranscriptLine]],
    gm_labels: set[str],
    alias_to_labels: dict[str, set[str]],
) -> tuple[int, ...]:
    """The stamps of *actor*'s own lines inside the beat's cited span, or ().

    () means the actor cannot be credited this way: see
    ``CREDIT_ACTOR_INSIDE_CITED_SPAN`` for the four conditions. Pure lookup; the
    caller decides what to do with the stamps.
    """
    stamps = sorted(set(beat.evidence))
    if len(stamps) < 2 or any(stamp not in index for stamp in stamps):
        return ()
    low, high = stamps[0], stamps[-1]
    if high - low > CITED_SPAN_MAX_SECONDS:
        return ()

    def labels_for(name: str) -> set[str]:
        return {name} | alias_to_labels.get(name.casefold(), set())

    actor_labels = labels_for(actor)
    beat_labels: set[str] = set()
    for name in beat.actors:
        beat_labels |= labels_for(name)

    inside = [line for line in lines if low <= line.seconds <= high]
    if any(
        line.speaker not in gm_labels and line.speaker not in beat_labels
        for line in inside
    ):
        return ()
    return tuple(
        sorted({line.seconds for line in inside if line.speaker in actor_labels})
    )


# The GM's neighbouring line (#1189); off while 0. An event crediting the GM that
# cites only another speaker's line is accepted when the GM's own line sits at
# most this many seconds before or after the cited lines and nobody else spoke in
# between. The shapes it is for: the GM names the Plyope Circus at 00:47:58 and
# the model cites the player's reply at 00:47:59; the GM describes a fortress
# four seconds after the player line the model cited. GM only, never a player: a
# player credited from a neighbouring line would be credited with the GM's
# narration. Measured on Session 14 (#1189): three GM events recovered, none
# wrongly.
GM_NEIGHBOUR_SECONDS = 5


def validate_beats(
    raw_beats: list,
    transcript: str,
    identities: list[SpeakerIdentity],
) -> list[BeatValidation]:
    """Validate extracted beats against the transcript, ordered by time.

    Checks, in the order they matter:

    1. **Evidence exists.** Every cited timestamp must correspond to a real
       transcript line. A beat citing a line that was never spoken is the
       signature of an invented event. A stamp inside a ``[start-end]`` range
       line names that line (#1189): the speaker was talking at that moment.
    2. **The actor is grounded.** Every named actor must be the resolved speaker
       of at least one cited line — or, for an action the GM described rather
       than a player performing it on-mic, the beat is treated as narrated and
       the actor must appear *in the text* of a cited GM line.
    3. **The range is sane**, lies inside the session, and is consistent with
       the evidence. That last clause is the one that matters most and was the
       one missing: chronology is ``sorted()`` on ``t_start``, so a beat whose
       range points somewhere its citations do not sorts into the wrong place
       while passing every other check.

    Checks 1 and 2 produce ``problems`` — reasons a beat cannot be trusted.
    Check 3 produces ``repairs``: the range is corrected from the already-verified
    evidence rather than the beat being rejected, because a mis-stamped real
    event is fixable and a discarded one is not. Both are recorded; only
    ``problems`` stops a beat reaching compose.

    Ordering is applied here by ``sorted()``. That is the whole chronology
    guarantee: it does not depend on the model getting anything right.
    """
    lines = transcript_lines(transcript)
    index: dict[int, list[TranscriptLine]] = {}
    for line in lines:
        index.setdefault(line.seconds, []).append(line)
    # The range lines, by start, for a citation that lands inside one (#1189).
    ranged = sorted(
        (line for line in lines if line.end is not None), key=lambda x: x.seconds
    )
    # Transcript order, for the GM look-back's "nobody spoke in between".
    order = {id(line): position for position, line in enumerate(lines)}
    # The session runs to the end of its last range, not to its last start.
    transcript_seconds = max((line.last_second for line in lines), default=0)
    known_labels = {ident.label for ident in identities}
    gm_labels = {ident.label for ident in identities if ident.is_gm} or {GM_LABEL}

    # A player running several characters speaks all of them under one label
    # (#330), so an actor naming any of their characters is grounded by any line
    # they spoke. Without this, a beat correctly attributed to the familiar
    # would be rejected as "did not speak any cited line" purely because the
    # transcript label names the player.
    alias_to_labels: dict[str, set[str]] = {}
    for ident in identities:
        for character in ident.characters:
            alias_to_labels.setdefault(character.casefold(), set()).add(ident.label)

    def speaks_for(actor: str, line: TranscriptLine) -> bool:
        return line.speaker == actor or line.speaker in alias_to_labels.get(
            actor.casefold(), set()
        )

    results: list[BeatValidation] = []
    discarded = 0
    for raw in raw_beats or []:
        beat, repairs = _coerce_beat(raw, transcript_seconds)
        if beat is None:
            # Not a beat that failed checking — an object with no summary, no
            # parseable start, or no dict at all. There is nothing to flag and
            # surface, so it is counted rather than described. The count is what
            # distinguishes "the model found three events" from "the model
            # emitted twelve objects and nine were unusable" (#333).
            discarded += 1
            continue

        problems: list[str] = []
        # Everything _coerce_beat had to rewrite to make the object usable.
        # Recorded, not fatal — see BeatValidation.repairs.
        applied: list[str] = list(repairs)

        # Resolve each cited stamp to the lines it names (#1189). A line is
        # keyed by its start, but a range line ``[start-end]`` was being spoken
        # for the whole range, and the model often cites a moment inside a long
        # GM narration, or its end, rather than its start. So:
        #
        # * ``cited`` — what each stamp names: the lines that start there, or,
        #   when none does, the range lines it falls inside. A stamp that only
        #   lands inside a range is re-anchored to that line's start and the
        #   repair recorded; it is no longer "not in the transcript".
        # * ``overlapping`` — range lines a stamp falls inside when another line
        #   *does* start there (a GM line [00:16:41-00:17:03] and a player's
        #   "Ok." at 00:17:03). Overlap is what a range means (#345), so these
        #   are common and are not cited by default: one counts only when it
        #   grounds an actor the cited lines do not, and is then added to the
        #   evidence with a repair. Kept apart so that whether a beat is
        #   narrated is still decided by the lines its stamps name.
        #
        # Neither loosens attribution: a range line belongs to one speaker and
        # proves only that they were speaking at the cited moment, which is
        # exactly what citing that moment claims.
        cited: list[TranscriptLine] = []
        overlapping: list[TranscriptLine] = []
        evidence: list[int] = []
        anchors: set[int] = set()
        missing: list[int] = []
        for stamp in beat.evidence:
            starting = index.get(stamp, [])
            spanning = lines_spanning(stamp, ranged)
            if starting:
                cited.extend(starting)
                overlapping.extend(spanning)
                evidence.append(stamp)
            elif spanning:
                cited.extend(spanning)
                for line in spanning:
                    evidence.append(line.seconds)
                    applied.append(
                        f"cited {format_timestamp(stamp)} inside the {line.speaker} "
                        f"line {format_timestamp(line.seconds)}-"
                        f"{format_timestamp(line.last_second)}; cited its start"
                    )
                # The moment cited is a moment the evidence covers, so a beat
                # range that holds it is consistent (see the re-anchor below).
                anchors.add(stamp)
            else:
                missing.append(stamp)
                evidence.append(stamp)

        if not beat.evidence:
            problems.append("cites no transcript line")
        elif missing:
            problems.append(
                "cites "
                + ", ".join(format_timestamp(s) for s in missing)
                + ", which is not in the transcript"
            )

        cited_speakers = {line.speaker for line in cited}

        narrated = beat.narrated or (
            bool(cited_speakers) and cited_speakers <= gm_labels
        )

        # Stamps credited from inside the cited span (CREDIT_ACTOR_INSIDE_CITED_
        # SPAN). Always empty when the switch is off.
        added_evidence: list[int] = []

        def names(actor: str, line: TranscriptLine) -> bool:
            # A GM line naming the actor, for an action the GM described.
            return (
                narrated
                and line.speaker in gm_labels
                and actor.lower() in line.text.lower()
            )

        for actor in beat.actors:
            # The actor spoke a cited line, or is one of the characters played
            # by someone who did (#330), or — for an action the GM described —
            # is named in a cited GM line.
            if any(speaks_for(actor, line) or names(actor, line) for line in cited):
                continue
            helper = next(
                (
                    line
                    for line in overlapping
                    if line not in cited
                    and (speaks_for(actor, line) or names(actor, line))
                ),
                None,
            )
            if helper is not None:
                inside = next(
                    stamp
                    for stamp in beat.evidence
                    if helper.seconds < stamp <= helper.last_second
                )
                cited.append(helper)
                evidence.append(helper.seconds)
                applied.append(
                    f"cited {format_timestamp(inside)} inside the {helper.speaker} "
                    f"line {format_timestamp(helper.seconds)}-"
                    f"{format_timestamp(helper.last_second)}; cited its start as well"
                )
                continue
            if actor in gm_labels and GM_NEIGHBOUR_SECONDS > 0:
                beside = _gm_line_beside(cited, lines, order, gm_labels)
                if beside is not None:
                    neighbour, where, other = beside
                    cited.append(neighbour)
                    evidence.append(neighbour.seconds)
                    applied.append(
                        f"credited {actor} from their line at "
                        f"{format_timestamp(neighbour.seconds)}, just {where} the "
                        f"cited {other.speaker} line at "
                        f"{format_timestamp(other.seconds)}"
                    )
                    continue
            if (
                actor in known_labels
                or actor in gm_labels
                or actor.casefold() in alias_to_labels
            ):
                credited = (
                    _credit_from_cited_span(
                        actor,
                        # The stamps as resolved above, so a span whose end was
                        # cited inside a range line still has two real ends.
                        Beat(**{**beat.__dict__, "evidence": tuple(evidence)}),
                        lines,
                        index,
                        gm_labels,
                        alias_to_labels,
                    )
                    if CREDIT_ACTOR_INSIDE_CITED_SPAN
                    else ()
                )
                if credited:
                    # A repair, not a pass in silence (#333): the GM sees which
                    # line the credit rests on, and the beat now cites it.
                    added_evidence.extend(credited)
                    applied.append(
                        f"credited {actor!r} from "
                        + ", ".join(format_timestamp(s) for s in credited)
                        + " inside the cited exchange, and cited it"
                    )
                    continue
                problems.append(f"{actor!r} did not speak any cited line")
            else:
                # An actor who is not a recorded speaker at all — an NPC, or a
                # name the model invented. Only acceptable if the GM named them.
                problems.append(f"{actor!r} is not named in any cited line")

        # Every line the checks above relied on is in the evidence, by its
        # start, so whatever reads the beat later — the event log's first cited
        # line, the run detail a GM opens, dedupe's shared-citation test, the
        # answer-shaped check — resolves the same lines through the start-keyed
        # index. Untouched when nothing resolved differently.
        if evidence != list(beat.evidence):
            beat = Beat(**{**beat.__dict__, "evidence": tuple(dict.fromkeys(evidence))})
        anchors.update(line.seconds for line in cited)

        if added_evidence:
            beat = Beat(
                **{
                    **beat.__dict__,
                    "evidence": beat.evidence
                    + tuple(
                        stamp
                        for stamp in dict.fromkeys(added_evidence)
                        if stamp not in beat.evidence
                    ),
                }
            )
            # A player's own line is now cited, so the beat is no longer one the
            # GM only described — unless the model said it was. Every credited
            # line lies inside the span, so the range check below is unaffected.
            cited_speakers = {
                line.speaker for stamp in beat.evidence for line in index.get(stamp, [])
            }
            narrated = beat.narrated or cited_speakers <= gm_labels

        # Check 3's third clause, which was never implemented: the range has to
        # be *consistent with the evidence* (#333).
        #
        # A beat claiming 00:05:00-00:06:00 while citing only 01:40:00 passed
        # every other check — its citation is real, its actor spoke it, its
        # range is sane — and then sorted into the wrong place, because
        # chronology is `sorted()` on `t_start`. That is the one guarantee this
        # module makes, and nothing was checking the field it sorts on. The
        # `scrambled_chronology` eval fixture exists precisely to demonstrate
        # that gap.
        #
        # Re-anchored rather than rejected, and that choice is the whole point.
        # The evidence has *already been checked against the transcript* three
        # lines up; the declared range has not been checked by anything. When
        # they disagree, the verified value is the one to keep. Flagging instead
        # would throw away a real, correctly-attributed event because the model
        # mis-stamped it — turning a fixable ordering error into a missing event,
        # which is strictly the worse failure and the one #333 was written to
        # stop.
        #
        # This also makes the chronology guarantee stronger than it was: the
        # sort key is now derived from transcript-verified timestamps rather
        # than from a field the model was trusted to fill in.
        #
        # Only resolvable stamps count. A citation that is not in the transcript
        # is reported above and must not also become an anchor — re-anchoring
        # onto a hallucinated timestamp would move the beat somewhere nothing
        # supports.
        # Only resolvable stamps count: the start of every line relied on, and
        # a cited moment inside a range line (#1189), which the range covers.
        resolvable = sorted(anchors)
        if resolvable and not any(
            beat.t_start <= stamp <= beat.t_end for stamp in resolvable
        ):
            applied.append(f"re-anchored from {beat.range_label} to its cited evidence")
            beat = Beat(
                **{
                    **beat.__dict__,
                    "t_start": resolvable[0],
                    "t_end": max(resolvable[-1], resolvable[0]),
                }
            )

        results.append(
            BeatValidation(
                beat=(
                    beat
                    if beat.narrated == narrated
                    else Beat(**{**beat.__dict__, "narrated": narrated})
                ),
                problems=tuple(problems),
                repairs=tuple(applied),
            )
        )

    if discarded:
        log.warning(
            "Discarded %d extracted object(s) that could not be read as a beat "
            "(no summary, no parseable start, or not an object) out of %d",
            discarded,
            len(raw_beats or []),
        )

    # Chronology, applied in code. This is the guarantee.
    results.sort(key=lambda r: (r.beat.t_start, r.beat.t_end))
    return results


def _gm_line_beside(
    cited: list[TranscriptLine],
    lines: list[TranscriptLine],
    order: dict[int, int],
    gm_labels: set[str],
) -> tuple[TranscriptLine, str, TranscriptLine] | None:
    """A GM line just before or just after a beat's cited lines, if it may stand
    in for them (#1189, behind ``GM_NEIGHBOUR_SECONDS``).

    Returns ``(gm_line, "before" | "after", cited_line_it_neighbours)`` or None.
    Before is tried first. In each direction the first line that is not itself
    cited decides: a GM line within ``GM_NEIGHBOUR_SECONDS`` of the cited line
    (measured between the nearer ends of the two, so a range counts to its end)
    is returned; a GM line further away, or a line by anyone else, means None for
    that direction. Anyone else speaking in between is the whole reason to
    refuse: the beat may be about what they said.
    """
    if not cited or GM_NEIGHBOUR_SECONDS <= 0:
        return None
    cited_ids = {id(line) for line in cited}
    first = min(cited, key=lambda line: order[id(line)])
    last = max(cited, key=lambda line: order[id(line)])

    def first_uncited(positions):
        for position in positions:
            if id(lines[position]) not in cited_ids:
                return lines[position]
        return None

    before = first_uncited(range(order[id(first)] - 1, -1, -1))
    if (
        before is not None
        and before.speaker in gm_labels
        and before.seconds <= first.seconds
        and first.seconds - before.last_second <= GM_NEIGHBOUR_SECONDS
    ):
        return before, "before", first
    after = first_uncited(range(order[id(last)] + 1, len(lines)))
    if (
        after is not None
        and after.speaker in gm_labels
        and after.seconds >= last.seconds
        and after.seconds - last.last_second <= GM_NEIGHBOUR_SECONDS
    ):
        return after, "after", last
    return None


def in_time_order(validations: list[BeatValidation]) -> list[BeatValidation]:
    """*validations* sorted by the time the events happened.

    One key, in one place, because chronology is the guarantee this module
    makes and it was being made in three (#566). ``validate_beats`` sorts what
    one extraction pass returned; ``gather_validated_beats`` then merges
    several passes with ``dedupe_beats``, which preserves *list* order — so a
    two-pass run (every run: ``MIN_BEAT_EXTRACTION_PASSES`` is 2) handed
    compose the first pass's beats followed by the second's, interleaved in
    neither. The compose prompt meanwhile tells the model the events are
    "already in chronological order", so the one instruction that cannot be
    checked afterwards was the one being broken.
    """
    return sorted(validations, key=lambda r: (r.beat.t_start, r.beat.t_end))


# The most verified events one *summary* is written from (#568).
#
# Two instructions in COMPOSE_SYSTEM_PROMPT only agree while a session yields a
# few dozen events: "3-6 paragraphs", and #423's "EVERY event in the list must be
# represented". Measured on a real session, the local model verified 59 events and
# compose left out 12; hosted models verified 84 to 93 and wrote 10,000-character
# "summaries" nobody would skim. Both outcomes are the same conflict resolved by
# the model, silently, in whichever direction it felt like.
#
# So the conflict is resolved here instead, in code, and the thing the prompt
# cannot do — carry a hundred events without becoming a transcript — is not asked
# of it. Nothing is lost by capping: every verified event is rendered in full by
# :func:`render_event_log`, which is what the session page shows under the
# summary. This constant governs what gets *narrated*, not what gets kept.
#
# 36 (#600), raised from 30. The prompt allows related events to share a sentence
# and a minor one to be a clause, so "3-7 paragraphs" of ordinary length — call it
# 30 to 36 sentences — represents 36 events without either dropping any or turning
# into a list. Beyond that the model has to choose, and a model choosing is exactly
# what #423 removed.
#
# 30 was sized when three passes over a real session returned 26, 26 and 25 beats,
# so the typical session sat under the cap. That stopped being true: Gemma 4 26B
# verifies 85 to 95 events on the replay session and, even after #596 folds the
# table admin out, leaves 43 to 60 story events, so the cap always binds. The
# time-stratified pick (#589) then gives a dense stretch — six reveals in three
# minutes — about two slots, and details there came and went between runs (the
# Thieves' Cant). 36 widens that by a fifth and keeps the summary short, which is
# still the owner's call from #568: a short summary, and the full event log.
_COMPOSE_MAX_BEATS = 36

# Kinds that carry a session, ahead of the kinds that fill it in. Two tiers, not
# six: an ordering *within* the first tier would prefer every reveal to every
# combat, which would misrepresent a session that was mostly a fight. Inside a
# tier the tiebreak is time, so a slice of the session still yields the beat that
# carried it rather than the loudest kind in it.
#
# Used only to choose the one beat of a single-slot slice in the middle of the
# session (#589, #603) — never to decide which part of the session survives, and
# not in a slice with several slots, which are spread across it in time. See
# :func:`select_beats_for_compose`.
_COMPOSE_KIND_TIERS = {"reveal": 0, "decision": 0, "combat": 0, "travel": 0}


def select_beats_for_compose(
    validations: list[BeatValidation],
    *,
    limit: int = _COMPOSE_MAX_BEATS,
) -> list[BeatValidation]:
    """The subset of *validations* the summary should be written from (#568).

    ``table_admin`` beats are removed first, always, whatever the session's
    size (#596). They are not part of the story — the table running the game (a
    rules call, a token moved on the map) or, since #603, talk that is not about
    the game at all — and the summary is the story. Removed *before* the
    stratification below rather than after it, because a beat that is going to
    be discarded must not stretch the session's span or claim a slice of its
    clock: an hour of the GM fixing token positions at the end of a session
    would otherwise widen every slice and crowd the real events into fewer of
    them. They are still verified events, and ``render_event_log`` still lists
    them; the session page folds them.

    Below *limit* verified beats this is otherwise the identity function — it
    returns the list it was given, unreordered, less any ``table_admin`` beats —
    so a typical session's summary is byte-for-byte the one it is today. That is
    asserted in a test, because "the fix for long sessions quietly changed every
    short one" is the regression this shape exists to make impossible.

    Above the cap the selection is **stratified by time, not ranked by kind**
    (#589). The session's span is divided into *limit* equal buckets and every
    non-empty bucket gets one slot. The slots left over by empty buckets are
    then **shared out across the clock** (#603): each bucket gets a share in
    proportion to how many unpicked beats it still holds, by the largest-remainder
    method (see :func:`_share_leftover_slots` for the arithmetic and the tie
    rule). Kind never decides which bucket gets a slot.

    Which beats come out of a bucket (#603):

    * **Several slots:** spread across the bucket's beats in time order, both
      ends included (:func:`_spread`), so two slots among three beats take the
      first and the third. Kind does not enter. A bucket with several slots is
      a busy stretch, and covering it end to end says more about what happened
      in it than its opening seconds do.
    * **One slot, first bucket:** its earliest beat, so the summary opens where
      the session opened (#589).
    * **One slot, last bucket:** its latest beat, so the summary ends where the
      session ended, which is what its closing hook is written from.
    * **One slot, any other bucket:** ``_COMPOSE_KIND_TIERS``, then time.
    * A session whose beats all fall in one bucket with one slot, which only
      ``limit=1`` can produce, keeps the earliest.

    So above the cap, with a *limit* of two or more, **the session's first and
    last verified story beats are always picked** — a property the tests pin.

    The fill used to be one queue: every unpicked beat, story kinds first, then
    earliest first. That put kind back in charge of the session-wide choice #589
    had just taken it away from, and added an early bias on top. On a real run
    with 54 verified story events, the busy stretch at the end — six reveals in
    about three minutes, as another run labelled it — got nothing beyond one
    beat per bucket, and the two ``other`` events in it that set up the ending,
    the Thieves' Cant at 01:08:55 and the mid-sized city at 01:11:26, were cut at
    a cap of 30 *and* of 36 (#603). Raising the cap only lengthened the same
    earliest-first queue, and the slots it bought went to chatter.

    Sharing by density alone did not bring them back. At 36 slots over seventy
    minutes a bucket is two minutes wide; the late buckets held two and three
    beats, and inside each the earliest beat of the same kind won — the Cant was
    third of three in a bucket with two slots, the city second of two in the
    last bucket, with one. The spread and the ending anchor recover both on
    that run. It is still a sample, not a promise about any one event: another
    run labelled the same stretch as five reveals in one bucket with two slots,
    the Cant fourth, and the spread takes the first and the fifth. The event
    log lists every event either way.

    Coverage beats significance because ranking by kind first cut the beginning
    off the very first real session it ran on. The extractor's type vocabulary
    does not fit an exploration session: of 81 verified beats, 35 came back
    ``other`` and 15 ``social``, so 62% of the session sat in the demoted tier —
    including everything that established it (a long rest, waking up somewhere
    else, realising the caverns had shifted). All of it was demoted and cut, and
    the summary opened at 02:38 on one character walking down a ramp. A
    kind-ranked cut is only ever as good as the model's kind labels; a
    time-stratified one does not depend on them. Sampling the whole session can
    be wrong about proportion; ranking by kind was wrong about what the session
    *was*.

    The result is **re-sorted chronologically**. Not cosmetic:
    ``COMPOSE_SYSTEM_PROMPT`` tells the model the events are already in
    chronological order, and #566 is the record of what happens when a list
    reaches compose claiming an order it does not have.

    Pure and deterministic — same input, same output, no clock and no randomness
    — because this runs twice on every session, once for compose and once for the
    dropped-event check that follows it, and the two must agree.

    Unverified beats ride along unchanged under the cap and are simply absent
    above it. ``render_beats_for_compose`` skips them either way, so this
    changes nothing about what the model reads; it keeps the under-cap return
    value identical to the input, which is the property the identity test pins.

    Not a general "pick the interesting beats" helper. The result is what compose
    *and the dropped-event check that follows it* must both use — asking again
    for an event deliberately left out of the prose would undo the cap on the
    retry (see ``audio_service.recover_dropped_events``). That is also what keeps
    ``table_admin`` beats out of the "every event must be represented" check:
    they are never in this list, so they can never be reported as omitted.

    **A GM's emphasis goes on top of the cap** (#607, owner's call). Emphasised,
    verified story beats are taken out before anything else is counted, the
    selection above runs over the rest with the same *limit*, and the two are
    joined and re-sorted. So an emphasised beat never takes a slot from the
    time-stratified pick — with *k* of them on a session over the cap the result
    is ``limit + k`` beats — and it never moves the span, the buckets or the
    anchors the rest are picked by. The GM asked for one more event, not for a
    different sample of the others. Everything else above holds as written: at
    or under the cap (counted without the emphasised beats) the input comes back
    unchanged, ``table_admin`` is excluded even if emphasised, and the result is
    deterministic and chronological.
    """
    narratable = [result for result in validations if result.beat.kind != TABLE_ADMIN]
    essential = [
        result for result in narratable if result.ok and result.beat.emphasised
    ]
    verified = [
        result for result in narratable if result.ok and not result.beat.emphasised
    ]
    if len(verified) <= limit:
        return narratable

    ordered = in_time_order(verified)
    first = ordered[0].beat.t_start
    span = max(result.beat.t_end for result in ordered) - first

    def rank(position: int) -> tuple:
        beat = ordered[position].beat
        return (
            _COMPOSE_KIND_TIERS.get(beat.kind, 1),
            beat.t_start,
            beat.t_end,
            position,
        )

    # A whole session's beats can share one timestamp — a mangled recording, or
    # one dense minute — so a zero-length span is a shape to handle, not an input
    # to reject. Everything lands in the first bucket and the fill below gives it
    # every leftover slot, since it is the only bucket with beats to spare.
    buckets: dict[int, list[int]] = {}
    for position, result in enumerate(ordered):
        index = 0
        if span > 0:
            index = min(limit - 1, ((result.beat.t_start - first) * limit) // span)
        buckets.setdefault(int(index), []).append(position)

    # Each non-empty bucket's positions, in time order because ``ordered`` is.
    groups = [positions for _, positions in sorted(buckets.items())]

    # Empty buckets are the normal case rather than the exception: a session has
    # quiet stretches, and beats cluster where the table was doing something. The
    # slots they leave go to the buckets with beats to spare, in proportion, so
    # the cap is always spent in full and the spending follows the session.
    extra = _share_leftover_slots(
        [len(positions) - 1 for positions in groups], limit - len(groups)
    )

    last = len(groups) - 1
    chosen: list[int] = []
    for index, (positions, bonus) in enumerate(zip(groups, extra)):
        if bonus:
            chosen.extend(positions[i] for i in _spread(len(positions), 1 + bonus))
        elif index == 0:
            # Checked before ``last``, so a lone bucket keeps its earliest beat.
            chosen.append(positions[0])
        elif index == last:
            chosen.append(positions[-1])
        else:
            chosen.append(min(positions, key=rank))
    # The GM's emphasised beats join the sample here, after it is drawn (#607).
    return in_time_order([ordered[position] for position in chosen] + essential)


def _spread(count: int, picks: int) -> list[int]:
    """*picks* indices into a time-ordered list of *count* beats, evenly spaced
    and including both ends (#603): ``i * (count - 1) / (picks - 1)``, rounded.

    Rounded half up, in integers, not with :func:`round`, which rounds half to
    even and so is not monotonic in the way this needs (1.5 and 2.5 both become
    2). Rounded half up, a step of at least one — which ``picks <= count``
    guarantees — gives strictly increasing indices, so there is nothing to
    deduplicate and exactly *picks* come back. Where a midpoint is exactly
    half-way between two beats it takes the later one, the same lean as the
    tie rule in :func:`_share_leftover_slots`.
    """
    if picks >= count:
        return list(range(count))
    if picks <= 1:
        return [0] if picks == 1 else []
    return [
        (2 * step * (count - 1) + (picks - 1)) // (2 * (picks - 1))
        for step in range(picks)
    ]


def _share_leftover_slots(spare: list[int], slots: int) -> list[int]:
    """Share *slots* between buckets in proportion to *spare* (#603).

    *spare* is how many unpicked beats each non-empty bucket holds, in time
    order; the result is how many more beats each one gives up. The largest-
    remainder (Hamilton) method: bucket *b* is owed ``slots * spare[b] / total``,
    gets the whole part of that, and the slots left once every bucket has its
    whole part go one each to the largest fractional parts.

    No bucket is given more than it holds. The caller only asks when there are
    more verified beats than *limit*, so ``slots < total`` and every quota is
    below its bucket's spare count. Only a quota with a nonzero fraction is ever
    rounded up — the fractions add up to the slots still to hand out and each is
    below one, so there are always more of them than slots — and rounding a
    fractional quota up cannot pass a whole number it is below.

    **Ties** on the fractional part go to the bucket with more to spare first.
    Buckets still tied — commonly many stretches holding one spare beat each —
    share what is left by spacing it evenly across them in time order, centred:
    one slot among three tied stretches goes to the middle one, two among five to
    the second and fourth. Not the earliest: a first-come tie rule would hand
    every contested slot to the start of the session, which is the #603 bias in
    a smaller form. Where even spacing cannot be exact — one slot among an even
    number of stretches — it rounds towards the later of the two middle ones,
    because the ending is what the earliest-first fill used to lose.

    Pure integer arithmetic, so the result is exact and the same everywhere.
    """
    shares = [0] * len(spare)
    total = sum(spare)
    if slots <= 0 or total <= 0:
        return shares

    remainders: dict[tuple[int, int], list[int]] = {}
    for index, count in enumerate(spare):
        whole, fraction = divmod(slots * count, total)
        shares[index] = whole
        if fraction:
            remainders.setdefault((fraction, count), []).append(index)

    left = slots - sum(shares)
    for key in sorted(remainders, reverse=True):
        if left <= 0:
            break
        tied = remainders[key]
        if len(tied) <= left:
            winners = tied
        else:
            winners = [
                tied[((2 * step + 1) * len(tied)) // (2 * left)] for step in range(left)
            ]
        for index in winners:
            shares[index] += 1
        left -= len(winners)
    return shares


# What an emphasised event carries at the end of its line in the compose input
# (#607), and the rule in ``COMPOSE_SYSTEM_PROMPT`` that says what it means. One
# constant for both so the prompt can never describe a marker the list does not
# use. Worded as the fact ("the GM marked") rather than an instruction inside
# the data, so the instruction lives in the system prompt where it belongs.
EMPHASIS_MARKER = "(the GM marked this as essential)"
EMPHASIS_RULE = (
    f"An event ending {EMPHASIS_MARKER} is one the GM has said the summary must "
    "include, so it MUST appear; do not repeat the marking itself. "
)


def render_beats_for_compose(validations: list[BeatValidation]) -> str:
    """Render validated beats as the compose step's input, in time order.

    Sorted here rather than trusted to arrive sorted: this is the one call the
    compose path cannot bypass, so ordering the list at the door means no
    caller — the pipeline, the #349 harness, a future one — can hand the model
    a scrambled session by forgetting to sort first.

    ``table_admin`` beats are skipped here too (#596), for the same reason:
    ``select_beats_for_compose`` already removes them, but this is the door, and
    a caller that forgot to select first must not be able to narrate a rules
    call.

    A GM-emphasised beat (#607) ends with :data:`EMPHASIS_MARKER`, which
    :data:`EMPHASIS_RULE` in the system prompt explains. Nothing else changes, so
    a run with no emphasis renders exactly as before.
    """
    lines: list[str] = []
    for result in in_time_order(validations):
        if not result.ok or result.beat.kind == TABLE_ADMIN:
            continue
        beat = result.beat
        who = ", ".join(beat.actors) if beat.actors else "unclear"
        narrated = " (described by the GM)" if beat.narrated else ""
        essential = f" {EMPHASIS_MARKER}" if beat.emphasised else ""
        lines.append(
            f"[{beat.range_label}] ({beat.kind}) {who}{narrated}: "
            f"{beat.summary}{essential}"
        )
    return "\n".join(lines)


def summarise_validation(validations: list[BeatValidation]) -> str:
    """One-line description of how a validation pass went, for logging."""
    total = len(validations)
    good = sum(1 for r in validations if r.ok)
    return f"{good}/{total} beats validated"


# ── Extraction ────────────────────────────────────────────────────────────────

EXTRACT_SYSTEM_PROMPT = (
    "You extract structured events from a tabletop RPG session transcript. "
    "The transcript is lines in the exact format '[HH:MM:SS] Speaker: text'. "
    "A line showing two timestamps spans that range and overlapped another "
    "speaker — treat the two as simultaneous, not sequential. "
    "Respond with JSON ONLY (no prose, no markdown fences), matching:\n"
    '{"beats": [{"t_start": "HH:MM:SS", "t_end": "HH:MM:SS", '
    '"actors": ["<speaker or character name>"], '
    f'"type": "{"|".join(BEAT_TYPES)}", '
    '"summary": "<one or two sentences, plain past tense: who did what, to whom '
    'or with what, and how it turned out>", '
    '"evidence": ["HH:MM:SS", "HH:MM:SS"], "narrated": false}]}\n'
    "Rules:\n"
    "- 'evidence' MUST list the exact [HH:MM:SS] stamps of transcript lines that "
    "show this event — for a line showing a range, cite only its first (start) "
    "stamp. Copy them from the transcript; never invent one. A beat you cannot "
    "cite will be discarded.\n"
    "- 'actors' are who performed the action. Normally they must be speakers of "
    "the cited lines.\n"
    f"- Lines labelled {GM_LABEL} are narration and NPC dialogue. When the "
    f'{GM_LABEL} describes something a character did, set "narrated": true and '
    "name that character in 'actors' — their name must appear in the cited "
    f"{GM_LABEL} line's text.\n"
    "- Never attribute an action to a player character based on a "
    f"{GM_LABEL} line unless it is narrated as above.\n"
    "- Treat suggestions as NOT performed. Only record what actually happened "
    'in the fiction — or, with type "table_admin", what is not part of the '
    "story, as the next rule says.\n"
    # #596. Labelling, not omission, deliberately: an earlier rule telling the
    # model to *leave out* GM answers did not hold on a 26B model, and a
    # mislabel here costs a folded row in the event log, where an omission
    # would cost an event. The rule avoids the words "question" and "answer" so
    # the #584 rule below stays the only one about answering questions.
    #
    # #603 widened it to chatter. The rule above used to say "leave out chatter
    # that is not about the game at all", and that did not hold either: the
    # same model recorded "off-topic chatter about the game Phasmophobia" as an
    # ``other`` event and a player's pun as ``social``, which the prose then
    # narrated. Labelled, it lands where the rules calls do — never narrated,
    # folded in the event log — and a mislabel still costs only a folded row.
    "- When something is not part of the story — someone running the game "
    "rather than playing it, or talk that is not about the game at all — still "
    'record it, but with type "table_admin" — do not leave it out, and do not '
    "give it a story type. Running the game covers ruling on or explaining a "
    "rule or a term, working out which roll or check applies, moving tokens or "
    "correcting positions on the virtual map, character-sheet bookkeeping, "
    "prompting the players for their next move or their characters' histories, "
    "and arranging when to play. Talk that is not about the game covers other "
    "games, food, real life, and jokes that do not happen in the fiction. For "
    f"example: the {GM_LABEL} telling a player that a leap needs an Acrobatics "
    f"check; the {GM_LABEL} dragging a token back onto the right floor of the "
    "map; a player working out how to add a feat to their sheet; two players "
    "comparing a video game they played last week; someone ordering pizza. "
    "Anything that changes the fiction keeps its usual type.\n"
    f"- A {GM_LABEL} line answering a player's question — about what happened "
    "earlier, the rules, the map, or a name — states context, not something "
    "happening now. Unless the lines around it show the fiction changing, "
    'record it with type "table_admin" rather than as an event.\n'
    # #1189. The shape line used to say only "<one sentence, plain past tense>",
    # and this model honours a length minimally: the event log read as a list
    # of bare verbs, and the summary composed from it thinned with it. Detail is
    # asked for together with where it may come from, because validation checks
    # a beat's citations and actors and not every noun in its sentence. The
    # example is placeholders on purpose, in the shape line's own <...> style:
    # an example with real nouns is an example whose nouns get copied.
    #
    # The example has one actor because the model copies an example's
    # *structure* too. A first draft's example was "<character> asked <NPC>
    # about <place>, and <NPC> warned that ...", and beats came back in exactly
    # that shape: a player's line and an NPC's reply in one beat citing only the
    # player's line, failing validation for an actor the cited line does not
    # name. Coverage and beat validation both fell on the harness.
    #
    # The last sentence is there because "to whom" alone moved the people acted
    # *on* into 'actors' ("Belric casts Cure Wounds on Astrid" with Astrid as an
    # actor), and the validator rightly rejects an actor who never spoke a cited
    # line. A second draft that also split every reply into its own beat made
    # that worse: the GM's line saying how a swing landed became a beat crediting
    # the player, uncited. Measured, not guessed: #1189's comment has the runs.
    "- Make each 'summary' specific enough to stand on its own: who did what, "
    "to whom or with what, and how it turned out. Use the names of characters, "
    "places and items as the cited lines say them, rather than 'someone', 'a "
    "place' or 'an item'. Take every name and detail from the cited lines; if "
    "they do not say a name or an outcome, leave it out rather than guess. For "
    "example, not '<character> found something' but '<character> searched "
    "<place> and found <item>'. Someone the action was done to or for is named "
    "in the summary, not added to 'actors'. When the outcome is in a later line, "
    "cite that line as well as the actor's own line, not instead of it.\n"
    "- Record events in the order they occur. Do not summarise the excerpt as a "
    "whole and do not add an introduction or conclusion.\n"
    "- If the excerpt contains no real events, return an empty list."
)

# The same shape the prompt describes, in the form providers can enforce.
# Constrained rather than merely requested: on llama.cpp and Ollama this becomes
# a decoding grammar, so the beats path stops being something only a large model
# can hold — which is the whole premise of extracting beats instead of trusting
# a model to keep a session in order.
#
# Every property is listed in `required` and every object sets
# `additionalProperties: false`, because Anthropic mandates the latter and
# OpenAI's strict mode mandates both. Timestamps are plain strings here: the
# formats vocabulary has no HH:MM:SS, and `parse_timestamp` already accepts what
# models actually produce.
EXTRACT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["beats"],
    "properties": {
        "beats": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "t_start",
                    "t_end",
                    "actors",
                    "type",
                    "summary",
                    "evidence",
                    "narrated",
                ],
                "properties": {
                    "t_start": {"type": "string"},
                    "t_end": {"type": "string"},
                    "actors": {"type": "array", "items": {"type": "string"}},
                    # From BEAT_TYPES, not a second copy of it: llama.cpp
                    # enforces this enum, so a kind the prompt describes and
                    # the enum omits is a kind the model can never emit (#596).
                    "type": {"type": "string", "enum": list(BEAT_TYPES)},
                    "summary": {"type": "string"},
                    "evidence": {"type": "array", "items": {"type": "string"}},
                    "narrated": {"type": "boolean"},
                },
            },
        }
    },
}


@dataclass(frozen=True)
class EventLogEntry:
    """One row of the complete, timestamped event log (#568)."""

    timestamp: str
    """Where in the transcript to look — the beat's first cited line."""

    range_label: str
    """``HH:MM:SS-HH:MM:SS`` for the whole event, which for a point event
    repeats ``timestamp``. Carried alongside rather than instead of it because
    the two answer different questions: "where do I jump to" and "how long did
    this take"."""

    kind: str
    actors: tuple[str, ...]
    summary: str


def render_event_log(validations: list[BeatValidation]) -> list[EventLogEntry]:
    """Every *verified* event, in chronological order, in full (#568).

    This is the other half of the answer to "3-7 paragraphs, but represent every
    event". The summary is written from at most ``_COMPOSE_MAX_BEATS`` of them
    (see :func:`select_beats_for_compose`) and stays a thing a person reads; this
    is the complete list, rendered in code, so a capped summary costs nothing.
    Nothing here is generated at read time — each row is a beat that was checked
    against the transcript when it was extracted.

    Unverified beats are excluded, and that is a hard rule rather than a default.
    A rejected beat's ``problems`` quote transcript content (including a line a
    member may since have had erased) and the log is readable by every campaign
    member, where the run detail behind it is GM-only. An event the validator
    could not confirm belongs on the page that can also show why.

    Ordering is ``in_time_order``, applied here rather than trusted, for the same
    reason ``render_beats_for_compose`` sorts at the door: this is a renderer the
    read path cannot bypass.
    """
    entries: list[EventLogEntry] = []
    for result in in_time_order(validations):
        if not result.ok:
            continue
        beat = result.beat
        cited = sorted(beat.evidence)
        # The *first cited line* rather than ``t_start``: after #333's
        # re-anchoring those usually agree, but where they do not, the citation
        # is the value that was checked against the transcript.
        stamp = cited[0] if cited else beat.t_start
        entries.append(
            EventLogEntry(
                timestamp=format_timestamp(stamp),
                range_label=beat.range_label,
                kind=beat.kind,
                actors=beat.actors,
                summary=beat.summary,
            )
        )
    return entries


def render_summary_anchors(validations: list[BeatValidation]) -> list[tuple[str, str]]:
    """Timestamp anchors from a summary back into the transcript (#334).

    Returns ``(timestamp, what happened)`` pairs in chronological order, one per
    *verified* beat, where the timestamp is the beat's first cited line — the
    place in the transcript a GM would jump to in order to check the summary
    against what was actually said.

    A projection of :func:`render_event_log` rather than its own walk over the
    beats (#568). Both answer "which beats, in what order, anchored where", and
    answering it twice is how the anchor a GM is sent to and the row they read in
    the event log come to disagree — the same argument ``in_time_order`` settles
    for chronology.

    Built in code, never asked of the model. The compose prompt explicitly
    forbids mentioning time ranges, because a model writing its own citations is
    the thing this milestone replaced; these come from beats that have already
    been checked against the transcript, so an anchor cannot point at a line that
    was never spoken.

    Unverified beats are excluded. An anchor is an invitation to go and look, and
    sending a GM to a timestamp for an event the validator rejected would spend
    their trust on the one claim we already know not to make. Those are still
    visible with their reasons through the summarisation-runs API.
    """
    return [(entry.timestamp, entry.summary) for entry in render_event_log(validations)]


def render_summary_anchors_with_people(
    validations: list[BeatValidation],
) -> list[tuple[str, str, tuple[str, ...]]]:
    """:func:`render_summary_anchors` with who each event involved (#1190).

    The same projection of the same log, so the two cannot disagree about which
    events anchor or in what order; the third item is the event's people as it
    stands, which on a GM-corrected event is the GM's list.
    """
    return [
        (entry.timestamp, entry.summary, tuple(entry.actors))
        for entry in render_event_log(validations)
    ]


# Used only when a session produces more verified beats than the compose step
# can hold (#334). The beat list is condensed first, and the condensing pass was
# being handed `_WINDOW_SYSTEM_PROMPT` — which tells the model it is reading
# `'[HH:MM:SS] Speaker: text'` transcript excerpts and asks it not to speculate
# about what came before. A rendered beat list is neither of those things, so the
# model was being briefed on the wrong document at the one moment the pipeline is
# already under pressure.
CONDENSE_BEATS_SYSTEM_PROMPT = (
    "You are a campaign scribe for a tabletop RPG group. "
    "You are given part of a chronological list of VERIFIED EVENTS from one "
    "session, in the format '[hh:mm:ss-hh:mm:ss] (kind) actors: what happened'. "
    "Every entry has already been checked against the transcript — none is a "
    "guess, and none may be dropped. "
    "Compress them into fewer, denser lines, preserving the order, the actors "
    "and the time ranges. Merge only entries describing the same moment. "
    "Do not add events, people or places that are not listed, do not speculate "
    "about what happened before or after, and do not write an introduction or a "
    "conclusion — these lines will be combined with others."
)


# Unchanged by #568, deliberately. Every sentence below is still true of the list
# the model is handed, because that list is now the *selected* one
# (`select_beats_for_compose`): "already narrowed to what matters" is more
# literally true than it was, and "leaving one out loses it" is still true of the
# summary, which is the only place these events are narrated.
#
# What must not appear here is any mention of the event log. A model told its
# omissions are recoverable elsewhere has been given permission to omit, which is
# #423 undone — and a summary that referred to "the full log below" would be
# writing about the page instead of the session.
#
# The closing hook, asked for as *content* rather than by name (#595). Every
# summary prompt used to say "end with a short 'What's next?' hook", and Gemma 4
# 26B read the quoted phrase as the thing to print: both reruns ended on a bare
# "What's next?" heading with nothing under it. Naming what the paragraph must
# *say* leaves no reading in which the heading alone satisfies the instruction.
# Shared by every prose prompt that asks for a hook, so they cannot drift apart;
# ``audio_service.drop_empty_hook`` is the guard for the model that does it anyway.
HOOK_INSTRUCTION = (
    "End with a final short paragraph that begins 'What's next?' and says, in "
    "one or two sentences, what the party is left facing or has decided to do. "
)

COMPOSE_SYSTEM_PROMPT = (
    "You are a campaign scribe for a tabletop RPG group. "
    "You are given a list of verified events from ONE session, already in "
    "chronological order, each with the time range it happened in and who did "
    "it. "
    "Write the session summary (3-7 paragraphs) from them, following that order. "
    # This used to say "cover the key events", which invited the model to
    # select — and it did, dropping about a quarter of the list, including one
    # event it discarded in three consecutive runs (#423). The list has already
    # been filtered twice before it gets here: extracted as a beat, then checked
    # against the transcript. There is no second sieve to apply, so every entry
    # has to survive.
    "EVERY event in the list must be represented in the summary — the list has "
    "already been narrowed to what matters, so leaving one out loses it. "
    "Related events may share a sentence and minor ones need only a clause, but "
    "none may be omitted. "
    # A GM's emphasis (#607). Every listed event must already appear, but the
    # dropped-event check is a heuristic and a model does still drop events; a
    # GM who marked one has said *this* one is not negotiable.
    f"{EMPHASIS_RULE}"
    "Give weight to important NPC introductions or revelations and to "
    "significant decisions. "
    f"{HOOK_INSTRUCTION}"
    "Use plain prose — no bullet lists, and do not mention the list, the time "
    "ranges, or that you were given events. "
    "You MUST NOT introduce any event, person or place that does not appear in "
    "the list, and you MUST NOT change who did what."
)


async def extract_beats(
    prompt: str,
    *,
    target: LLMConfig,
    on_repair=None,
) -> list:
    """Run one beat-extraction call and return the raw beat objects.

    Returns an empty list rather than raising when the model produces nothing
    usable: one barren window should not fail a whole session, and the caller
    logs and falls back when *every* window comes back empty.

    *on_repair* is called (no arguments) when the response did not parse as-is
    and the tolerant parser had to repair it. That is the observable signature of
    **schema enforcement not happening** (#332): on llama.cpp and Ollama the
    schema compiles to a decoding grammar, so a conforming server *cannot* emit
    malformed JSON — if repair was needed, the grammar was not applied, and the
    beats for this window came from the tolerant parser rather than a guarantee.

    That distinction is not hypothetical. #281 records that llama.cpp's own
    documented ``response_format`` shape is silently ignored by real servers, so
    every ``json_schema`` call in production was doing nothing at all while every
    unit test stayed green. A callback rather than a changed return type
    deliberately: the return shape is monkeypatched by a dozen tests, and the
    signal is worth having without churning all of them.
    """
    from app.services.llm_service import generate_structured_text, repair_json_object

    raw = await generate_structured_text(
        prompt,
        target,
        system_prompt=EXTRACT_SYSTEM_PROMPT,
        json_mode=True,
        json_schema=EXTRACT_SCHEMA,
        # No output cap. This is the one structured call whose response length
        # scales with the *input* — a window's worth of beats — and it was
        # silently inheriting generate_structured_text's 2048-token default
        # while nearly every other call in the pipeline passes None.
        #
        # The failure it caused gets worse as models get better: window size is
        # derived from the provider's context, so a 131k-context model puts a
        # whole 77-minute session in one window and asks for every beat in it,
        # which does not fit in 2048 tokens. `_reject_if_truncated` then throws
        # the entire extraction away rather than trust half a JSON object — so
        # the larger the context window, the more completely beat extraction
        # failed. Found by the #349 eval harness on its first real run.
        max_tokens=None,
    )
    payload, repaired = repair_json_object(raw)
    if payload is None:
        # The response itself is never logged — only its size.
        log.warning(
            "Beat extraction returned unparseable JSON (%d chars)", len(raw or "")
        )
        return []
    if repaired:
        log.warning(
            "Beat extraction response needed structural repair — the json_schema "
            "grammar was not enforced by this endpoint, so these beats came from "
            "the tolerant parser rather than a guarantee"
        )
        if on_repair is not None:
            on_repair()

    beats = payload.get("beats") if isinstance(payload, dict) else None
    if not isinstance(beats, list):
        log.warning("Beat extraction returned no 'beats' list")
        return []
    return beats


# ── Did compose actually keep what it was given? (#423) ──────────────────────

# Words too common to be evidence that a specific event survived. Deliberately
# small: this is not linguistics, it is a filter to stop "the party went to the
# room" matching every paragraph ever written about a dungeon.
_COMMON_WORDS = frozenset(
    """
    a an and are as at be been but by can did do does for from get go goes got
    had has have he her hers him his how i if in into is it its me my no not of
    off on one or our out over she so some that the their them then there these
    they this those to too two up us was we were what when where which who will
    with would you your
    about after again all also another any back because before being between
    both come came down during each even every few first give given here just
    like made make many more most much must never new now only other own said
    same see seen should since still such take taken than through time under
    very well went while
    """.split()
)

_TOKEN_RE = re.compile(r"[a-z0-9']+")


def _content_tokens(beat: "Beat") -> set[str]:
    """Content words from a beat's summary.

    Actor names are excluded on purpose: they recur across every beat that
    player appears in, so matching on them would call a dropped event present
    whenever its player is mentioned anywhere in the summary.
    """
    actor_words = {
        word for actor in beat.actors for word in _TOKEN_RE.findall(actor.lower())
    }
    return {
        token
        for token in _TOKEN_RE.findall(beat.summary.lower())
        if len(token) >= 4 and token not in _COMMON_WORDS and token not in actor_words
    }


def unrepresented_beats(validations: list[BeatValidation], summary: str) -> list[Beat]:
    """Verified beats with no discernible trace in *summary*.

    The compose step is handed events that are already filtered — extracted,
    then checked against the transcript — and it was still dropping about a
    quarter of them (#423). One real event was extracted and verified in three
    consecutive runs and left out of the prose in all three, so this is a
    consistent editorial choice rather than sampling noise, and no amount of
    decoding determinism addresses it.

    Matching is on words unique to a beat *within its own session*, not merely
    uncommon in English. The first version of this counted any two content
    words and found nothing missing on a real session where events demonstrably
    were: a session's beats share heavily specific vocabulary — mimic, amphora,
    amulet — so a dropped beat's words turn up anyway because the beat next to
    it got written about. Session-relative rarity is what separates "this event
    was covered" from "this event's subject matter was".

    A heuristic, and still wrong in both directions: a beat with no words of its
    own cannot be checked, and one compressed into a clause that avoids its
    distinctive words reads as absent. It is therefore only ever used to *ask
    again* and to log — never to fail a summary or discard one. Being
    occasionally wrong about which events to re-request is cheap; silently
    losing a verified event is what this exists to stop.

    **A GM-emphasised event is required** (#607). An ordinary beat with no words
    of its own is assumed present, because asking again for it is a guess; an
    emphasised one is not given that benefit of the doubt — the GM said it must
    be there — so it is checked against all of its content words instead, and
    reported missing when none of them appear. Only a beat with no content
    words at all still cannot be checked. ``audio_service.recover_dropped_events``
    also ranks a retry by how many emphasised events it recovers first.
    """
    haystack = summary.lower()
    # ``table_admin`` beats are not part of the story and never narrated (#596,
    # #603), so one missing from the prose is the design working, not a dropped
    # event. Excluded here as well as by ``select_beats_for_compose`` so that no
    # caller can have compose asked again for a rules call or a tangent about
    # another game — and so they do not dilute the session-relative
    # rarity that decides which of a real event's words are its own.
    verified = [
        result.beat
        for result in validations
        if result.ok and result.beat.kind != TABLE_ADMIN
    ]

    document_frequency: dict[str, int] = {}
    tokens_by_beat: list[set[str]] = []
    for beat in verified:
        tokens = _content_tokens(beat)
        tokens_by_beat.append(tokens)
        for token in tokens:
            document_frequency[token] = document_frequency.get(token, 0) + 1

    missing: list[Beat] = []
    for beat, tokens in zip(verified, tokens_by_beat):
        own = {token for token in tokens if document_frequency[token] == 1}
        if not own and beat.emphasised:
            # The GM said this one must be there (#607), so "cannot tell" is not
            # an answer: any of its words will do as evidence, but it needs one.
            own = tokens
        if not own:
            # Nothing distinguishes this beat from its neighbours, so its
            # absence cannot be detected without guessing. Assume it is fine
            # rather than re-request an event that may well be there.
            continue
        if not any(token in haystack for token in own):
            missing.append(beat)
    return missing


def render_missing_beats_reminder(missing: list[Beat]) -> str:
    """The follow-up instruction naming events the first draft left out.

    An emphasised event (#607) keeps its :data:`EMPHASIS_MARKER` here too, so the
    retry reads the same signal the first draft was given.
    """
    lines = "\n".join(
        f"[{beat.range_label}] {', '.join(beat.actors) or 'unclear'}: {beat.summary}"
        f"{f' {EMPHASIS_MARKER}' if beat.emphasised else ''}"
        for beat in missing
    )
    return (
        "Your previous draft left out these verified events, which did happen "
        "and must appear:\n"
        f"{lines}\n\n"
        "Rewrite the summary so every event above is present, keeping "
        "everything you already covered and the same chronological order."
    )


# ── Extracting more than once (#423) ─────────────────────────────────────────

# Extraction passes, adaptive rather than fixed (#423).
#
# Extraction is not deterministic even at temperature 0, and the draws are not
# nested — three identical calls on one real session returned 26, 26 and 25
# beats, and the 25 was not a subset. Different passes surface different events,
# so a second pass reliably finds things the first missed.
#
# Fixed at two, that raised the *mean* (coverage 0.545 to 0.667) and left the
# floor exactly where it was: the worst run is the one where both draws happened
# to be poor, and a fixed count cannot help it. So passes continue while they
# are still paying — stop as soon as one adds no new validated beat.
#
# The cost lands where the benefit is. A session whose first two passes agree
# costs what it costs today; only the sessions that are going badly buy more
# draws, and those are the ones setting the floor.
MIN_BEAT_EXTRACTION_PASSES = 2
MAX_BEAT_EXTRACTION_PASSES = 4


def _same_event(a: Beat, b: Beat) -> bool:
    """Do two beats describe the same event?

    Judged on **cited evidence**, not on how alike the two summaries read. Two
    passes over one transcript will word the same event differently, so text
    similarity would be a guess; citing the same transcript line is a fact, and
    keeping the merge grounded in the transcript is the same principle the
    validator works on.

    Actors must overlap too. One transcript line can carry two different
    people's actions — "I shoot it" / "and I close the door" — so shared
    evidence alone would merge events that only happened at the same moment.
    """
    if not (set(a.evidence) & set(b.evidence)):
        return False
    actors_a = {actor.casefold() for actor in a.actors}
    actors_b = {actor.casefold() for actor in b.actors}
    if not actors_a and not actors_b:
        return True
    return bool(actors_a & actors_b)


# Edge punctuation, and any whitespace next to it, for the exact-duplicate key.
_EDGE_PUNCTUATION_RE = re.compile(r"^[\W_]+|[\W_]+$")


def _normalised_summary(text: str) -> str:
    """*text* casefolded, whitespace collapsed, and punctuation stripped from
    both ends — so that "Clio finds the journal." and "clio finds  the journal"
    are the same words and "Clio finds the journal's key" is not."""
    collapsed = " ".join((text or "").casefold().split())
    return _EDGE_PUNCTUATION_RE.sub("", collapsed)


def _exact_duplicate(a: Beat, b: Beat) -> bool:
    """Are two beats the same words at the same moment (#588)?

    The judgement-free half of #588. A real run kept "Clio discovers the water is
    much deeper…" twice at 00:04:56, word for word, and two more pairs like it,
    because :func:`_same_event` requires shared citations *and* overlapping
    actors and those copies had drifted apart on one or the other. Same start
    second and same normalised text is not a similarity judgement: nothing that
    reads differently, or happened at a different second, can match.

    Same-moment rewordings and one moment split into two beats are deliberately
    *not* caught here. Both need a judgement about meaning, and #588 stays open
    for them.
    """
    if a.t_start != b.t_start:
        return False
    words = _normalised_summary(a.summary)
    return bool(words) and words == _normalised_summary(b.summary)


#: Keys of the *removed* tally :func:`dedupe_beats` fills in.
DEDUPE_SAME_EVENT = "same_event"
DEDUPE_EXACT_DUPLICATE = "exact_duplicate"


def dedupe_beats(
    validations: list[BeatValidation],
    *,
    removed: dict[str, int] | None = None,
) -> list[BeatValidation]:
    """Collapse beats from repeated extraction passes onto one per event.

    Biased towards keeping. A duplicate costs a sentence written twice, which a
    reader notices and shrugs at; an over-merge silently loses an event, which
    is the failure this whole milestone exists to stop.

    Two rules, the second tried only when the first matches no kept beat — so
    everything the first rule caught before #588 is caught, and merged into the
    same survivor, exactly as it was:

    * **Same event** (:func:`_same_event`) — a shared citation and an
      overlapping actor. The survivor is chosen by :func:`_outranks`.
    * **Exact duplicate** (:func:`_exact_duplicate`, #588) — the same start
      second and the same normalised summary text, whatever the citations and
      actors say. The **first occurrence is kept**, with one exception taken
      from the rule below: a verified copy replaces an unverified one, because
      keeping the unverified first copy would drop an event the validator had
      confirmed. Citation count does not decide here, since the two say the same
      thing in the same words.

    **No fields are merged** under either rule: the survivor keeps its own
    evidence and actors, and the other copy's are dropped with it. Unioning
    them would produce a beat nobody validated — its citations were checked as
    a set against its own actors, and the other copy's may be the very ones the
    validator rejected.

    *removed*, when given, is incremented per rule (keys
    :data:`DEDUPE_SAME_EVENT` and :data:`DEDUPE_EXACT_DUPLICATE`) by the number
    of beats that rule removed, so a caller merging several passes can report
    the total and each rule's share. Because the exact rule is only a fallback,
    its count is precisely what it adds over the older rule.

    When two beats do describe one event, **a beat that passed validation always
    beats one that did not**, and only then does citation count decide.

    Citation count alone was the rule, and it inverted the milestone's whole
    premise (#333). ``gather_validated_beats`` validates each pass *before*
    merging, so both sides carry a verdict by the time they get here — and a
    second-pass beat citing the same real line plus one hallucinated stamp has
    two citations against a clean beat's one. It won. A verified event was
    replaced by an unverified one describing the same thing, the replacement
    never reached compose (``render_beats_for_compose`` skips failing beats),
    and the event vanished from the summary having been correctly extracted and
    correctly checked. More citations are only better when they are real.
    """
    kept: list[BeatValidation] = []
    for candidate in validations:
        index = _first_match(kept, candidate.beat, _same_event)
        if index is not None:
            if _outranks(candidate, kept[index]):
                kept[index] = candidate
            rule = DEDUPE_SAME_EVENT
        else:
            index = _first_match(kept, candidate.beat, _exact_duplicate)
            if index is None:
                kept.append(candidate)
                continue
            # First occurrence kept, unless only the later copy is verified —
            # or, verdicts equal, only the later copy is a story kind (#596).
            existing = kept[index]
            if candidate.ok != existing.ok:
                replace = candidate.ok
            else:
                replace = bool(_story_over_table_admin(candidate, existing))
            if replace:
                kept[index] = candidate
            rule = DEDUPE_EXACT_DUPLICATE
        if removed is not None:
            removed[rule] = removed.get(rule, 0) + 1
    return kept


def _first_match(kept: list[BeatValidation], beat: Beat, matches) -> int | None:
    """Index of the first kept beat *matches* pairs with *beat*, or None."""
    return next(
        (index for index, existing in enumerate(kept) if matches(existing.beat, beat)),
        None,
    )


def _story_over_table_admin(
    candidate: BeatValidation, existing: BeatValidation
) -> bool | None:
    """Between two copies of one event, prefer the story kind (#596, #588).

    Returns True when *candidate* should replace *existing*, False when
    *existing* should stay, and None when this rule has no opinion — which is
    whenever the two differ on verification (the #333 rule decides that, first
    and always) or whenever they do not differ on being ``table_admin``.

    Two extraction passes can label the same event differently, one as story
    and one as ``table_admin``. Whichever copy survives dedupe decides where the
    event goes: a story copy is narrated, a ``table_admin`` copy is folded out
    of the summary. Letting citation count or arrival order pick would let a
    real event silently leave the summary because the pass that mislabelled it
    happened to cite one more line — breaking the promise the label rests on,
    that a mislabel costs one folded row and never a lost event. So between
    equally verified copies the story kind wins, whatever the citations say.
    The worst case is the reverse mistake: table admin narrated as a sentence,
    which is what happened before #596 and is visible rather than lost.

    Called by both dedupe rules — :func:`_outranks` for a shared-evidence
    match and the exact-duplicate branch of :func:`dedupe_beats` (#588).
    """
    if candidate.ok != existing.ok:
        return None
    candidate_admin = candidate.beat.kind == TABLE_ADMIN
    existing_admin = existing.beat.kind == TABLE_ADMIN
    if candidate_admin == existing_admin:
        return None
    return existing_admin


def _outranks(candidate: BeatValidation, existing: BeatValidation) -> bool:
    """Should *candidate* replace *existing* as the surviving duplicate?

    Verification first (#333), then the story kind over ``table_admin``
    (:func:`_story_over_table_admin`, #596), then citation count.
    """
    if candidate.ok != existing.ok:
        return candidate.ok
    preferred = _story_over_table_admin(candidate, existing)
    if preferred is not None:
        return preferred
    return len(candidate.beat.evidence) > len(existing.beat.evidence)


# ── Did compose introduce anyone unverified? (#334) ───────────────────────────
#
# ``unrepresented_beats`` (#423) checks the omission direction: a verified
# event with no trace in the prose. This is the complement — a *sentence* in
# the prose naming someone no verified beat, speaker or character accounts
# for. Together they cover both ways compose can disagree with what it was
# given; neither substitutes for the other.
#
# Today the only defence against invention is a prompt instruction ("You MUST
# NOT introduce any event, person or place that does not appear in the
# list."). That is trust, and this is what replaces it with a check — for the
# actor half of that sentence, not the event half, which #423 already covers.
#
# Content overlap was tried for the omission direction and failed twice
# (#423): a session's beats share heavily specific vocabulary, so token
# overlap cannot separate "covered" from "adjacent". Named actors avoid that
# failure because the set is *closed* — every speaker, every character they
# run, and every actor a verified beat named is known in advance, so a
# capitalised name outside that set is either an invented person or a
# GM-narrated NPC the validator already accepted without ever putting them in
# `actors` (see `test_an_npc_named_by_the_gm_is_accepted`). The second check —
# does the name appear anywhere in a verified beat's own summary text — is
# what tells those two apart.

# Sentence splitting deliberately simple: a run of whitespace following
# sentence-ending punctuation. This only ever reads prose this pipeline itself
# composed, so it does not need to survive abbreviations or nested quotation
# the way a general-purpose sentence splitter would.
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")

# A capitalised word, or a run of them — the shape a person or place name
# takes in English prose ("Kira", "Baron Thaddeus"). A lowercase word (an
# article, a preposition) breaks the run, so "the Sunken Keep" reads as one
# candidate ("Sunken Keep") rather than swallowing "the".
_NAME_RUN_RE = re.compile(r"[A-Z][A-Za-z'’-]*(?:\s+[A-Z][A-Za-z'’-]*)*")

# Words that legitimately open a sentence in composed prose without being a
# name. Beyond `_COMMON_WORDS` (which is about content-word rarity, not
# capitalisation), these are the transition adverbs a scribe reaches for
# between beats — "Meanwhile", "Afterward" — which read exactly like a name to
# a check that only looks at capitalisation.
#
# The second block is what real runs actually produced (#566, #567): every one
# of "Early", "Fortunately", "Undeterred", "Continuing", "Ahead", "Getting",
# "Whatever", "Among" and "Rounding" was reported as an invented person. The
# list is belt to the braces of the rule below — a sentence's first word is set
# aside anyway unless something else vouches for it — and exists for the case
# where a word here *does* turn up capitalised mid-sentence somewhere and would
# otherwise be vouched for by coincidence. It is deliberately not an attempt to
# enumerate the openers a scribe can reach for; that set has no end, which is
# why the rule and not the list is the fix.
_SENTENCE_OPENERS = frozenset(
    """
    meanwhile afterward afterwards eventually elsewhere suddenly finally
    later next once following instead nevertheless nonetheless however
    therefore thus moreover furthermore consequently regardless meantime
    early fortunately unfortunately thankfully undeterred continuing
    ahead getting whatever among rounding shortly soon returning leaving
    arriving despite within beyond across although though inside outside
    together throughout briefly upon having faced armed realising realizing
    """.split()
)

_NOT_A_NAME = _COMMON_WORDS | _SENTENCE_OPENERS

# A trailing possessive must not turn "Kira's" into a name the allowed set
# does not recognise just because it does not literally say "Kira".
_POSSESSIVE_RE = re.compile(r"['’]s$")


def _vouched_for_words(summary: str) -> frozenset[str]:
    """Words *summary* itself shows are capitalised for a reason (#567).

    A word capitalised at the start of a sentence tells you nothing: English
    capitalises the first word of every sentence whether or not it is a name.
    The same word capitalised *anywhere else* in the same summary does tell you
    something, because nothing but a name (or an acronym) is capitalised
    mid-sentence in composed prose.

    So this collects every capitalised word that appears somewhere other than a
    sentence's first position, and :func:`_capitalised_names` uses it to decide
    whether a sentence-opening capital is a name the summary mentions elsewhere
    or the ordinary grammar of a sentence.
    """
    vouched: set[str] = set()
    for raw_sentence in _SENTENCE_SPLIT_RE.split((summary or "").strip()):
        sentence = raw_sentence.strip()
        for index, match in enumerate(_NAME_RUN_RE.finditer(sentence)):
            words = match.group(0).split()
            if index == 0:
                # The sentence's own first word, which is the one carrying no
                # information. The rest of the run is mid-sentence and counts.
                words = words[1:]
            for word in words:
                vouched.add(_POSSESSIVE_RE.sub("", word).casefold())
    return frozenset(vouched)


def _capitalised_names(
    sentence: str, *, vouched: frozenset[str] = frozenset()
) -> list[str]:
    """Capitalised word runs in *sentence*, minus its uninformative first word.

    A sentence's first word is capitalised by grammar, so on its own it is not
    evidence of anything. Treating it as a name is what made the critic report
    "Early", "Fortunately", "Undeterred", "Continuing", "Ahead", "Getting",
    "Whatever", "Among" and "Rounding" as invented people on real runs (#567) —
    a list no stoplist was ever going to finish.

    So the first word of a sentence is dropped unless something vouches for it:
    it is a name the caller already knows, or the same word appears capitalised
    mid-sentence somewhere else in the summary (see :func:`_vouched_for_words`),
    where grammar does not explain it. Words in `_NOT_A_NAME` are dropped even
    when vouched for.

    Only the first *word* goes, not the whole run: "Baron Thaddeus arrived"
    still surfaces "Thaddeus", and a run following a lowercase word is
    mid-sentence and untouched, so "Meanwhile, Baron Thaddeus arrived" surfaces
    "Baron Thaddeus" whole.

    The cost is a name mentioned exactly once, at the start of exactly one
    sentence, which now goes unreported — recorded in
    :func:`unsupported_sentences`'s own list of known false negatives. That is
    the trade this check has always made: it is a log line either way, and one
    that cries wolf on ordinary prose is one nobody reads.

    Single-letter runs are dropped outright: they are "I" far more often than an
    initial, and matching them turns any quoted first-person line into a false
    positive.
    """
    names: list[str] = []
    for index, match in enumerate(_NAME_RUN_RE.finditer(sentence)):
        text = match.group(0)
        if len(text) < 2:
            continue
        if index == 0:
            words = text.split()
            first = _POSSESSIVE_RE.sub("", words[0]).casefold()
            if first in _NOT_A_NAME or first not in vouched:
                text = " ".join(words[1:])
                if len(text) < 2:
                    continue
        names.append(text)
    return names


def unsupported_sentences(
    validations: list[BeatValidation],
    identities: list[SpeakerIdentity],
    summary: str,
) -> list[tuple[str, str]]:
    """Prose sentences naming someone no verified beat or speaker accounts for.

    Returns ``(sentence, reason)`` pairs. Never used to alter or reject
    *summary* — a summary the GM can read beats one withheld because a
    heuristic was unsure, which is why the caller only ever logs this.

    The allowed set is closed by construction: every identity's label,
    display name and characters, plus every actor named in any *verified*
    beat. A capitalised name outside that set is checked once more before
    being called unsupported — against the verified beats' own summary text —
    because an NPC the GM narrates legitimately appears there without ever
    being listed as an `actor` (the beat validator accepts exactly that
    shape). Only a name that clears neither check is reported.

    Deliberately conservative in both directions, and asymmetrically so: a
    false positive here is a line in a log; a false negative is the status quo
    this milestone is improving on, so ties are broken towards silence.
    Known ways it still gets this wrong:

    * **False positives** — a place or NPC name the GM narrated in a way no
      verified beat's summary text happens to repeat verbatim (a paraphrase,
      a nickname); the tail of a sentence-opening run whose first word was set
      aside ("Baron Thaddeus" reported as "Thaddeus").
    * **False negatives** — an invented name that happens to match an
      existing identity or character name; one folded into a verified beat's
      own summary text by coincidence; anything not shaped like a capitalised
      word run (lowercased, or referred to only by pronoun); and, since #567, a
      name the summary uses exactly once and only as the first word of a
      sentence, where nothing distinguishes it from the grammar.
    """
    if not summary or not summary.strip():
        return []

    verified = [result.beat for result in validations if result.ok]

    allowed: set[str] = set()
    for ident in identities or ():
        allowed.add(ident.label.casefold())
        if ident.display_name:
            allowed.add(ident.display_name.casefold())
        for character in ident.characters:
            allowed.add(character.casefold())

    beat_text_parts: list[str] = []
    for beat in verified:
        for actor in beat.actors:
            allowed.add(actor.casefold())
        beat_text_parts.append(beat.summary.casefold())
    beat_text = " ".join(beat_text_parts)

    # What a sentence-opening capital may be believed on (#567): a word of a
    # name that is already known, or a word the summary itself capitalises
    # somewhere grammar does not explain. Everything else opening a sentence is
    # set aside, because "Undeterred" and "Elyndra" are the same shape and only
    # one of them is a person.
    vouched = _vouched_for_words(summary) | {
        word for name in allowed for word in name.split()
    }

    findings: list[tuple[str, str]] = []
    for raw_sentence in _SENTENCE_SPLIT_RE.split(summary.strip()):
        sentence = raw_sentence.strip()
        if not sentence:
            continue
        for name in _capitalised_names(sentence, vouched=vouched):
            key = _POSSESSIVE_RE.sub("", name).casefold()
            if key in allowed or key in beat_text:
                # Either a known speaker/character/actor, or present in a
                # verified beat's own text — most likely a GM-narrated NPC.
                continue
            findings.append(
                (
                    sentence,
                    f"{name!r} is not a known speaker, character or "
                    "verified-beat actor",
                )
            )
    return findings


# ── Answers mistaken for events (#584) ───────────────────────────────────────
#
# Every summariser tried on one real session — a 9B local model, a 26B one, and
# a frontier hosted model — reported the party as being in the place the session
# was about them being teleported *away* from. All three were repeating one
# verified beat, and the beat was honestly cited: the GM really did say "you're
# in <place>", a few turns into a run of players asking where they had been
# *before* the caves. The tense was answering a question about the past.
#
# ``validate_beats`` cannot catch that and should not try. Its checks are
# decidable — was this line spoken, did this actor speak it — which is what makes
# it free, model-independent and trustworthy. "Was this line answering a question
# rather than narrating" is not decidable from the text, so the fix is the
# extraction prompt (see ``EXTRACT_SYSTEM_PROMPT``'s rule about answering a
# player's question). What follows is how we find out whether that rule is
# working, and it is deliberately *not* a validation problem.
#
# Why not a problem: a ``problems`` entry keeps a beat out of compose and out of
# the anchors, so a false positive would delete a real event from the summary —
# the exact trade #333 exists to refuse. The word-count bound below is the only
# thing standing between this heuristic and a laconic GM's most consequential
# line ("The bypass has closed."), and how terse a GM is is not a property of
# whether something happened. Measured before choosing, and re-measured on *raw*
# transcript lines when the check moved onto them (#584): over the synthetic
# session's golden transcript (218 raw lines, 71 of them the GM's) this shape
# matches exactly one GM line, and that one is table talk; over the 25 canned
# beats in the eval fixtures it matches none. The compacted view of the same
# transcript also matches one, of 66 GM lines — because that fixture is authored
# as strict turn-taking and barely compacts at all (9 of its 209 compacted lines
# merge two raw lines each; none merge three). So it cannot demonstrate the
# blindness #584 records, and the two figures agreeing is a property of the
# fixture rather than evidence the change is a no-op. On a real transcript, where
# a quarter of the lines merge, the shape now matches things it structurally
# could not before, and the false-positive rate there remains *unmeasured* —
# fixing a threshold before observing the distribution is the trap this project
# keeps naming, so this reports rather than rejects, and the counts are what a
# later decision to reject would be made on.

_ANSWER_REPLY_MAX_WORDS = 8
"""How short a GM line has to be to read as a reply rather than as narration.

A bound on the shape, not a claim about meaning: narration introducing a new
event is normally a sentence or more, and the line behind #584 was four words."""

_ANSWER_QUESTION_LOOKBACK_LINES = 3
"""How far back to look for the question a short GM line might be answering.

Counted in **raw** transcript lines, which is the unit the number was chosen in:
three because the motivating exchange put two turns between the player's
question and the GM's answer — a follow-up question, a one-word refusal, and
another player guessing a name. Wider sweeps up ordinary narration: at six lines
with no length bound, 40 of that golden transcript's 71 raw GM lines follow a
question, the session's pivotal reveal among them."""


def merged_line_spans(
    compacted: list[TranscriptLine], raw: list[TranscriptLine]
) -> list[tuple[int, ...]]:
    """For each *compacted* line, the *raw* lines it was merged from (#584).

    ``audio_service.compact_transcript`` partitions the transcript into runs of
    one speaker and keeps each run's first stamp, so a line the pipeline reads is
    a *window* over consecutive raw lines. Any test about how a line was said —
    how long it is, what came just before it — is a test about the contents of
    that window and cannot be applied to the window itself.

    Aligned by walking both lists in step and matching on (stamp, speaker),
    rather than by arithmetic on the stamps: several speakers can legitimately
    share a second, and a purely stamp-bounded window is *empty* whenever the
    next compacted line carries the same stamp as this one — 4 of 209 lines on
    the one transcript this was measured against, each of which would silently
    stop being checked. A compacted line that cannot be aligned at all falls back
    to the raw lines carrying its exact stamp, which is what this module did
    before it knew about compaction.
    """
    if raw is compacted:
        return [(position,) for position in range(len(compacted))]

    firsts: list[int | None] = []
    cursor = 0
    for line in compacted:
        found = None
        for index in range(cursor, len(raw)):
            if (
                raw[index].seconds == line.seconds
                and raw[index].speaker == line.speaker
            ):
                found = index
                break
        firsts.append(found)
        if found is not None:
            cursor = found + 1

    # Each aligned line ends where the next aligned one begins, walked backwards
    # so an unalignable line in between does not shorten its neighbour.
    ends = [len(raw)] * len(firsts)
    following = len(raw)
    for position in range(len(firsts) - 1, -1, -1):
        ends[position] = following
        if firsts[position] is not None:
            following = firsts[position]

    spans: list[tuple[int, ...]] = []
    for position, first in enumerate(firsts):
        if first is None:
            spans.append(
                tuple(
                    index
                    for index, line in enumerate(raw)
                    if line.seconds == compacted[position].seconds
                )
            )
            continue
        spans.append(tuple(range(first, max(first + 1, ends[position]))))
    return spans


def answer_shaped_beats(
    validations: list[BeatValidation],
    transcript: str,
    identities: list[SpeakerIdentity],
    *,
    raw_transcript: str | None = None,
) -> list[tuple[Beat, str]]:
    """Verified beats whose only evidence looks like an answer, not an event.

    Returns ``(beat, reason)`` pairs. Never alters or rejects anything — the
    caller only counts them, the same contract :func:`unsupported_sentences`
    has and for the same reason: a summary a GM can read beats one withheld
    because a heuristic was unsure.

    The shape reported is narrow on purpose. Every transcript line the beat
    cites must be the GM's, each must be short enough to be a reply rather than
    narration, and a *player* must have asked a question within the few lines
    before the first of them. A beat citing a player's own line is left alone,
    because a player describing their action is the ordinary evidence for an
    event; so is a beat the validator already flagged, which does not reach
    compose anyway.

    *transcript* is the text the beat's citations resolve against — the compacted
    one (#341) in the pipeline. *raw_transcript*, when given, is the transcript
    before compaction, and the tests above are applied to **its** lines: a cited
    stamp is resolved to the run of raw lines the compacted line covers (see
    :func:`merged_line_spans`) and every one of them is checked. Without it the
    check was structurally blind rather than merely narrow (#584). In the
    compacted view a GM who answers in three short bursts is one line several times
    the length of any of them, so the word-count bound that gives this predicate
    its precision could never fire; and a player whose question is followed by one more remark of
    their own is a line that no longer ends in a question mark. Both were true of
    the exchange #584 was reported from, which is why the run it was reported
    from logged nothing at all. Omitting *raw_transcript* still works and simply
    reads every compacted line as one line, which is what a test with no
    compaction in it wants.

    Both directions of error are known, and the asymmetry is the point — a false
    positive is a number in a log, a false negative leaves us where #584 found
    us:

    * **False negatives** — the same falsehood gets past this with any
      variation: a wordier answer, a question five turns back, one cited player
      line alongside the GM's, or the model paraphrasing the answer into the
      past tense ("the party arrived in X"). A GM whose answer sits inside a run
      of their own narration is another, because *every* raw line in the run has
      to be reply-shaped; loosening that to "any of them" would report a beat
      drawn from the narration it happens to be filed with. The prompt is what
      prevents all of those.
    * **False positives** — a GM who narrates a real event in one short line
      inside a run of questions.
    """
    compacted = transcript_lines(transcript)
    if not compacted:
        return []
    raw = transcript_lines(raw_transcript) if raw_transcript else []
    if not raw:
        # No raw text, or none of it parseable: the compacted lines are all there
        # is to check, and each stands for itself.
        raw = compacted
    spans = merged_line_spans(compacted, raw)
    gm_labels = {ident.label for ident in identities or () if ident.is_gm} or {GM_LABEL}
    positions: dict[int, list[int]] = {}
    for position, line in enumerate(compacted):
        positions.setdefault(line.seconds, []).append(position)

    findings: list[tuple[Beat, str]] = []
    for result in validations or ():
        # A beat the extractor labelled ``table_admin`` (#596) is an answer the
        # model already recognised as not an event, and it never reaches
        # compose. Counting it would make this number go *up* as the prompt
        # starts working; left out, it measures answers still posing as events.
        if not result.ok or result.beat.kind == TABLE_ADMIN:
            continue
        cited = sorted(
            index
            for stamp in result.beat.evidence
            for index in positions.get(stamp, ())
        )
        if not cited:
            continue
        evidence = [index for position in cited for index in spans[position]]
        if not evidence:
            continue
        if any(raw[index].speaker not in gm_labels for index in evidence):
            continue
        if any(
            len(raw[index].text.split()) > _ANSWER_REPLY_MAX_WORDS for index in evidence
        ):
            continue
        first = min(evidence)
        question = next(
            (
                raw[index]
                for index in range(
                    max(0, first - _ANSWER_QUESTION_LOOKBACK_LINES), first
                )
                if raw[index].speaker not in gm_labels
                and raw[index].text.rstrip().endswith("?")
            ),
            None,
        )
        if question is None:
            continue
        findings.append(
            (
                result.beat,
                f"cites only a short {GM_LABEL} reply, within "
                f"{_ANSWER_QUESTION_LOOKBACK_LINES} lines of a player's question "
                f"at {format_timestamp(question.seconds)} — it may be answering "
                "that question rather than describing an event",
            )
        )
    return findings


# ── Table admin the extractor did not label (#596) ───────────────────────────
#
# ``TABLE_ADMIN`` works only if the model uses it. Whether it does is a question
# about the model, so it is answered by measuring rather than by trusting the
# prompt: after validation, count the verified beats that are shaped like the
# GM running the table and were labelled ``other`` anyway. The shape is the one
# the motivating replay produced — "The GM fixes Wyatt's position on the map.",
# "The GM explains what a thresher is." — and it is deliberately narrow.
#
# Report-only, and logged rather than stored. Nothing is relabelled: this is a
# regex over a model's sentence, and relabelling on it would move real events
# out of the summary on a guess — "The GM describes the results of the
# ritual" can be the session's turning point. A false positive here is a
# number in a log; that is the trade ``answer_shaped_beats`` makes for the same
# reason.

_TABLE_ADMIN_OPENING_RE = re.compile(
    rf"^the\s+{re.escape(GM_LABEL)}\s+(?:"
    # Present tense is what the replay produced; past tense is what the prompt
    # asks for ("plain past tense"), so both are the same sentence.
    r"ask(?:s|ed)|explain(?:s|ed)|clarif(?:ies|ied)|allow(?:s|ed)|agree(?:s|d)"
    r"|rule(?:s|d)|decide(?:s|d)|move(?:s|d)|adjust(?:s|ed)|fix(?:es|ed)"
    r"|confirm(?:s|ed)|describe(?:s|d)\s+the\s+results?"
    r")\b",
    re.IGNORECASE,
)


def looks_like_table_admin(beat: Beat, gm_labels: set[str] | frozenset[str]) -> bool:
    """Is *beat* table admin that the extractor labelled ``other`` (#596)?

    All three must hold: the kind is ``other``; every actor is the GM (and there
    is at least one — a beat with nobody in ``actors`` is not "only the GM");
    and the summary opens "The GM" followed by one of the verbs a GM uses to run
    the table — asks, explains, clarifies, allows, agrees, rules, decides,
    moves, adjusts, fixes, confirms, or describes the results.

    A player among the actors is enough to say no: "The GM allows Kira to..."
    with Kira as an actor is the fiction moving, whatever the verb.
    """
    if beat.kind != "other" or not beat.actors:
        return False
    gm = {label.casefold() for label in gm_labels}
    if any(actor.casefold() not in gm for actor in beat.actors):
        return False
    return bool(_TABLE_ADMIN_OPENING_RE.match(beat.summary.strip()))


def unlabelled_table_admin(
    validations: list[BeatValidation], identities: list[SpeakerIdentity]
) -> list[Beat]:
    """Verified beats that :func:`looks_like_table_admin` matches (#596).

    Verified only: an unverified beat reaches neither the summary nor the event
    log, so how it was labelled is not what this count is for. ``GM_LABEL`` is
    always a GM label here as well as any identity marked as the GM, because
    it is what the transcript calls the GM and so what the model writes.
    """
    gm_labels = {ident.label for ident in identities or () if ident.is_gm}
    gm_labels.add(GM_LABEL)
    return [
        result.beat
        for result in validations or ()
        if result.ok and looks_like_table_admin(result.beat, gm_labels)
    ]
