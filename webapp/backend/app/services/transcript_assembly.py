"""One transcript out of several speakers', and checks that it is all there.

Part of what was one file, ``audio_service.py`` (#1669).
"""

import logging
from pathlib import Path

from app.services import beat_service, play_evidence
from app.services.recorded_tracks import (
    Track,
    UNREADABLE_WAV,
    _SILENT_TRACK_PEAK,
    _wav_duration_seconds,
    audible_extent_seconds,
)


log = logging.getLogger(__name__)


# Longest span a merged same-speaker run may cover (#341). The merged line keeps
# the run's first timestamp, so this is the worst-case error between when a beat
# says something happened and when it actually did.
_COMPACT_MAX_RUN_SECONDS = 30


# ── Duration invariants (#324) ────────────────────────────────────────────────
#
# Every per-speaker track is placed against one session wall clock and tail-
# padded to the recording's length, so each must span the whole session. When
# that stopped being true (#320), the merge combined mutually incomparable
# per-speaker clocks and produced a scrambled, misattributed transcript — for
# months, undetected, because nothing compared the audio against the duration
# the pipeline was already being handed.
#
# Checking timestamp monotonicity would not have caught it: the merge sorts by
# start time, so output is non-decreasing for *any* input. The detectable signal
# was always magnitude, not order.

DURATION_GUARD_MIN_SECONDS = 600  # below this, timing noise dominates
TRACK_COVERAGE_MIN = 0.9  # a track shorter than this fraction is broken
TRANSCRIPT_COVERAGE_MIN = 0.6  # merged timeline must span at least this much


# A track with at least this much detected speech that produced no segments at
# all was not transcribed — it was skipped. Below it, a speaker who only ever
# said "yeah" a few times can legitimately come back empty, and failing the
# whole session over them would be the quiet-player mistake again (#343).
SPEAKER_MISSING_MIN_SPEECH_SECONDS = 30.0


def check_every_speaker_was_transcribed(
    tracks: list[Track],
    segments: list[dict],
    speech_seconds: dict[str, float] | None = None,
) -> None:
    """Raise if a track we sent came back with no segments at all.

    The transcription server can skip a track it cannot read and still answer
    200 with everyone else's speech. Nothing downstream would notice: empty
    segments are filtered silently, and the merged transcript looks complete
    because it is complete for everybody who *is* in it.

    From the GM's side that reads as misattribution rather than absence. The
    missing player's actions survive only in other people's reactions to them,
    so the summary credits whoever reacted — which is exactly the complaint
    that started this milestone.

    *speech_seconds* maps a track owner to how much speech VAD actually found.
    Where it is known, a speaker who produced nothing is only an error if they
    had a substantial amount to transcribe; a player who said "yeah" twice can
    legitimately come back empty, and failing a whole session over them is the
    same quiet-player mistake #348 had to avoid. Without it, any absence is
    treated as an error, because the whole track was sent and should have
    yielded something.
    """
    produced = {str(s.get("track_owner_id") or "") for s in segments}
    missing = [t for t in tracks if t.owner_id not in produced]
    if not missing:
        return

    speech = speech_seconds or {}
    dropped: list[Track] = []
    for track in missing:
        seconds = speech.get(track.owner_id)
        if seconds is None or seconds >= SPEAKER_MISSING_MIN_SPEECH_SECONDS:
            dropped.append(track)
        else:
            log.warning(
                "Speaker %r produced no transcript from %.1fs of speech — too "
                "little to call a failure, but their words are missing",
                track.label,
                seconds,
            )

    if dropped:
        names = ", ".join(
            f"{t.label!r} ({speech.get(t.owner_id, 0):.0f}s of speech)" for t in dropped
        )
        raise RuntimeError(
            f"Transcription returned nothing for {len(dropped)} speaker(s) who "
            f"were sent: {names}. Refusing to build a transcript that silently "
            "omits a participant — their actions would be credited to whoever "
            "reacted to them."
        )


