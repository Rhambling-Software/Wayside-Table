"""Scoring the ASR leg, and the harness's first precision metric.

Everything here takes the manifest (ground truth) plus what the pipeline
actually produced, and returns a small dataclass carrying the score *and* the
evidence for it. A bare number is not something anybody can act on when it
drops.

## The assertion this module deliberately does not make

"Every segment's ``speaker_label`` matches the identity for its
``track_owner_id``" is a **tautology**: ``transcribe_track`` sets both fields
from the same ``Track`` object, so it can only fail if ``resolve_speakers`` is
broken -- which ``seed_db.verify_labels`` checks directly, against real rows.
Written as an attribution test it would pass forever while proving nothing, and
that is the exact shape of test this project has been bitten by repeatedly.

What replaces it is the marker partition. Each speaker carries a private lexicon
of screened proper nouns; if the pipeline ever attributes one person's audio to
another, that person's markers appear under the wrong label. The
foreign-marker count is asserted **exactly zero** rather than against a
threshold, and the exactness is licensed by an asymmetry that the spike measured
rather than assumed: ASR error can *lose* a marker but cannot manufacture a
foreign one. Five of eight markers were mangled in the spike and not one landed
on another speaker's track.

## Exact versus band

Only two things here are exact, and both are exact for a reason:

* ``foreign_markers == 0`` -- see above. Confirmed a third time under
  vocabulary bias (#502), which is the strongest form of the test available:
  every speaker's markers were in *every* speaker's prompt, so the model was
  offered the chance to place a foreign one and still placed none. Nor did any
  marker appear more often than it was scripted, nor did any of 76 prompted
  names that are spoken nowhere in the scene reach a transcript.
* ``marker_sequence_ok`` -- the observed marker words per speaker must be a
  *subsequence* of the manifest's, because ASR can drop but cannot reorder.

Everything else is a band, and every band constant in this module is set from a
**measured** run recorded in ``calibration.json``. None of them was chosen in
advance. Inventing a ceiling before observing a distribution is the same trap
this harness exists to get out of, in a new costume.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field

from evals.synthetic_session import scene, text_norm

# -- Band constants, all set from a measured run ------------------------------
#
# See README.md -> "The measured run" for the numbers these came from, and
# ``calibration.json`` for the raw record. Widen one only with a new measurement
# in hand and the reason written down.

MARKER_POSITION_TOLERANCE_S = 15.0
"""How far from its scripted time a marker may appear and still count as being
in the right place. Whisper re-segments freely -- ten authored utterances became
eighteen segments in the spike -- and the VAD path pads every span by 300 ms and
cuts on 2 s silences, so a marker's containing segment can legitimately start
seconds early. Wide enough to absorb that; far too narrow to absorb an
``_offset_segments`` bug, which moves markers by minutes."""

ONSET_DRIFT_SEARCH_S = 6.0
"""How far before a scripted utterance to look for the segment that transcribes
it."""


@dataclass(frozen=True)
class Band:
    """A calibrated threshold, with where it came from written next to it."""

    name: str
    limit: float
    direction: str
    """``max`` -- the measurement must not exceed ``limit``.
    ``min`` -- it must not fall below."""

    measured: float
    """What the calibration run produced -- the *worse* of the two assemblies,
    so the headroom is visible rather than implied and is not flattered by
    averaging."""

    rationale: str

    def passes(self, value: float) -> bool:
        return value <= self.limit if self.direction == "max" else value >= self.limit

    @property
    def headroom(self) -> float:
        return abs(self.limit - self.measured)


CALIBRATION = "2026-09-04, large-v3-turbo on CUDA, scene halloway_reach v1"
"""Which run these came from. Every number below is from ``calibration.json``;
none was chosen in advance. Re-measure before widening one.

Specifically, from its ``legs`` -- the run with ``--vocabulary none``, which is
the pipeline as a self-hoster who has configured nothing gets it. That is not
an accident of when these were taken: a floor exists to fail when the pipeline
breaks, so it has to describe the pipeline as shipped and not the pipeline with
#355's vocabulary bias switched on. Turning bias on moves
``session_marker_detection`` from 64.8% to 88.9% (#502); recording such a run
into ``legs`` would re-derive every floor here from the best case. ``--record``
writes it to ``vocabulary_legs`` instead, keyed by mode. Re-confirmed identical
on 2026-09-05, the fourth run of this leg to reproduce it field for field.

Both of those percentages are ``ic_only`` figures over the 54-occurrence
denominator this module used before #506, and are left as measured rather than
restated -- see the ``session_marker_detection`` band below, and
``calibration.json``'s ``denominator_note``."""

BANDS: dict[str, Band] = {
    "session_wer": Band(
        name="session_wer",
        limit=0.08,
        direction="max",
        measured=0.0373,
        rationale=(
            "Measured 3.73% (full) and 3.32% (ic_only). Not an accuracy figure "
            "in any absolute sense -- TTS pronunciation is dictionary-correct, "
            "so this is a tripwire against previous runs of this fixture and "
            "never a quality bar. Roughly 2x headroom, because a model swap on "
            "the ASR server legitimately moves it. It is also the tripwire for "
            "prompt echo: a model reciting its initial_prompt inserts words by "
            "the dozen. Measured with vocabulary bias on, WER fell rather than "
            "rose (3.70% / 2.56%), so no allowance is made for it here."
        ),
    ),
    "speaker_wer": Band(
        name="speaker_wer",
        limit=0.12,
        direction="max",
        measured=0.0616,
        rationale=(
            "Worst track measured 6.16% (the quiet player, 32 kbps). The GM's "
            "64 kbps headset managed 2.13%, so bitrate and channel dominate the "
            "spread -- which is the point of varying them."
        ),
    ),
    "speaker_marker_detection": Band(
        name="speaker_marker_detection",
        limit=0.30,
        direction="min",
        measured=0.4167,
        rationale=(
            "The floor exists to fail when the marker assertion loses its "
            "teeth, and it must fail rather than skip. Worst speaker measured "
            "41.7% (ic_only); best 100%. The spread is wide because marker "
            "survival is a property of the *channel* as much as the word, and "
            "because screening in a carrier sentence over-predicts survival in "
            "a full session -- see README.md, 'What screening does not tell "
            "you'. With vocabulary bias on the worst speaker is 80.0%, which "
            "is a reason to keep the floor where it is rather than to raise "
            "it: the floor has to hold for the un-biased pipeline. "
            "DENOMINATOR NOTE (#506, v4.2.1): 41.7% is 5 of 12, counted before "
            "score_markers filtered occurrences to the scored assembly's own "
            "registers; Ilsa's ic_only denominator is now 11. Re-scoring the "
            "same run puts her between 4/11 and 5/11 (36.4-45.5%) -- the "
            "numerator is not re-derivable from the record -- and the floor "
            "holds at either end."
        ),
    ),
    "session_marker_detection": Band(
        name="session_marker_detection",
        limit=0.55,
        direction="min",
        measured=0.6481,
        rationale=(
            "72.2% (full) and 64.8% (ic_only) of scripted marker occurrences "
            "came back as whole words on the right track. With #355's "
            "vocabulary bias on, 96.3% and 88.9% -- the same audio, the same "
            "server, the 24 screened markers handed to the model as an "
            "initial_prompt (#502). The floor stays calibrated on the "
            "un-biased figure because a campaign with an empty wiki gets the "
            "un-biased pipeline. "
            "DENOMINATOR NOTE (#506, v4.2.1): every ic_only figure here is "
            "over 54 occurrences, four of which are only ever spoken in "
            "out-of-character lines that ic_only does not render -- so they "
            "were counted as markers the transcriber lost. score_markers now "
            "scores each assembly against its own script and ic_only's "
            "denominator is 50. The full figures are unchanged, because full "
            "keeps every register. Re-scoring the recorded control run puts "
            "ic_only between 31/50 and 35/50 (62.0-70.0%): the numerator is "
            "not re-derivable from calibration.json, which stores the counts "
            "and not the segments, and re-measuring needs the GPU box. The "
            "floor holds at either end, so it is left where the measurement "
            "put it."
        ),
    ),
    "onset_drift_median": Band(
        name="onset_drift_median",
        limit=0.50,
        direction="max",
        measured=0.070,
        rationale=(
            "68-70 ms. VAD padding plus Whisper opening a segment slightly "
            "early. The magnitude is the #320 signal: a mis-clocked track does "
            "not drift by a tenth of a second, it drifts by minutes."
        ),
    ),
    "onset_drift_p95": Band(
        name="onset_drift_p95",
        limit=5.0,
        direction="max",
        measured=2.107,
        rationale=(
            "2.11 s (full), 0.57 s (ic_only). The tail is Whisper merging a "
            "scripted utterance into a segment that began with the previous "
            "one -- 218 utterances became 367 segments, and the mapping is 1:N "
            "in both directions."
        ),
    ),
    "onset_unmatched": Band(
        name="onset_unmatched",
        limit=6,
        direction="max",
        measured=1,
        rationale=(
            "One utterance of 218 had no segment starting inside its window. "
            "Whisper re-segments, so a handful of utterances legitimately have "
            "no segment of their own. The headroom here is thinner than it "
            "looks under vocabulary bias: a prompt makes Whisper return fewer, "
            "longer segments (367 -> 303 on full), and this measured 4 rather "
            "than 1 (#502). Still inside, but that is the direction to watch."
        ),
    ),
    "vad_kept_ratio": Band(
        name="vad_kept_ratio",
        limit=0.15,
        direction="max",
        measured=0.0,
        rationale=(
            "Relative drift of a track's VAD kept seconds from the calibration "
            "run. Kept seconds are deterministic given the same audio and the "
            "same ffmpeg, so any movement at all means one of those changed. "
            "Banded rather than exact only because ffmpeg's silencedetect is "
            "the thing being trusted."
        ),
    ),
}

#: Asserted exactly, not banded. See the module docstring for why each of these
#: earns exactness rather than a threshold.
EXACT_ZERO = (
    "foreign_markers",
    "markers_out_of_position",
    "segments_before_late_join",
    "segments_in_scripted_silence",
    "label_mismatches",
)


# -- Markers ------------------------------------------------------------------


@dataclass(frozen=True)
class MarkerHit:
    speaker: str
    owner_id: str
    marker: str
    index: int
    expected_s: float
    found_s: float | None
    in_position: bool


@dataclass(frozen=True)
class ExcludedMarker:
    """A scripted marker occurrence the scored assembly does not contain (#506).

    Reported rather than dropped silently, because the denominator moving is
    the sort of change that otherwise looks like the metric improving.
    """

    speaker: str
    owner_id: str
    marker: str
    index: int
    register: str
    """Which register kept it out -- ``ooc`` or ``meta`` for ``ic_only``."""

    expected_s: float


@dataclass(frozen=True)
class MarkerReport:
    assembly: str
    hits: tuple[MarkerHit, ...]
    foreign: tuple[tuple[str, str, str], ...]
    """``(marker, owner_it_belongs_to, owner_it_appeared_on)``. Must be empty."""

    sequence_ok: dict[str, bool]
    detection_rate: dict[str, float]
    out_of_position: tuple[MarkerHit, ...]
    excluded: tuple[ExcludedMarker, ...] = ()
    """Occurrences the manifest scripts but this assembly's audio does not
    contain. Empty for ``full``, which keeps every register."""

    @property
    def total(self) -> int:
        return len(self.hits)

    @property
    def detected(self) -> int:
        return sum(1 for h in self.hits if h.found_s is not None)

    @property
    def session_detection_rate(self) -> float:
        return self.detected / self.total if self.total else 0.0


def _segments_by_owner(segments: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for seg in sorted(segments, key=lambda s: s["start"]):
        out.setdefault(str(seg.get("track_owner_id") or ""), []).append(seg)
    return out


def score_markers(manifest: dict, segments: list[dict], assembly: str) -> MarkerReport:
    """Did each speaker's private lexicon stay on that speaker's track, in order?

    Scored **against the assembly's own script** (#506). An assembly is a
    register filter -- ``ic_only`` renders the ``ic`` and ``proposed`` lines and
    drops the table talk -- so four of the manifest's 54 marker occurrences are
    in audio that assembly never contains. Counting them in its denominator
    reported them as markers the transcriber lost, which put a ceiling of 50/54
    on a metric read as a percentage of what was said -- and made the gap
    between the two assemblies look like a measurement of the transcriber when
    part of it was arithmetic. ``full`` keeps every register, so its
    denominator is unchanged at 54 and the calibrated figure it produced still
    means what it said.

    The excluded occurrences are returned rather than dropped, because a
    denominator that moves silently is indistinguishable from a metric that
    improved.

    Foreign markers are deliberately *not* filtered: that check reads the
    transcript, and a marker on a track whose audio never said it is a finding
    under either assembly. The order check's *expected* side is filtered along
    with everything else -- an ``ic_only`` track did not speak the table talk,
    so scoring its order against a script containing it would be scoring
    against audio nobody played.
    """
    keep = set(manifest["assemblies"][assembly]["registers"])
    owner_of_marker: dict[str, str] = {}
    lexicon: dict[str, tuple[str, ...]] = {}
    for speaker in manifest["speakers"]:
        lexicon[speaker["discord_user_id"]] = tuple(speaker["markers"])
        for marker in speaker["markers"]:
            owner_of_marker[marker.lower()] = speaker["discord_user_id"]

    by_owner = _segments_by_owner(segments)

    # -- Foreign markers. Every marker, checked against every *other* track.
    foreign: list[tuple[str, str, str]] = []
    for owner, segs in by_owner.items():
        text = text_norm.joined(s["text"] for s in segs)
        for marker, home in owner_of_marker.items():
            if home == owner:
                continue
            if text_norm.contains_word(text, marker):
                foreign.append((marker, home, owner))

    # -- Expected occurrences, matched to what the transcript actually said.
    #
    # Matching is **one occurrence to one transcript hit**, nearest pair first.
    # That one-to-one constraint is not fussiness: a speaker's lexicon cycles, so
    # the same marker word appears several times across the session, and a
    # nearest-match that let one surviving hit answer for every occurrence of
    # that word would report an occurrence the ASR lost as "detected, in the
    # wrong place" -- inventing a position failure out of a recognition failure
    # and quietly corrupting the one measurement that catches #320's shape.
    expected: dict[tuple[str, str], list[tuple[float, int, str]]] = {}
    expected_sequence: dict[str, list[str]] = {}
    excluded: list[ExcludedMarker] = []
    for u in sorted(manifest["utterances"], key=lambda u: u["start_s"]):
        owner = u["discord_user_id"]
        for marker, index in zip(u["markers"], u["marker_indices"]):
            if u["register"] not in keep:
                # Not a loss: this line is not in this assembly's audio, so
                # nothing could have transcribed it.
                excluded.append(
                    ExcludedMarker(
                        speaker=u["speaker"],
                        owner_id=owner,
                        marker=marker,
                        index=index,
                        register=u["register"],
                        expected_s=u["speech_start_s"],
                    )
                )
                continue
            expected_sequence.setdefault(owner, []).append(marker.lower())
            expected.setdefault((owner, marker.lower()), []).append(
                (u["speech_start_s"], index, u["speaker"])
            )

    hits: list[MarkerHit] = []
    for (owner, marker), occurrences in expected.items():
        found_at = [
            seg["start"]
            for seg in by_owner.get(owner, [])
            if text_norm.contains_word(seg["text"], marker)
        ]
        pairs = sorted(
            (
                (abs(when - at), i, j)
                for i, (when, _, _) in enumerate(occurrences)
                for j, at in enumerate(found_at)
            )
        )
        taken_occurrence: set[int] = set()
        taken_hit: set[int] = set()
        matched: dict[int, float] = {}
        for _distance, i, j in pairs:
            if i in taken_occurrence or j in taken_hit:
                continue
            taken_occurrence.add(i)
            taken_hit.add(j)
            matched[i] = found_at[j]
        for i, (when, index, speaker) in enumerate(occurrences):
            found = matched.get(i)
            hits.append(
                MarkerHit(
                    speaker=speaker,
                    owner_id=owner,
                    marker=marker,
                    index=index,
                    expected_s=when,
                    found_s=found,
                    in_position=(
                        found is not None
                        and abs(found - when) <= MARKER_POSITION_TOLERANCE_S
                    ),
                )
            )
    hits.sort(key=lambda h: (h.owner_id, h.index))

    # -- Order. ASR can drop a marker but cannot reorder one, so the observed
    # sequence of a speaker's own markers must be a subsequence of the scripted
    # one. A timestamp corruption that leaves attribution intact -- the #320
    # shape -- breaks this where an owner check cannot see it at all.
    sequence_ok: dict[str, bool] = {}
    for owner, segs in by_owner.items():
        mine = lexicon.get(owner, ())
        observed: list[str] = []
        for seg in segs:
            for token in text_norm.tokenise(seg["text"]):
                if token in {m.lower() for m in mine}:
                    observed.append(token)
        sequence_ok[owner] = _is_subsequence(observed, expected_sequence.get(owner, []))

    detection: dict[str, float] = {}
    for owner in {h.owner_id for h in hits}:
        mine = [h for h in hits if h.owner_id == owner]
        detection[owner] = sum(1 for h in mine if h.found_s is not None) / len(mine)

    return MarkerReport(
        assembly=assembly,
        hits=tuple(hits),
        foreign=tuple(sorted(foreign)),
        sequence_ok=sequence_ok,
        detection_rate=detection,
        out_of_position=tuple(
            h for h in hits if h.found_s is not None and not h.in_position
        ),
        excluded=tuple(excluded),
    )


def _is_subsequence(observed: list[str], expected: list[str]) -> bool:
    it = iter(expected)
    return all(any(e == o for e in it) for o in observed)


# -- Word error rate ----------------------------------------------------------


@dataclass(frozen=True)
class WerReport:
    per_speaker: dict[str, float]
    session: float
    words_per_speaker: dict[str, int]


def score_wer(manifest: dict, segments: list[dict], assembly: str) -> WerReport:
    """WER per track and for the session, over folded tokens.

    Computed over each track's *concatenated* text, never per segment: Whisper
    re-segments freely, so a per-segment alignment would be measuring its
    segmentation choices rather than its recognition.
    """
    keep = set(manifest["assemblies"][assembly]["registers"])
    by_owner = _segments_by_owner(segments)
    reference: dict[str, list[str]] = {}
    for u in sorted(manifest["utterances"], key=lambda u: u["start_s"]):
        if u["register"] not in keep:
            continue
        reference.setdefault(u["discord_user_id"], []).append(u["text"])

    per_speaker = {}
    words = {}
    for owner, texts in reference.items():
        ref = text_norm.joined(texts)
        hyp = text_norm.joined(s["text"] for s in by_owner.get(owner, []))
        per_speaker[owner] = text_norm.word_error_rate(ref, hyp)
        words[owner] = len(text_norm.tokenise(ref))

    session_ref = text_norm.joined(
        u["text"]
        for u in sorted(manifest["utterances"], key=lambda u: u["start_s"])
        if u["register"] in keep
    )
    session_hyp = text_norm.joined(
        s["text"] for s in sorted(segments, key=lambda s: s["start"])
    )
    return WerReport(
        per_speaker=per_speaker,
        session=text_norm.word_error_rate(session_ref, session_hyp),
        words_per_speaker=words,
    )


# -- Onset drift --------------------------------------------------------------


@dataclass(frozen=True)
class OnsetReport:
    drifts: tuple[float, ...]
    matched: int
    unmatched: int

    @property
    def median(self) -> float | None:
        return statistics.median(self.drifts) if self.drifts else None

    @property
    def p95(self) -> float | None:
        if not self.drifts:
            return None
        ordered = sorted(abs(d) for d in self.drifts)
        return ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))]