def derive_session_duration(audio_dir: Path) -> int:
    """Recover a session's length from the tracks on disk, or 0 if it cannot.

    A reprocess used to pass ``0`` for the duration, on the reasoning that a
    manual retry of an already-suspect recording should not be blocked by the
    guards. But ``0`` does not mean "proceed anyway" — it means *both* guards
    silently return, including the transcript-coverage one, which checks
    something a retry has no reason to skip. And nothing told the GM that the
    checks had been skipped at all (#421).

    The duration was never actually unknown: every track spans the whole session
    by construction since #320, so the longest one is the session. Deriving it
    lets the invariants run on a retry the same as on a first pass — and when a
    recording genuinely is mis-clocked, a retry that fails with "this track
    covers 8% of the session" is a far better outcome than one that quietly
    rebuilds the same scrambled transcript.

    Returns 0 when there is nothing readable to measure, which restores the old
    skip — the caller logs that rather than passing over it in silence.
    """
    longest = 0.0
    for wav in sorted(audio_dir.glob("*.wav")):
        try:
            longest = max(longest, _wav_duration_seconds(wav))
        except UNREADABLE_WAV as exc:
            log.warning("Could not read %s while sizing the session: %s", wav.name, exc)
    return int(longest)


def check_tracks_cover_session(tracks: list[Track], duration_seconds: int) -> None:
    """Raise if any track is materially shorter than the recorded session.

    The cheapest available check, and it runs before a byte reaches the GPU.
    Skipped when *duration_seconds* is trivially small, where timing noise
    dominates. It used to be skipped on every reprocess too, because the retry
    endpoints passed 0 — nominally so an admin could re-run a suspect recording
    without being blocked. In practice that disabled the transcript-coverage
    check as well, silently, and a retry that quietly rebuilds a scrambled
    transcript is not a service to anyone. Reprocess now derives the real
    duration (#421); see :func:`derive_session_duration`.
    """
    if duration_seconds <= DURATION_GUARD_MIN_SECONDS:
        return
    for track in tracks:
        try:
            track_seconds = _wav_duration_seconds(track.path)
        except UNREADABLE_WAV as exc:
            # One damaged file says nothing about the others' timeline.
            log.warning("Could not measure %r for coverage: %s", track.label, exc)
            continue
        if track_seconds < TRACK_COVERAGE_MIN * duration_seconds:
            raise RuntimeError(
                f"Track for {track.label!r} covers {track_seconds:.0f}s of a "
                f"{duration_seconds}s recording "
                f"({track_seconds / duration_seconds:.0%}). Per-speaker tracks "
                "must span the whole session — this recording would produce a "
                "scrambled, misattributed transcript. Check the bot's capture "
                "timeline before reprocessing."
            )


def check_transcript_covers_session(
    all_segments: list[dict], duration_seconds: int, tracks: list[Track]
) -> None:
    """Raise if the merged timeline covers only a fraction of the *audible* audio.

    Belt and braces behind :func:`check_tracks_cover_session`: catches the case
    where tracks are the right length but transcription came back covering only
    part of them.

    ## Why the denominator is not the wall clock (#431)

    It used to be, and that made the ratio *speech-end ÷ wall-clock*, which is
    not a coverage measure of anything. Every track is tail-padded with silence
    to the recording's full length, and nothing stops a recording when the
    channel empties — there is no ``voice_state_update`` listener, only the
    six-hour cap. So a table that played for two hours and forgot to stop for
    another fifty minutes produced a complete, correctly attributed transcript
    ending at 58% of the clock, and this guard destroyed it.

    Destroyed, not merely rejected: the check runs after transcription and
    before the merge, so the GPU work was already paid for and the segments
    were already correct. The duration is re-derived from the same padded tracks
    on every retry, so it failed identically each time, and the message blamed
    the capture clock — sending whoever read it into code that was working.

    The audible extent is the honest denominator. If the tracks fall silent
    forty minutes before the recording stops, a transcript that also stops there
    has covered everything there was to cover.

    *tracks* is required rather than optional on purpose. Defaulting it would
    leave a caller silently measuring against the wall clock again, which is the
    bug this exists to remove.
    """
    if duration_seconds <= DURATION_GUARD_MIN_SECONDS or not all_segments:
        return

    reference = audible_extent_seconds(tracks, _SILENT_TRACK_PEAK)
    if reference is None:
        # Unmeasurable is not zero. Falling back to the wall clock here would
        # reintroduce #431 through the back door, and this guard is not worth a
        # false positive: the shape it uniquely catches — full-length tracks on
        # mutually incomparable clocks — cannot be produced by capture since
        # #320 placed every track against a single t0.
        log.warning(
            "Could not measure the audible extent of any track; skipping the "
            "transcript coverage check rather than guessing at it"
        )
        return
    if reference <= DURATION_GUARD_MIN_SECONDS:
        return

    last_end = max(s["end"] for s in all_segments)
    if last_end < TRANSCRIPT_COVERAGE_MIN * reference:
        raise RuntimeError(
            f"Transcript timeline ends at {last_end:.0f}s, but the tracks carry "
            f"audible speech up to {reference:.0f}s "
            f"({last_end / reference:.0%} covered) of a {duration_seconds}s "
            "recording. Transcription returned only part of what was sent; "
            "refusing to merge."
        )