def score_onset_drift(
    manifest: dict, segments: list[dict], assembly: str
) -> OnsetReport:
    """Where the transcript put each utterance, against where it was placed.

    One authored utterance maps to *N* segments, not one, so this matches the
    first segment on the owner's track that starts inside the utterance's window
    (allowing for the VAD's 300 ms padding and Whisper's habit of opening a
    segment early). Magnitude is the #320 signal: a mis-clocked track does not
    drift by a second, it drifts by minutes.
    """
    keep = set(manifest["assemblies"][assembly]["registers"])
    by_owner = _segments_by_owner(segments)
    drifts: list[float] = []
    unmatched = 0
    for u in manifest["utterances"]:
        if u["register"] not in keep:
            continue
        window = (u["speech_start_s"] - ONSET_DRIFT_SEARCH_S, u["speech_end_s"])
        found = next(
            (
                s
                for s in by_owner.get(u["discord_user_id"], [])
                if window[0] <= s["start"] <= window[1]
            ),
            None,
        )
        if found is None:
            unmatched += 1
            continue
        drifts.append(found["start"] - u["speech_start_s"])
    return OnsetReport(drifts=tuple(drifts), matched=len(drifts), unmatched=unmatched)


# -- Structural checks --------------------------------------------------------


@dataclass(frozen=True)
class StructureReport:
    before_late_join: tuple[dict, ...]
    in_scripted_silence: tuple[dict, ...]
    labels: dict[str, str]
    label_mismatches: tuple[str, ...]