def order_segments(all_segments: list[dict]) -> list[dict]:
    """Return *all_segments* in stable, deterministic transcript order.

    Sorting by start time alone left the order of two segments sharing a start
    dependent on which path produced them — the VAD path feeds them in filename
    order, the session endpoint in whatever order the server returned. Adding
    the track owner as a tie-break makes the rendered transcript reproducible
    across runs, which matters now that beat evidence cites timestamps: the same
    input must always render the same lines (part of #345).
    """
    return sorted(
        all_segments,
        key=lambda s: (
            s["start"],
            str(s.get("track_owner_id") or ""),
            s.get("speaker") or "",
        ),
    )


def _overlap_owner(segment: dict) -> str:
    """The identity used to decide whether two segments are "the same track".

    ``track_owner_id`` when present; otherwise the speaker label. Two segments
    from the same track are the same person and never "overlap" in the sense
    that matters here, even if their timings touch or nest.
    """
    owner = segment.get("track_owner_id")
    return str(owner) if owner else str(segment.get("speaker") or "")


def mark_overlapping(segments: list[dict]) -> set[int]:
    """Index set of *segments* that intersect a segment from a different track (#345).

    Each segment needs ``"start"``, ``"end"``, and either ``"track_owner_id"``
    or ``"speaker"``. Returned indices refer to *segments* as given.

    Order-independent on purpose. The sweep below needs start order to be able
    to stop early, so it sorts internally rather than trusting the caller: a
    caller that passed an unsorted list would otherwise get a confidently wrong
    answer — some overlaps silently unmarked — rather than a slow one.
    ``render_transcript_from_rows`` renders in stored ``seq`` order and
    deliberately does not re-derive the sort, so that precondition is exactly
    the kind that holds today and quietly stops holding later.

    Two people talking over each other is invisible in a transcript rendered as
    one line per utterance in start order: if A speaks for 25 seconds and B
    interjects partway through, A's whole line prints before B's, so a reader
    (human or model) sees B's interjection as following A's reaction to it
    rather than causing it. Flagging the overlap lets the renderer show both
    lines as a range instead of a single instant, without touching any line
    that does not need it.

    The inner loop breaks on the first segment that starts at or after the
    outer segment's end, since nothing later in start-sorted order can
    intersect it either — so this stays close to linear on real transcripts,
    where overlapping speech is the exception rather than the rule.
    """
    # A line somebody typed in Foundry (#1382) is an instant, not speech: it
    # neither overlaps what was being said nor makes it a range.
    order = sorted(
        (
            i
            for i, s in enumerate(segments)
            if not str(s.get("speaker") or "").startswith(play_evidence.TYPED_PREFIX)
        ),
        key=lambda i: segments[i]["start"],
    )
    overlapping: set[int] = set()
    for a, i in enumerate(order):
        end_i = segments[i]["end"]
        owner_i = _overlap_owner(segments[i])
        for j in order[a + 1 :]:
            if segments[j]["start"] >= end_i:
                break
            if _overlap_owner(segments[j]) != owner_i:
                overlapping.add(i)
                overlapping.add(j)
    return overlapping