def score_structure(manifest: dict, segments: list[dict]) -> StructureReport:
    late = min(
        (u["start_s"] for u in manifest["utterances"] if u["speaker"] == "bryn"),
        default=0.0,
    )
    late_owner = next(
        s["discord_user_id"] for s in manifest["speakers"] if s["key"] == "bryn"
    )
    before = tuple(
        s
        for s in segments
        if str(s.get("track_owner_id")) == late_owner and s["start"] < late - 1.0
    )
    silences = manifest["scripted_silence_regions"]
    inside = tuple(
        s for s in segments for a, b in silences if s["start"] >= a and s["end"] <= b
    )
    expected = {
        s["discord_user_id"]: s["expected_label"]
        for s in manifest["speakers"]
        if s["has_track"]
    }
    got: dict[str, str] = {}
    for s in segments:
        got[str(s.get("track_owner_id"))] = str(s.get("speaker"))
    mismatches = tuple(
        f"{owner}: segments say {got[owner]!r}, manifest says {expected[owner]!r}"
        for owner in sorted(got)
        if owner in expected and got[owner] != expected[owner]
    )
    return StructureReport(
        before_late_join=before,
        in_scripted_silence=inside,
        labels=got,
        label_mismatches=mismatches,
    )


# -- Table talk: the harness's first precision metric --------------------------


@dataclass(frozen=True)
class ProbeResult:
    probe_id: str
    kind: str
    fired: bool
    """For a ``leak``/``forbidden`` probe, ``True`` means it leaked. For a
    ``required`` probe, ``True`` means it is present."""

    offset: int | None
    attributed: bool | None
    """For a ``required`` probe with actors: was an actor named in the same
    sentence as the first mention?"""

    evidence: str


@dataclass(frozen=True)
class TableTalkReport:
    results: tuple[ProbeResult, ...] = field(default_factory=tuple)

    def _of(self, kind: str) -> tuple[ProbeResult, ...]:
        return tuple(r for r in self.results if r.kind == kind)

    @property
    def leaked(self) -> tuple[ProbeResult, ...]:
        return tuple(r for r in self._of(scene.LEAK) if r.fired)

    @property
    def leakage_rate(self) -> float:
        probes = self._of(scene.LEAK)
        return len(self.leaked) / len(probes) if probes else 0.0

    @property
    def forbidden_reported(self) -> tuple[ProbeResult, ...]:
        return tuple(r for r in self._of(scene.FORBIDDEN) if r.fired)

    @property
    def required_missing(self) -> tuple[ProbeResult, ...]:
        return tuple(r for r in self._of(scene.REQUIRED) if not r.fired)

    @property
    def required_misattributed(self) -> tuple[ProbeResult, ...]:
        return tuple(
            r for r in self._of(scene.REQUIRED) if r.fired and r.attributed is False
        )

    @property
    def ic_coverage(self) -> float:
        probes = self._of(scene.REQUIRED)
        return sum(1 for r in probes if r.fired) / len(probes) if probes else 0.0