def merge_attributed_transcript(all_segments: list[dict]) -> str:
    """Merge per-speaker segment lists into a single attributed transcript.

    Output format::

        [00:00:12] Alice: Hello everyone.
        [00:00:15] Bob: Good to see you all.

    A line that overlapped a line from a *different* track renders a range
    instead of a single stamp — ``[00:00:12-00:00:18] Alice: ...`` — so a reader
    does not mistake simultaneous speech for sequential speech (#345). Every
    other line is rendered exactly as before: a universal range on every line
    was rejected because the second stamp costs more tokens than compaction
    (#341) saves, so the cost is paid only where the information is.

    *all_segments* is a flat list of segment dicts, each with ``"start"``,
    ``"end"``, ``"text"``, and ``"speaker"`` keys, optionally
    ``"track_owner_id"``.

    The single-timestamp form — and the leading *start* of a range form — is
    load-bearing: beat evidence cites these stamps, and ``beat_service`` parses
    lines back out of it to verify a claimed actor actually spoke a cited line.
    Changing the format means changing that parser in lockstep.

    Returns an empty string if *all_segments* is empty.
    """
    if not all_segments:
        return ""

    ordered = order_segments(all_segments)
    overlapping = mark_overlapping(ordered)
    lines = [
        render_transcript_line(
            seg["start"],
            seg["speaker"],
            seg["text"],
            end=seg["end"] if i in overlapping else None,
        )
        for i, seg in enumerate(ordered)
    ]
    return "\n".join(lines)


def render_transcript_line(
    start: float, speaker: str, text: str, end: float | None = None
) -> str:
    """Render one transcript line.

    The single definition of the load-bearing line format. Everything that
    writes a transcript line goes through here, and everything that reads one
    back — ``beat_service`` verifying cited evidence, member erasure scrubbing a
    speaker — is matched against this shape, so the format lives in one place.

    *end*, when given, renders ``[start-end]`` instead of ``[start]`` — used
    only for a line that overlapped a line from a different track (#345). A
    reader must accept both forms; where a reader needs a single timestamp
    (an index key, a window label) it uses *start*.
    """
    stamp = _format_timestamp(start)
    if end is not None:
        stamp = f"{stamp}-{_format_timestamp(end)}"
    return f"[{stamp}] {speaker}: {text}"