def _sentence_around(summary: str, offset: int) -> str:
    starts = [0]
    for i, ch in enumerate(summary):
        if ch in ".!?" and i + 1 < len(summary) and summary[i + 1].isspace():
            starts.append(i + 1)
    start = max(s for s in starts if s <= offset)
    end = next((s for s in starts if s > offset), len(summary))
    return summary[start:end].strip()


def _group_offset(summary_lower: str, group: tuple[str, ...]) -> int | None:
    offsets = [
        summary_lower.find(alt.lower())
        for alt in group
        if alt.strip() and summary_lower.find(alt.lower()) != -1
    ]
    return min(offsets) if offsets else None


def score_table_talk(summary: str, probes=None) -> TableTalkReport:
    """The precision metric ``scoring.py`` has never had.

    Coverage, attribution, chronology and beat validation are all recall or
    correctness measures, so nothing in the harness could penalise a summary for
    containing something it should not. That is exactly what a table-talk filter
    has to be judged on, and three prompts in the codebase already claim to do
    it (``beat_service.py``, ``speaker_service.py``, and the lore prompt in
    ``audio_service.py``) without a single test between them.

    Matching is the same shape as ``scoring.py``'s ``mentions``: every group
    must have one alternative present. Case-insensitive substring within a
    group, deliberately -- these are phrases, not markers, and a summary is
    free to inflect them.
    """
    probes = probes if probes is not None else scene.PROBES
    lower = summary.lower()
    results: list[ProbeResult] = []
    for probe in probes:
        offsets = [_group_offset(lower, group) for group in probe.phrases]
        present = all(o is not None for o in offsets)
        first = min((o for o in offsets if o is not None), default=None)
        attributed: bool | None = None
        evidence = ""
        if present and first is not None:
            evidence = _sentence_around(summary, first)
            if probe.actors:
                attributed = any(a.lower() in evidence.lower() for a in probe.actors)
        results.append(
            ProbeResult(
                probe_id=probe.id,
                kind=probe.kind,
                fired=present,
                offset=first,
                attributed=attributed,
                evidence=evidence,
            )
        )
    return TableTalkReport(results=tuple(results))


# -- One place that runs them all ---------------------------------------------


@dataclass(frozen=True)
class AsrLegScore:
    assembly: str
    markers: MarkerReport
    wer: WerReport
    onset: OnsetReport
    structure: StructureReport
    segments: int

    def as_dict(self) -> dict:
        return {
            "assembly": self.assembly,
            "segments": self.segments,
            "markers": {
                # The denominator, and what it leaves out. Both recorded
                # because ``total`` is assembly-dependent from #506 onward and a
                # reader comparing this record with a pre-#506 one needs to see
                # why 54 became 50 rather than infer it from a rate that moved.
                "total": self.markers.total,
                "detected": self.markers.detected,
                "excluded": [
                    {
                        "speaker": e.speaker,
                        "marker": e.marker,
                        "index": e.index,
                        "register": e.register,
                    }
                    for e in self.markers.excluded
                ],
                "session_detection_rate": round(self.markers.session_detection_rate, 4),
                "detection_rate_by_owner": {
                    k: round(v, 4)
                    for k, v in sorted(self.markers.detection_rate.items())
                },
                "foreign": [list(f) for f in self.markers.foreign],
                "sequence_ok": self.markers.sequence_ok,
                "out_of_position": len(self.markers.out_of_position),
            },
            "wer": {
                "session": round(self.wer.session, 4),
                "by_owner": {
                    k: round(v, 4) for k, v in sorted(self.wer.per_speaker.items())
                },
            },
            "onset_drift": {
                "median": (
                    round(self.onset.median, 3)
                    if self.onset.median is not None
                    else None
                ),
                "p95_abs": (
                    round(self.onset.p95, 3) if self.onset.p95 is not None else None
                ),
                "matched": self.onset.matched,
                "unmatched": self.onset.unmatched,
            },
            "structure": {
                "segments_before_late_join": len(self.structure.before_late_join),
                "segments_in_scripted_silence": len(self.structure.in_scripted_silence),
                "label_mismatches": list(self.structure.label_mismatches),
            },
        }