def compact_transcript(transcript: str) -> str:
    """Merge consecutive lines from the same speaker into one (#341).

    ``[HH:MM:SS] Name: `` costs 10-14 tokens per line — about seven for the
    bracketed stamp, a few for the name, one newline — and a transcript runs to
    1,000-2,500 lines, in the place where prompt size decides whether a session
    has to be chunked at all.

    Speech clusters: a person says three or four things in a row far more often
    than they alternate. Merging those runs removes both the repeated stamp and
    the repeated name, and keeps the run's **first** timestamp — so every stamp
    in the output is still a real line start that beat evidence can cite.

    Measured across seven real production transcripts (672k chars): 24-30%
    fewer lines and **10.9%** fewer characters, ~1,900-5,100 tokens per session.
    Less than the ~35% the issue estimated — speech clusters, but not as heavily
    as that assumed. The run cap below costs about one point of that and is
    worth it.

    Deliberately *not* coarsening timestamps into per-block headers, which the
    issue also proposed. Under block stamps a citation can only say "somewhere
    in this 30 seconds", and a block holds several speakers — so "this actor
    spoke this line" degrades to "this actor spoke near this line", which is
    the exact verification #332-#334 exist to provide. Tokens are worth less
    than that.

    A run is closed after ``_COMPACT_MAX_RUN_SECONDS`` regardless of who is
    speaking. Without that, a GM monologue spanning five minutes collapses to a
    single line at one timestamp — every beat drawn from it then shares a start
    time, so ordering *within* the monologue is lost, and a beat's cited
    evidence can be minutes away from the moment it describes. Capping the span
    keeps the timestamp honest to within half a minute, which is finer than the
    ranges beats work in, while still catching the common case of someone
    saying three things a few seconds apart.

    A line carrying a ``[start-end]`` range (#345) merges the same way, keyed
    off its *start* for the run-window decision below. The merged line keeps a
    range too if any line in the run had one — ``[first_start-last_end]``,
    where ``last_end`` is the largest end seen among the run's ranged lines —
    and otherwise emits the single first stamp, unchanged.

    Lines that do not parse pass through untouched and break the run, so a
    hand-edited transcript is never mangled.
    """
    if not transcript:
        return ""

    out: list[str] = []
    run_speaker: str | None = None
    run_start_stamp: str | None = None
    run_start_seconds: int = 0
    run_end_stamp: str | None = None
    run_end_seconds: int | None = None
    run_texts: list[str] = []

    def _flush() -> None:
        if run_speaker is None or run_start_stamp is None:
            return
        stamp = (
            f"{run_start_stamp}-{run_end_stamp}"
            if run_end_stamp is not None
            else run_start_stamp
        )
        out.append(f"[{stamp}] {run_speaker}: {' '.join(run_texts)}".rstrip())

    for line in transcript.split("\n"):
        match = beat_service.LINE_RE.match(line.strip())
        if not match:
            _flush()
            run_speaker = run_start_stamp = run_end_stamp = None
            run_end_seconds = None
            run_texts = []
            out.append(line)
            continue

        stamp_field, speaker, text = (g.strip() for g in match.groups())
        start_stamp, _, end_stamp = stamp_field.partition("-")
        end_stamp = end_stamp or None
        start_seconds = beat_service.parse_timestamp(start_stamp) or 0
        end_seconds = beat_service.parse_timestamp(end_stamp) if end_stamp else None

        if (
            speaker == run_speaker
            and start_seconds - run_start_seconds <= _COMPACT_MAX_RUN_SECONDS
        ):
            if text:
                run_texts.append(text)
            if end_seconds is not None and (
                run_end_seconds is None or end_seconds > run_end_seconds
            ):
                run_end_seconds, run_end_stamp = end_seconds, end_stamp
            continue

        _flush()
        run_speaker, run_start_stamp, run_start_seconds = (
            speaker,
            start_stamp,
            start_seconds,
        )
        run_end_seconds, run_end_stamp = end_seconds, end_stamp
        run_texts = [text] if text else []
    _flush()

    return "\n".join(out)


def render_transcript_from_rows(rows) -> str:
    """Render persisted ``TranscriptSegment`` rows as a transcript.

    Rendered in stored ``seq`` order rather than re-deriving the sort, so the
    text stays a faithful view of the rows: if the ordering key ever changes,
    an existing session still renders the way it was written rather than
    silently re-shuffling under citations that already point at it.

    Overlap ranges are marked with the same rule :func:`merge_attributed_transcript`
    uses (:func:`mark_overlapping`), so a re-render from rows is identical to
    the original render — ``recording_tasks`` compares the two byte-for-byte to
    detect a hand-edited transcript, and that equality must hold for a freshly
    processed session.
    """
    ordered = sorted(rows, key=lambda r: r.seq)
    overlapping = mark_overlapping(
        [
            {
                "start": row.start_seconds,
                "end": row.end_seconds,
                "track_owner_id": row.track_owner_id,
                "speaker": row.speaker_label,
            }
            for row in ordered
        ]
    )
    return "\n".join(
        render_transcript_line(
            row.start_seconds,
            row.speaker_label,
            row.text,
            end=row.end_seconds if i in overlapping else None,
        )
        for i, row in enumerate(ordered)
    )


def _format_timestamp(seconds: float) -> str:
    """Format *seconds* as HH:MM:SS."""
    total = int(seconds)
    h, remainder = divmod(total, 3600)
    m, s = divmod(remainder, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"