def score_asr_leg(manifest: dict, segments: list[dict], assembly: str) -> AsrLegScore:
    return AsrLegScore(
        assembly=assembly,
        markers=score_markers(manifest, segments, assembly),
        wer=score_wer(manifest, segments, assembly),
        onset=score_onset_drift(manifest, segments, assembly),
        structure=score_structure(manifest, segments),
        segments=len(segments),
    )


def check(
    score: AsrLegScore, kept_seconds: dict[str, float] | None = None
) -> list[str]:
    """Every assertion, exact and banded, in one place.

    Returns the failures rather than raising, and each message says which kind
    of assertion it was. Two failure messages matter more than they look --
    *"attribution is wrong"* and *"this assertion has lost its teeth"* -- and a
    check that stops at the first one cannot tell you which you have.
    """
    problems: list[str] = []

    # -- Exact. None of these is a threshold, and none should become one.
    for marker, home, on in score.markers.foreign:
        problems.append(
            f"EXACT foreign marker: {marker!r} belongs to {home} but appeared "
            f"on {on}'s track. ASR error can lose a marker; it cannot "
            "manufacture a foreign one, so this is misattribution."
        )
    for hit in score.markers.out_of_position:
        problems.append(
            f"EXACT position: {hit.marker!r} (#{hit.index}, {hit.speaker}) was "
            f"scripted at {hit.expected_s:.1f}s and transcribed at "
            f"{hit.found_s:.1f}s. Right owner, wrong time -- the #320 shape, "
            "which an owner check cannot see."
        )
    for owner, ok in sorted(score.markers.sequence_ok.items()):
        if not ok:
            problems.append(
                f"EXACT order: {owner}'s markers are not a subsequence of the "
                "script. ASR can drop a marker but cannot reorder one."
            )
    for count, label in (
        (len(score.structure.before_late_join), "before the late joiner entered"),
        (len(score.structure.in_scripted_silence), "inside a scripted silence"),
    ):
        if count:
            problems.append(f"EXACT: {count} segment(s) {label}")
    for mismatch in score.structure.label_mismatches:
        problems.append(f"EXACT label: {mismatch}")

    # -- Banded. Every limit below is from a measured run; see BANDS.
    def band(name: str, value: float, subject: str = "") -> None:
        b = BANDS[name]
        if not b.passes(value):
            problems.append(
                f"BAND {name}{' ' + subject if subject else ''}: {value:.4g} "
                f"{'>' if b.direction == 'max' else '<'} {b.limit:.4g} "
                f"(calibration measured {b.measured:.4g} on {CALIBRATION})"
            )

    band("session_wer", score.wer.session)
    for owner, value in sorted(score.wer.per_speaker.items()):
        band("speaker_wer", value, owner)
    band("session_marker_detection", score.markers.session_detection_rate)
    for owner, value in sorted(score.markers.detection_rate.items()):
        band("speaker_marker_detection", value, owner)
    if score.onset.median is not None:
        band("onset_drift_median", abs(score.onset.median))
    if score.onset.p95 is not None:
        band("onset_drift_p95", score.onset.p95)
    band("onset_unmatched", score.onset.unmatched)

    if kept_seconds:
        reference = _calibrated_kept(score.assembly)
        for owner, value in sorted(kept_seconds.items()):
            want = reference.get(owner)
            if want:
                band("vad_kept_ratio", abs(value - want) / want, owner)

    return problems


def _calibrated_kept(assembly: str) -> dict[str, float]:
    """The VAD kept seconds the calibration run measured, if it was recorded."""
    import json

    from evals.synthetic_session import paths

    if not paths.CALIBRATION_PATH.exists():
        return {}
    payload = json.loads(paths.CALIBRATION_PATH.read_text(encoding="utf-8"))
    for leg in payload.get("legs", []):
        if leg.get("assembly") == assembly:
            return {
                k: float(v) for k, v in leg.get("kept_seconds_by_owner", {}).items()
            }
    return {}
