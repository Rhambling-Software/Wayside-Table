"""The ASR provider contract (#350).

Wayside Table spoke one bespoke dialect to one out-of-repo WhisperX server whose
behaviour it could not verify. This module replaces that with a narrow contract
several providers can satisfy.

## The three properties that matter

**Association is by id, never by ordering.** Every job carries a caller-supplied
``track_id`` and returns it untouched. Nothing downstream may zip a request list
against a response list — that is the shape of bug #342 fixed, and the contract
is built so it cannot come back.

**A provider has no say in who was speaking.** A transcription of a Discord
track carries no speaker: Wayside Table knows speaker identity from Discord track
ownership, which is a genuine structural advantage over diarization, since
overlapping speech arrives already separated onto clean per-speaker tracks. An
adapter that wanted to relabel a track has no channel through which to do it:
``speaker`` is ``None`` on every word and segment unless the caller asked for
diarization.

**The one exception is a room recording (#1541).** One microphone, no tracks:
the caller passes ``diarize=True`` to the bundled server, which then separates
the voices itself, and ``Word.speaker`` / ``Segment.speaker`` /
``TranscriptionResult.speakers`` are filled. Without ``diarize`` they stay empty
however many speakers the server sends.

**Words are the normalisation target.** Word-level timestamps are the only
representation that serves segment rendering, beat evidence citations, and any
future interjection-level interleaving without a second round trip. Segments are
*derived* from words, never trusted alongside them.

## Word timestamps the bundled server may or may not produce

A provider **declares** ``word_timestamps``; one that lacks them gets its words
interpolated across each segment by :func:`segments_to_words`, every word marked
``interpolated=True``, and the result marked degraded.

That keeps the normalisation honest: every consumer reads words and none of them
branches on provider, but nothing claims a precision that was not measured. #358
surfaces the gap to the user.

The bundled server used to be segment-only, so the declaration was a constant.
#352 gave it VAD cutting and forced alignment behind an ``api_version: 2``
``/health``, and a self-hoster upgrades their images when they choose — so the
same adapter now faces both servers and the declaration has to be **discovered**
rather than asserted. See :func:`probe_local_whisper_capabilities`.

Discovery is pessimistic when it fails or finds a v1 server: no word timestamps
*and no vocabulary*. A v1 server accepts ``initial_prompt`` and ignores it, so
declaring the capability would be a lie that costs a wiki query per session and
hides the reason the names keep coming back wrong. Declared honestly, #355 skips
the query and #358 tells the operator to update the server.

## Chunking belongs to the caller

Providers declare their limits — ``max_audio_seconds``, ``max_bytes`` — and the
caller owns cut-and-remap. ``compute_speech_spans`` /
``_transcribe_span_resiliently`` in ``audio_service`` already work this way and
are the model; an adapter that reimplemented chunking internally would produce
timestamps in its own private frame, which is the #320 failure all over again.

The other half of that bargain is :func:`enforce_input_limits`: an adapter that
declares a limit must *hold* the caller to it, refusing oversized input before
any request. A declared limit nobody checks is worse than no limit at all,
because the caller believes it is being protected. #359's suite asserts it.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import logging
import re
import time
import wave
from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import Path
from typing import Protocol, runtime_checkable


import httpx

from app import ai_gate
from app.services.guarded_http import AddressRefused, ai_client
from app.providers.errors import (
    ProviderError,
    ProviderInputTooLargeError,
    ProviderRateLimitError,
)

log = logging.getLogger(__name__)

# 10 minutes — matches ``audio_service._TRANSCRIBE_TIMEOUT``; large tracks take
# a while and a self-hosted CPU box takes considerably longer.
#
# The GPU-profile baseline only. "Considerably longer" used to be a comment
# rather than a behaviour: the same ten minutes applied whether Whisper ran on
# a 3090 or on four CPU cores, where a forty-minute track does not finish in
# ten minutes and never could. :func:`_transcribe_timeout` resolves the real
# figure per request from ``QB_ASR_TIMEOUT_SECONDS`` / ``QB_AI_PROFILE`` (#353).
_TRANSCRIBE_TIMEOUT = 600.0

# How long each try at ``GET /health`` waits. It answers from memory, so five
# seconds is plenty, except for a server that has sat idle until its memory was
# swapped to disk: its first answer can take longer, and the next is quick. So
# a timeout is tried once more; a refused connection is not.
_HEALTH_TIMEOUTS = (5.0, 10.0)

# The least a diarized request may wait (#1541): a 3-hour file takes about ten
# minutes on the bundled server, and the ordinary per-track deadline is set for
# short tracks.
_DIARIZE_TIMEOUT = 3600.0

# How long a probe's answer is trusted. Long enough that a session's hundreds of
# VAD spans cost one ``/health`` between them; short enough that an operator who
# upgrades the bundled server mid-evening sees the new capabilities on the next
# session rather than after a worker restart. A transcription failure also
# invalidates it, which covers the case that actually matters — the server was
# replaced and the request that noticed is the one that failed.
_CAPABILITY_TTL_SECONDS = 600.0

# How long "it did not answer" is trusted: enough for a session's clips to share
# it, and gone by the time anybody tries again.
_NO_ANSWER_TTL_SECONDS = 30.0

#: What a room recording's GMs read when the server stays silent.
NO_ANSWER = (
    "The transcription server didn't answer. The recording is safe. Try again in a "
    "few minutes."
)

# The API version that carries word timings and honours ``initial_prompt``. A
# server reporting no ``api_version`` at all is v1 by definition (#352).
WORD_ALIGNED_API_VERSION = 2


def _transcribe_timeout() -> float:
    """The ASR deadline for this deployment, resolved at request time.

    Imported inside the function on purpose. This package's contract is that a
    provider can be constructed and reasoned about with no settings, no
    database and no event loop; importing ``app.config`` at module scope would
    make merely importing an adapter require a valid environment.
    """
    from app.config import ai_timeouts

    return ai_timeouts().asr_seconds


# Degradation codes carried on a result. Strings rather than an enum because
# they travel to the front end (#358) and into stored provenance, where a new
# code must not break an old reader.
DEGRADED_INTERPOLATED_WORDS = "word_timestamps_interpolated"
DEGRADED_NO_CONFIDENCE = "no_word_confidence"

# Gap above which consecutive words start a new derived segment. Chosen to sit
# below the 2 s fold used by ``compute_speech_spans`` so segmentation is finer
# than VAD spans rather than fighting them.
_SEGMENT_GAP_SECONDS = 0.8

_WORD_SPLIT_RE = re.compile(r"\S+")


class VocabularyStyle(Enum):
    """How a provider accepts vocabulary bias, if at all (#355).

    The same list of campaign proper nouns maps to a different request field per
    provider; the caller assembles the list once and the adapter spells it.

    :attr:`INITIAL_PROMPT` and :attr:`HOTWORDS` are both offered by the bundled
    server and are *alternatives*, not layers: they occupy the same slot in
    Whisper's prompt, and a request carrying both is served as though only the
    initial prompt were there. Which one a deployment uses is the #577 switch —
    see :func:`configured_vocabulary_style`.
    """

    NONE = "none"
    KEYTERMS = "keyterms"
    INITIAL_PROMPT = "initial_prompt"
    HOTWORDS = "hotwords"


@dataclass(frozen=True)
class Word:
    """One word with its span, in seconds, absolute within its track.

    ``interpolated`` is True when the span was derived from a segment rather
    than measured by the provider. Anything presenting a timestamp to a user, or
    citing one as evidence, must check it.
    """

    text: str
    start: float
    end: float
    confidence: float | None = None
    interpolated: bool = False
    #: The server's speaker for this word, **only** on a diarized request
    #: (#1541). ``None`` everywhere else: a Discord track's identity comes from
    #: the ``Track`` that was submitted (#342), never from the server.
    speaker: str | None = None


@dataclass(frozen=True)
class Segment:
    """A run of words. Derived from :attr:`TranscriptionResult.words`.

    Carries no speaker unless the request asked for diarization (#1541); see
    the module docstring and :attr:`Word.speaker`.
    """

    start: float
    end: float
    text: str
    words: tuple[Word, ...] = ()
    speaker: str | None = None


@dataclass(frozen=True)
class TranscriptionResult:
    """One track's transcription, normalised.

    There is deliberately no speaker field. The caller stamps identity from the
    ``Track`` it submitted, keyed by :attr:`track_id`.
    """

    track_id: str
    words: tuple[Word, ...]
    segments: tuple[Segment, ...]
    language: str | None = None
    degraded: tuple[str, ...] = ()
    #: The server's per-speaker statistics for a diarized request (#1541):
    #: ``({"speaker", "seconds", "turns", "spread"}, ...)``. Empty otherwise.
    speakers: tuple[dict, ...] = ()

    @property
    def text(self) -> str:
        """The whole track as plain text."""
        return " ".join(seg.text for seg in self.segments).strip()


@dataclass(frozen=True)
class AsrCapabilities:
    """What a provider can do, declared rather than assumed.

    Read by the caller to decide chunking (#350), by the Celery layer to cap
    concurrency (#356), and by the admin UI to explain gaps in plain language
    instead of degrading silently (#358).
    """

    name: str
    word_timestamps: bool
    #: What the endpoint says it is *serving*, when it says at all (#508).
    #:
    #: Not a capability but an identity, and here because this is the only
    #: object that carries what discovery learned. The bundled server picks its
    #: model at startup and reports it in ``/health``; nothing else in the
    #: system can name it, and a usage row that cannot say which model
    #: transcribed a session cannot answer "did the quality change because the
    #: box was moved to a smaller model". ``None`` for an adapter whose model
    #: is a *request* parameter rather than a property of the endpoint — the
    #: OpenAI-compatible one resolves that through ``resolve_model()``.
    model: str | None = None
    vocabulary: VocabularyStyle = VocabularyStyle.NONE
    max_vocabulary_terms: int | None = None
    max_audio_seconds: float | None = None
    max_bytes: int | None = None
    #: How many transcriptions this provider will genuinely serve at once
    #: (#356). ``None`` means "no cap of our own": a managed provider polices
    #: itself with a published rate limit, so the right response to overload is
    #: to back off on a 429 rather than to queue here. A self-hosted number is
    #: a real one and gets declared. ``QB_ASR_CONCURRENCY_LIMIT`` overrides it.
    concurrency_limit: int | None = None
    #: True when completion is genuinely asynchronous. A synchronous provider
    #: still implements submit/poll — it simply resolves on submit — so no
    #: caller needs two code paths.
    async_completion: bool = False
    #: True when the provider enforces its own rate limit and says so — HTTP
    #: 429 with a ``Retry-After`` this adapter carries through as
    #: :class:`~app.providers.errors.ProviderRateLimitError`.
    #:
    #: This is what makes ``concurrency_limit=None`` an honest declaration
    #: rather than an omission. A self-hosted server has a small fixed number
    #: of slots, no way to tell a caller it is full, and nothing but a queue
    #: behind it — so an adapter for one must name a number, or an unbounded
    #: caller takes the box down with its own session. A managed API knows the
    #: caller's real quota, which varies by account tier and by model and
    #: cannot be guessed from in here, and would rather have the parallelism
    #: than a number somebody invented. #356's scheduler is the consumer: it
    #: pre-throttles on the first kind and reacts to 429 on the second.
    enforces_own_rate_limit: bool = False
    #: True when the server separates voices on request (``diarize=true``,
    #: ``/health`` ``capabilities.diarization``, ASR API v3; #1541).
    diarization: bool = False
    #: True when a track's speech is best sent as one file and not clip by clip:
    #: each request here has its own upload and wait (#1150).
    joins_clips: bool = False
    #: False when the server was asked and did not answer, so the rest is the
    #: careful guess and not what the server said. A caller that would fail
    #: over a missing capability waits instead.
    answered: bool = True

    @property
    def needs_chunking(self) -> bool:
        """True when the caller must cut input to satisfy a declared limit."""
        return self.max_audio_seconds is not None or self.max_bytes is not None


@dataclass
class AsrJob:
    """A submitted job. Opaque to callers apart from :attr:`track_id`.

    ``result`` is populated on submit by synchronous providers and by
    :meth:`AsrProvider.poll` by asynchronous ones. ``handle`` is whatever the
    provider needs to find the job again — an id, a URL — and nothing outside
    the adapter interprets it.
    """

    track_id: str
    provider: str
    handle: str | None = None
    result: TranscriptionResult | None = None
    metadata: dict = field(default_factory=dict)


@runtime_checkable
class AsrProvider(Protocol):
    """Submit one job per track; poll it to completion.

    An adapter satisfying this is what #359's conformance suite tests, and what
    a new provider has to implement — nothing more.
    """

    capabilities: AsrCapabilities

    async def submit(
        self,
        *,
        track_id: str,
        audio_path: Path,
        language: str | None = None,
        vocabulary: tuple[str, ...] = (),
    ) -> AsrJob:
        """Submit *audio_path* for transcription under *track_id*."""
        ...

    async def poll(self, job: AsrJob) -> TranscriptionResult | None:
        """Return the result, or None while the job is still running."""
        ...


def words_to_segments(
    words: tuple[Word, ...] | list[Word],
    *,
    max_gap: float = _SEGMENT_GAP_SECONDS,
) -> tuple[Segment, ...]:
    """Group *words* into segments, splitting on silences longer than *max_gap*
    and where the speaker changes, for a request that asked who spoke (#1541).

    Used for providers that return words natively: segments are derived here so
    that a provider's own segmentation can never disagree with its words.
    """
    if not words:
        return ()
    runs: list[list[Word]] = [[words[0]]]
    for word in words[1:]:
        last = runs[-1][-1]
        if word.start - last.end > max_gap or word.speaker != last.speaker:
            runs.append([word])
        else:
            runs[-1].append(word)
    return tuple(
        Segment(
            start=run[0].start,
            end=run[-1].end,
            text=" ".join(w.text for w in run),
            words=tuple(run),
            speaker=run[0].speaker,
        )
        for run in runs
    )


def segments_to_words(
    segments: list[dict],
) -> tuple[tuple[Word, ...], tuple[Segment, ...]]:
    """Interpolate word spans across segment-only results.

    Duration is allocated in proportion to each word's character length, which
    tracks speech duration considerably better than splitting evenly — "a" and
    "extraordinarily" do not take the same time to say.

    Every word is marked ``interpolated=True``. The original segment boundaries
    are kept rather than re-derived, because they *were* measured; only the
    within-segment positions are invented.
    """
    out_words: list[Word] = []
    out_segments: list[Segment] = []

    for seg in segments:
        text = (seg.get("text") or "").strip()
        if not text:
            continue
        start = float(seg["start"])
        end = float(seg["end"])
        tokens = _WORD_SPLIT_RE.findall(text)
        if not tokens:
            continue

        span = max(end - start, 0.0)
        weights = [len(tok) for tok in tokens]
        total = sum(weights) or len(tokens)

        seg_words: list[Word] = []
        cursor = start
        for tok, weight in zip(tokens, weights):
            share = span * (weight / total)
            word_end = min(cursor + share, end)
            seg_words.append(
                Word(
                    text=tok,
                    start=cursor,
                    end=word_end,
                    confidence=None,
                    interpolated=True,
                )
            )
            cursor = word_end

        # Float division leaves the last word fractionally short of the segment
        # end; pin it so a citation's end timestamp matches the segment's.
        if seg_words:
            last = seg_words[-1]
            seg_words[-1] = Word(
                text=last.text,
                start=last.start,
                end=end,
                confidence=last.confidence,
                interpolated=True,
            )

        out_words.extend(seg_words)
        out_segments.append(
            Segment(start=start, end=end, text=text, words=tuple(seg_words))
        )

    return tuple(out_words), tuple(out_segments)


def _word_timing(raw: dict) -> tuple[float, float, float | None] | None:
    """``(start, end, confidence)`` for one v2 word, or ``None`` if unaligned.

    WhisperX writes ``null`` into a word's ``start``, ``end`` and ``score`` when
    forced alignment could not place it — a number spoken over laughter, a token
    the alignment model has no phonemes for. ``None`` here means exactly that
    and nothing else; a word with a start and no end is treated the same way,
    because half a span is not a measurement.
    """
    try:
        start = raw["start"]
        end = raw["end"]
    except (KeyError, TypeError):
        return None
    if start is None or end is None:
        return None
    try:
        start = float(start)
        end = float(end)
    except (TypeError, ValueError):
        return None
    score = raw.get("score")
    try:
        confidence = float(score) if score is not None else None
    except (TypeError, ValueError):
        confidence = None
    return start, max(end, start), confidence


def _interpolate_span(
    tokens: list[str],
    start: float,
    end: float,
    floor: float,
) -> list[Word]:
    """Spread *tokens* across ``[start, end]`` by character length.

    The same allocation :func:`segments_to_words` uses, factored out because
    #352 needs it at two scales: a whole segment whose alignment failed, and the
    run of unaligned words *between* two aligned neighbours.

    *floor* is the end of the last word emitted anywhere so far. Invented spans
    are clamped to it so that filling a gap can never place a word before a word
    that was actually measured — the one ordering guarantee every consumer
    indexes on.
    """
    lo = max(float(start), float(floor))
    hi = max(float(end), lo)
    span = hi - lo

    weights = [max(len(token), 1) for token in tokens]
    total = sum(weights) or len(tokens) or 1

    out: list[Word] = []
    cursor = lo
    for token, weight in zip(tokens, weights):
        word_end = min(cursor + span * (weight / total), hi)
        out.append(
            Word(
                text=token,
                start=cursor,
                end=word_end,
                confidence=None,
                interpolated=True,
            )
        )
        cursor = word_end

    # Float division leaves the last word fractionally short of the span end;
    # pin it so it meets its neighbour — or the segment end — exactly.
    if out:
        last = out[-1]
        out[-1] = Word(
            text=last.text,
            start=last.start,
            end=hi,
            confidence=None,
            interpolated=True,
        )
    return out


def parse_aligned_segments(
    segments: list[dict],
    *,
    diarize: bool = False,
) -> tuple[tuple[Word, ...], tuple[Segment, ...]]:
    """Read the #352 server's per-word spans, interpolating only what it could not.

    The v2 body carries ``words`` on each segment. Three shapes arrive and each
    gets a different, honest answer:

    * **an aligned word** — ``start``, ``end`` and ``score`` are numbers — is
      taken as measured: ``interpolated=False``, confidence carried through.
    * **a word alignment failed on** has ``null`` timings. It is placed
      proportionally within the gap between its aligned neighbours (or the
      segment bounds, at either end of the segment) and marked
      ``interpolated=True``. Its neighbours are *not* touched: one word nobody
      could place must not downgrade the twenty around it.
    * **a segment whose alignment failed entirely** carries ``"words": []``, and
      falls back to the whole-segment interpolation the pre-#352 server always
      got.

    Segment bounds are the server's, widened if a measured word falls outside
    them. Widening rather than clamping because the words are the measurement
    and the segment is a summary of them — trimming a word to fit its own
    segment would discard the more precise of the two numbers.

    Segments are *not* re-derived from the words here, unlike
    :func:`words_to_segments`. The server's segmentation is what the transcript
    renders as lines and what beat evidence cites; regrouping it on a silence
    threshold would reshape every transcript for a gain nothing asked for.
    """
    out_words: list[Word] = []
    out_segments: list[Segment] = []
    last_end = 0.0

    for seg in segments:
        text = (seg.get("text") or "").strip()
        if not text:
            continue
        seg_start = float(seg["start"])
        seg_end = float(seg["end"])

        raw_words = seg.get("words")
        entries: list[tuple[str, dict]] = []
        if isinstance(raw_words, list):
            for raw in raw_words:
                if not isinstance(raw, dict):
                    continue
                token = str(raw.get("word") or "").strip()
                if token:
                    entries.append((token, raw))

        timings = [_word_timing(raw) for _, raw in entries]
        seg_words: list[Word] = []

        if not entries or not any(t is not None for t in timings):
            # Nothing measured in this segment. Use the server's own tokens when
            # it sent any — its tokenisation is better than re-splitting the
            # rendered text — and the text itself when it sent none.
            tokens = [token for token, _ in entries] or _WORD_SPLIT_RE.findall(text)
            seg_words = _interpolate_span(tokens, seg_start, seg_end, last_end)
        else:
            pending: list[str] = []
            for (token, _), timing in zip(entries, timings):
                if timing is None:
                    pending.append(token)
                    continue
                start, end, confidence = timing
                if pending:
                    lo = seg_words[-1].end if seg_words else seg_start
                    filled = _interpolate_span(pending, lo, start, last_end)
                    seg_words.extend(filled)
                    if filled:
                        last_end = filled[-1].end
                    pending = []
                seg_words.append(
                    Word(
                        text=token,
                        start=start,
                        end=end,
                        confidence=confidence,
                        interpolated=False,
                    )
                )
                last_end = max(last_end, end)
            if pending:
                lo = seg_words[-1].end if seg_words else seg_start
                seg_words.extend(_interpolate_span(pending, lo, seg_end, last_end))

        if not seg_words:
            continue
        last_end = max(last_end, seg_words[-1].end)

        seg_speaker: str | None = None
        if diarize:
            # Only a diarized request carries speakers (#1541). Each word takes
            # its own where the counts line up, else the segment's.
            seg_speaker = str(seg["speaker"]) if seg.get("speaker") else None
            if len(entries) == len(seg_words):
                seg_words = [
                    dataclasses.replace(
                        w,
                        speaker=str(raw["speaker"])
                        if raw.get("speaker")
                        else seg_speaker,
                    )
                    for w, (_, raw) in zip(seg_words, entries)
                ]
            else:
                seg_words = [
                    dataclasses.replace(w, speaker=seg_speaker) for w in seg_words
                ]

        out_words.extend(seg_words)
        out_segments.append(
            Segment(
                start=min(seg_start, seg_words[0].start),
                end=max(seg_end, seg_words[-1].end),
                text=text,
                words=tuple(seg_words),
                speaker=seg_speaker,
            )
        )

    return tuple(out_words), tuple(out_segments)


def _parse_speakers(raw: object) -> tuple[dict, ...]:
    """The server's ``speakers`` list, kept to the fields Wayside Table reads."""
    out: list[dict] = []
    if not isinstance(raw, list):
        return ()
    for item in raw:
        if not isinstance(item, dict) or not item.get("speaker"):
            continue

        def _num(key: str, item: dict = item) -> float | None:
            try:
                return float(item[key])
            except (KeyError, TypeError, ValueError):
                return None

        out.append(
            {
                "speaker": str(item["speaker"]),
                "seconds": _num("seconds") or 0.0,
                "turns": int(_num("turns") or 0),
                "spread": _num("spread"),
            }
        )
    return tuple(out)


def degradation_codes(words: tuple[Word, ...] | list[Word]) -> tuple[str, ...]:
    """What a result has to admit about *words*, read off the words themselves.

    Not off the provider's declaration. ``word_timestamps=True`` is a forecast
    about an endpoint; this is a fact about one track, and on a forced-alignment
    server the two genuinely differ — most sessions have a handful of words no
    aligner could place, and the result should say so without the *endpoint*
    being reported as incapable (#358 draws exactly that line).
    """
    if not words:
        # Silence. There is no timing to have got wrong, and claiming a
        # degradation over an empty transcript would put a badge on the one
        # result that is unambiguously fine.
        return ()
    codes: list[str] = []
    if any(word.interpolated for word in words):
        codes.append(DEGRADED_INTERPOLATED_WORDS)
    if not any(word.confidence is not None for word in words):
        codes.append(DEGRADED_NO_CONFIDENCE)
    return tuple(codes)


def retry_after_seconds(header_value: str | None) -> float | None:
    """Parse a ``Retry-After`` header, tolerating anything that is not seconds.

    The HTTP-date form is legal and some providers send it; it is not parsed.
    The number is the countdown before the task is queued again. Unparseable
    means ``None``, which is honestly "the provider gave no usable advice".
    """
    if not header_value:
        return None
    try:
        return float(header_value)
    except (TypeError, ValueError):
        return None


def audio_duration_seconds(path: Path) -> float | None:
    """Duration of a WAV file in seconds, or ``None`` when it cannot be read.

    ``None`` means *unknown* and must never be treated as zero. The pipeline
    writes 16 kHz mono WAVs and nothing else, so an unreadable header is either
    a corrupt file — which the provider will reject on its own terms — or a
    format this cannot measure, and in both cases guessing "0 seconds, must
    fit" is the wrong answer. The byte limit still applies either way, which is
    why both are checked.
    """
    try:
        with contextlib.closing(wave.open(str(path), "rb")) as wf:
            rate = wf.getframerate() or 0
            if rate <= 0:
                return None
            return wf.getnframes() / rate
    except Exception:
        return None


def enforce_input_limits(
    capabilities: AsrCapabilities,
    audio_path: Path,
) -> None:
    """Refuse input that exceeds a limit *capabilities* declares.

    Called by every adapter at the top of ``submit``, before it opens a socket.
    Deliberately a free function rather than a base-class method: the contract
    here is a :class:`~typing.Protocol`, so there is no base class to inherit
    from and no ceremony to adopt — a new adapter's first line calls this, and
    the conformance suite fails it if it does not.

    An adapter declaring no limits (``max_audio_seconds`` and ``max_bytes``
    both ``None``, as the bundled server does) passes everything through. That
    is a claim about the server, not an absence of one: the bundled Whisper
    takes whatever it is given and the caller's VAD chunking is what keeps that
    sane.
    """
    if capabilities.max_bytes is not None:
        try:
            size = audio_path.stat().st_size
        except OSError:
            size = None
        if size is not None and size > capabilities.max_bytes:
            raise ProviderInputTooLargeError(
                f"{capabilities.name} accepts at most {capabilities.max_bytes} "
                f"bytes per request; this track is {size}. Cut it into spans "
                "before submitting — the caller owns chunking (#350).",
                provider=capabilities.name,
            )

    if capabilities.max_audio_seconds is not None:
        duration = audio_duration_seconds(audio_path)
        if duration is not None and duration > capabilities.max_audio_seconds:
            raise ProviderInputTooLargeError(
                f"{capabilities.name} accepts at most "
                f"{capabilities.max_audio_seconds:.0f}s of audio per request; "
                f"this track is {duration:.0f}s. Cut it into spans before "
                "submitting — the caller owns chunking (#350).",
                provider=capabilities.name,
            )


# ── Discovering what the bundled server is (#352) ────────────────────────────
#
# One process-wide cache keyed by endpoint URL, not one per provider object:
# ``resolve_asr_provider`` builds a fresh adapter for every call, so anything
# held on the instance would probe once per VAD span — hundreds of ``/health``
# requests per session to learn the same answer.
#
# Not keyed by API key. The key decides whether a request is *allowed*, never
# what the server can do, and keying on it would mean a rotated key silently
# doubles the cache.

#: Whisper's prompt window is 224 tokens; keep well inside it so a long term
#: list cannot push the prompt into truncation.
_LOCAL_MAX_VOCABULARY_TERMS = 100

#: One (#356). The bundled WhisperX server holds the model on a single GPU and
#: serialises on it: a second concurrent request does not run alongside the
#: first, it waits behind it while both count against the same request timeout.
#: A v2 server reports its own figure and that is preferred; this is the value
#: assumed for a server that does not say. An operator running several ASR
#: replicas behind one URL sets ``QB_ASR_CONCURRENCY_LIMIT``.
_LOCAL_DEFAULT_CONCURRENCY = 1


def configured_vocabulary_style() -> VocabularyStyle:
    """Which field this deployment wants the bundled server biased through (#577).

    The operator's *preference*, not what any server can honour — the two are
    reconciled in :func:`_local_vocabulary_style`, which is the only place that
    knows both. Public because the preference is a thing worth being able to
    read without reaching into ``Settings`` and spelling the mapping again;
    ``capability_service`` deliberately does **not** call it, because that module
    is pure by design and derives its gaps from declarations alone.

    Imported inside the function on purpose, for the reason
    :func:`_transcribe_timeout` documents: this package's contract is that a
    provider can be constructed and reasoned about with no settings and no
    environment, and a module-scope import would break it.

    Falls back to the default rather than raising on a value this build does not
    recognise. ``Settings`` validates the knob at boot, so getting here at all
    means something bypassed that — and a provenance switch is not worth failing
    a recording over.
    """
    from app.config import settings

    try:
        return VocabularyStyle(settings.asr_vocabulary_style)
    except (AttributeError, ValueError):
        return VocabularyStyle.HOTWORDS


def _vocabulary_style_was_chosen() -> bool:
    """Did the operator set ``QB_ASR_VOCABULARY_STYLE``, or is it the default?

    Only a chosen ``hotwords`` that the server cannot honour is worth a warning:
    the operator is running a comparison that is not the one they think. The
    default falling back on an older server is ordinary, and a warning on every
    probe of every such deployment would teach operators to ignore the log.

    Read from the environment, which is where compose puts ``.env``: whether the
    ``Settings`` field was set is not a stable signal, since anything assigning
    to it (a test, a script) marks it set for good.
    """
    import os

    return bool(os.environ.get("QB_ASR_VOCABULARY_STYLE", "").strip())


def _local_vocabulary_style(declared: dict) -> VocabularyStyle:
    """Reconcile what the operator asked for with what this server declares.

    *declared* is the ``capabilities`` object out of a v2 ``/health``.

    The two defaults differ, and deliberately. ``initial_prompt`` defaults to
    **True** because that is what a v2 server has always honoured and what every
    release before #577 sent it; ``hotwords`` defaults to **False** because a
    server that does not name a capability has not promised it, and the cost of
    guessing wrong is a bias silently going nowhere. Falling back is the safe
    direction and it is the loud one.
    """
    prompts = bool(declared.get("initial_prompt", True))
    hotwords = bool(declared.get("hotwords", False))
    wanted = configured_vocabulary_style()

    if wanted is VocabularyStyle.NONE:
        # Not "send an empty list" — send nothing, and skip assembling one.
        # This is the control arm of a comparison, and it should cost nothing.
        return VocabularyStyle.NONE

    if wanted is VocabularyStyle.HOTWORDS:
        if hotwords:
            return VocabularyStyle.HOTWORDS
        if not _vocabulary_style_was_chosen():
            log.info(
                "This transcription server does not declare hotwords support, "
                "so campaign names go in initial_prompt (#506)."
            )
            return VocabularyStyle.INITIAL_PROMPT if prompts else VocabularyStyle.NONE
        # Once per probe, so once per ten minutes per endpoint rather than once
        # per VAD span — and it keeps saying so until the server is updated,
        # which is right: the operator asked for a mechanism they are not
        # getting, and a comparison run on this deployment is not the comparison
        # they think it is.
        log.warning(
            "QB_ASR_VOCABULARY_STYLE=hotwords, but this transcription server "
            "does not declare hotwords support in /health — falling back to "
            "initial_prompt. Update the bundled server to use hotwords (#577)."
        )

    return VocabularyStyle.INITIAL_PROMPT if prompts else VocabularyStyle.NONE


#: Which multipart field each style spells itself as on the bundled server.
#:
#: A mapping rather than a chain of ``if``s because the invariant is that
#: **exactly one** of these is ever set on a request. They share Whisper's
#: previous-text slot, and a server handed both honours the initial prompt and
#: ignores the hotwords entirely — so sending both would not be belt and braces,
#: it would be a comparison that silently never ran.
_LOCAL_VOCABULARY_FIELD = {
    VocabularyStyle.INITIAL_PROMPT: "initial_prompt",
    VocabularyStyle.HOTWORDS: "hotwords",
}


@dataclass(frozen=True)
class _CachedCapabilities:
    capabilities: AsrCapabilities
    expires_at: float


_capability_cache: dict[str, _CachedCapabilities] = {}


def reset_capability_cache() -> None:
    """Forget every probed endpoint. For tests, and for nothing else.

    A test that constructs an adapter against a scripted server must not inherit
    another test's answer about a different one, and the cache is module-level
    precisely so that production does not re-probe. The suite resets it around
    every test (``tests/conftest.py``).
    """
    _capability_cache.clear()


def _local_whisper_capabilities(payload: dict | None) -> AsrCapabilities:
    """Build the bundled server's declaration from its ``/health`` body.

    *payload* is ``None`` when the probe could not be made or could not be read.
    That is treated exactly like a v1 answer: an endpoint we cannot ask has not
    told us it can align words, and assuming the better of two servers is how a
    pipeline ends up presenting invented timings as measured ones.
    """
    body = payload or {}
    try:
        api_version = int(body.get("api_version") or 1)
    except (TypeError, ValueError):
        api_version = 1

    # Both versions report it, and it is the only place the model this server
    # loaded at startup is ever named (#508). An unreachable server has told us
    # nothing, so it stays ``None`` rather than becoming ``""``. Type-checked
    # rather than coerced: this function is reached from a bare
    # ``provider.capabilities`` read and must not raise on a malformed body.
    reported = body.get("model")
    model = reported.strip() or None if isinstance(reported, str) else None

    if api_version < WORD_ALIGNED_API_VERSION:
        return AsrCapabilities(
            name="local_whisper",
            word_timestamps=False,
            model=model,
            # Not INITIAL_PROMPT. A v1 server accepts the field and ignores it,
            # so declaring it would spend a wiki query per session on a request
            # that changes nothing — and would hide, behind a capability that
            # looks present, the reason the campaign's proper nouns keep coming
            # back spelled phonetically.
            vocabulary=VocabularyStyle.NONE,
            max_vocabulary_terms=None,
            max_audio_seconds=None,
            max_bytes=None,
            concurrency_limit=_LOCAL_DEFAULT_CONCURRENCY,
            async_completion=False,
        )

    declared = body.get("capabilities")
    declared = declared if isinstance(declared, dict) else {}

    try:
        concurrency = int(declared.get("concurrency_limit"))
    except (TypeError, ValueError):
        concurrency = _LOCAL_DEFAULT_CONCURRENCY
    if concurrency < 1:
        concurrency = _LOCAL_DEFAULT_CONCURRENCY

    # What will actually be sent, which is the server's declaration narrowed by
    # the operator's preference (#577). One value, so that the log line, the
    # request, the capability panel and the stored provenance cannot disagree
    # about which mechanism a run used — the failure mode a comparison is least
    # able to survive.
    style = _local_vocabulary_style(declared)
    return AsrCapabilities(
        name="local_whisper",
        # The server's own flag, not the version number. A v2 build compiled
        # without alignment would return segments with empty ``words``, and the
        # parser copes — but declaring a capability the server disclaims is the
        # dishonesty this whole probe exists to remove.
        word_timestamps=bool(declared.get("word_timestamps", True)),
        model=model,
        vocabulary=style,
        # The same cap either way: hotwords ride in the same 224-token slot the
        # initial prompt does, so the reason for the number does not change with
        # the field it is spelled in.
        max_vocabulary_terms=(
            _LOCAL_MAX_VOCABULARY_TERMS if style is not VocabularyStyle.NONE else None
        ),
        max_audio_seconds=None,
        max_bytes=None,
        concurrency_limit=concurrency,
        async_completion=False,
        # ASR API v3 (iac-repo #1271); an older server does not say it, so False.
        diarization=declared.get("diarization") is True,
    )


async def _ask_health(
    address: str, headers: dict[str, str], campaign_address: bool
) -> httpx.Response:
    """``GET /health``, tried once more if the first try times out."""
    for timeout in _HEALTH_TIMEOUTS[:-1]:
        try:
            async with ai_client(
                timeout=timeout, campaign_address=campaign_address
            ) as client:
                return await client.get(f"{address}/health", headers=headers)
        except httpx.TimeoutException:
            log.info("ASR capability probe: %s/health is slow; asking again", address)
    async with ai_client(
        timeout=_HEALTH_TIMEOUTS[-1], campaign_address=campaign_address
    ) as client:
        return await client.get(f"{address}/health", headers=headers)


async def probe_local_whisper_capabilities(
    endpoint_url: str,
    *,
    api_key: str = "",
    force: bool = False,
    campaign_address: bool = False,
) -> AsrCapabilities:
    """``GET /health`` and turn the answer into a declaration, cached per endpoint.

    Returns the cached answer when it is still fresh unless *force*. Never
    raises: every failure — connection refused, a timeout, an HTML error page
    from a reverse proxy, a 500 from a server whose model has not loaded — is
    the pessimistic v1 declaration. One that did not answer at all says so
    (``answered``) and is remembered only briefly: long enough that an absent
    server is not asked once per VAD span, and short enough that one slow answer
    does not decide the next ten minutes.
    """
    key = endpoint_url.rstrip("/")
    now = time.monotonic()
    if not force:
        cached = _capability_cache.get(key)
        if cached is not None and cached.expires_at > now:
            return cached.capabilities

    payload: dict | None = None
    answered = True
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        resp = await _ask_health(key, headers, campaign_address)
        # A 5xx is a server, or a proxy before it, that is not up yet.
        answered = resp.status_code < 500
        if resp.status_code == 200:
            body = resp.json()
            payload = body if isinstance(body, dict) else None
    except AddressRefused as exc:
        # Not cached: the cache is per address, and the administrator's own
        # config may use the same one without the check.
        log.info("ASR capability probe: %s", exc)
        return _local_whisper_capabilities(None)
    except Exception as exc:  # noqa: BLE001 — any failure means "assume v1"
        answered = not isinstance(exc, httpx.TransportError)
        log.info(
            "ASR capability probe: %s/health did not answer (%s: %s); assuming "
            "the pre-#352 server — no word timings and no vocabulary bias",
            key,
            type(exc).__name__,
            exc,
        )

    capabilities = replace(_local_whisper_capabilities(payload), answered=answered)
    _capability_cache[key] = _CachedCapabilities(
        capabilities=capabilities,
        expires_at=time.monotonic()
        + (_CAPABILITY_TTL_SECONDS if answered else _NO_ANSWER_TTL_SECONDS),
    )
    log.info(
        "ASR capability probe: %s api_version=%s model=%s word_timestamps=%s "
        "vocabulary=%s concurrency_limit=%s",
        key,
        (payload or {}).get("api_version", 1),
        capabilities.model or "unreported",
        capabilities.word_timestamps,
        capabilities.vocabulary.value,
        capabilities.concurrency_limit,
    )
    return capabilities


def forget_capabilities(endpoint_url: str) -> None:
    """Drop the cached probe for *endpoint_url* so the next read re-probes."""
    _capability_cache.pop(endpoint_url.rstrip("/"), None)


async def resolve_capabilities(provider: AsrProvider) -> AsrCapabilities:
    """*provider*'s capabilities, after any discovery it can perform.

    The one call site an async caller should use when the answer decides
    something — whether to assemble a vocabulary (#355), which concurrency slot
    to take (#356), what to show in Admin (#358). ``provider.capabilities``
    stays a plain read of the last known answer, so the sync paths and the
    ``AsrProvider`` protocol are unchanged.

    A free function, and duck-typed on ``discover_capabilities``, for the same
    reason :func:`enforce_input_limits` is: the contract is a
    :class:`~typing.Protocol`, so there is no base class to hang a default on,
    and an adapter with nothing to discover — the stub, a managed API whose
    capabilities are a fact about the vendor — should not have to implement a
    method to say so.
    """
    discover = getattr(provider, "discover_capabilities", None)
    if discover is None:
        return provider.capabilities
    return await discover()


async def transcribe_to_completion(
    provider: AsrProvider,
    *,
    track_id: str,
    audio_path: Path,
    language: str | None = None,
    vocabulary: tuple[str, ...] = (),
    poll_interval: float = 2.0,
    max_polls: int = 900,
    diarize: bool = False,
) -> TranscriptionResult:
    """Submit and poll until done. The convenience path for synchronous callers.

    ``max_polls`` at the default interval bounds a job at 30 minutes, which is
    long enough for a slow CPU deployment on a full track and short enough that
    a provider which silently drops a job does not wedge a Celery worker
    forever — one of the eleven stuck states v4.1.0 closed, and not one worth
    reintroducing here.
    """
    # ``diarize`` is passed only when asked for, so an adapter that has no such
    # parameter is called exactly as before (#1541).
    extra = {"diarize": True} if diarize else {}
    await ai_gate.check()
    job = await provider.submit(
        track_id=track_id,
        audio_path=audio_path,
        language=language,
        vocabulary=vocabulary,
        **extra,
    )
    if job.result is not None:
        return job.result

    try:
        for _ in range(max_polls):
            await ai_gate.check()
            result = await provider.poll(job)
            if result is not None:
                return result
            await asyncio.sleep(poll_interval)

        raise RuntimeError(
            f"{provider.capabilities.name} did not complete track {track_id!r} "
            f"within {max_polls * poll_interval:.0f}s"
        )
    except BaseException:
        # Given up on, failed or cancelled: a provider that keeps people's audio
        # until told otherwise is told (#1150). Shielded, because a cancelled
        # run is one of the cases.
        discard = getattr(provider, "discard", None)
        if discard is not None:
            await asyncio.shield(discard(job))
        raise


class LocalWhisperProvider:
    """Adapter for the bundled WhisperX server — the current default.

    Synchronous: ``submit`` performs the request and resolves the job, and
    ``poll`` simply returns what it already holds. That keeps an asynchronous
    managed provider from forcing a second code path on callers while costing
    the local path nothing.

    Its capabilities are **discovered**, not declared (#352). Two servers wear
    this name: the pre-#352 build, which returns segments only and ignores
    ``initial_prompt``, and the VAD-cut forced-alignment build, which reports
    ``api_version: 2`` from ``/health`` and returns per-word spans. A
    self-hoster upgrades when they choose, so the adapter asks rather than
    assuming — see :func:`probe_local_whisper_capabilities`.

    ``capabilities`` is a plain read of the last known answer, pessimistic until
    something probes. :meth:`submit` probes before every request (cached, so a
    session's spans share one), and any async caller whose behaviour turns on
    the answer resolves it through :func:`resolve_capabilities`.

    Vocabulary can go as Whisper's ``initial_prompt`` (#355) — a real bias
    mechanism on a v2 server, though a much blunter one than a managed
    provider's keyterms — and is **not sent at all** to a server that has not
    said it honours it, because a request nothing reads is a request worth not
    making.

    A server that also declares ``hotwords`` is biased through that instead,
    which is the default of ``QB_ASR_VOCABULARY_STYLE``; one that does not gets
    the prompt. Exactly one of the two fields is ever sent.
    """

    def __init__(
        self,
        endpoint_url: str,
        api_key: str = "",
        model: str = "",
        *,
        campaign_address: bool = False,
    ) -> None:
        self.endpoint_url = endpoint_url.rstrip("/")
        self.api_key = api_key
        self.campaign_address = campaign_address
        #: Accepted and unused. The bundled server loads one model at startup
        #: and its ``/transcribe`` form has no field to override it, so there is
        #: nowhere to send this. Kept on the signature so every ASR adapter is
        #: constructed the same way by the registry, and kept as an attribute so
        #: it is visible in a debugger rather than silently dropped on the
        #: floor. Admin → AI models says which providers read it.
        self.model = model

    @property
    def capabilities(self) -> AsrCapabilities:
        """The last probed answer for this endpoint, or the pessimistic one.

        A read, never a request. A blocking probe here would run inside the
        event loop of whatever async caller happened to touch the attribute —
        the admin page, a Celery task — for the length of a connection timeout
        against a server that may not be there.
        """
        cached = _capability_cache.get(self.endpoint_url)
        if cached is not None:
            return cached.capabilities
        return _local_whisper_capabilities(None)

    async def discover_capabilities(self) -> AsrCapabilities:
        """Probe ``/health`` (cached) and return what this endpoint can do."""
        return await probe_local_whisper_capabilities(
            self.endpoint_url,
            api_key=self.api_key,
            campaign_address=self.campaign_address,
        )

    async def submit(
        self,
        *,
        track_id: str,
        audio_path: Path,
        language: str | None = None,
        vocabulary: tuple[str, ...] = (),
        diarize: bool = False,
    ) -> AsrJob:
        # Before anything is opened or read: a limit this adapter declared is a
        # promise to the caller that oversized input fails here, cheaply, and
        # not three minutes into an upload (#359). Ahead of the probe on
        # purpose: neither server version declares a limit, so the check does
        # not depend on which one is out there, and refusing oversized input
        # must not wait on a network round trip to an endpoint that may be down.
        enforce_input_limits(self.capabilities, audio_path)

        # Cached per endpoint, so the hundreds of VAD spans in one session cost
        # one ``/health`` between them. Ahead of the request, not after it, so
        # the shape this adapter is about to parse and the capability it has
        # declared were decided by the same answer.
        capabilities = await self.discover_capabilities()

        url = f"{self.endpoint_url}/transcribe"
        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        # ``speaker`` is required by the server's form contract but its echo is
        # discarded on the way back (#342). The track id is sent so the value is
        # at least traceable in the server's own logs, not because we will read
        # it: identity comes from the caller's Track, never from here.
        # A diarized request (#1541) never sends ``speaker``: the server is to
        # find the voices itself, and a named speaker would pin the whole file
        # to one of them.
        form = {"diarize": "true"} if diarize else {"speaker": track_id}
        if diarize and not capabilities.answered:
            raise ConnectionError(NO_ANSWER)
        if diarize and not capabilities.diarization:
            raise ProviderError(
                "The transcription server can't separate voices.",
                provider=capabilities.name,
            )
        if language:
            form["language"] = language
        # One field, chosen by the resolved style (#577), joined the same way
        # whichever it is: the server takes a single string and the comma-joined
        # list is what #355 measured its ten-to-twenty-five points of
        # proper-noun recall against. Nothing here sets both — see
        # ``_LOCAL_VOCABULARY_FIELD``.
        field_name = _LOCAL_VOCABULARY_FIELD.get(capabilities.vocabulary)
        if vocabulary and field_name:
            terms = vocabulary[: capabilities.max_vocabulary_terms or len(vocabulary)]
            form[field_name] = ", ".join(terms)

        log.info(
            "ASR submit: provider=%s track_id=%r vocabulary_terms=%d style=%s",
            capabilities.name,
            track_id,
            len(vocabulary),
            capabilities.vocabulary.value,
        )

        # A room recording is one long file, not many short tracks: a 3-hour
        # one takes about 10 minutes to diarize, so the deadline is the longer
        # of the deployment's and an hour (#1541).
        timeout = (
            max(_transcribe_timeout(), _DIARIZE_TIMEOUT)
            if diarize
            else _transcribe_timeout()
        )
        async with ai_client(
            timeout=timeout, campaign_address=self.campaign_address
        ) as client:
            with audio_path.open("rb") as fh:
                resp = await client.post(
                    url,
                    headers=headers,
                    files={"audio": (audio_path.name, fh, "audio/wav")},
                    data=form,
                )

        if resp.status_code == 429:
            # Typed separately because it is the one failure whose remedy is to
            # wait rather than to change something (#359). The bundled server
            # does not throttle today, but anything a self-hoster puts in front
            # of it — a gateway, a shared GPU box serving two products — will.
            #
            # The cached probe is left alone: a 429 says the server is busy, not
            # that it is a different server, and throwing away the answer would
            # make an overloaded endpoint re-probed on every retry.
            raise ProviderRateLimitError(
                f"{capabilities.name} rate-limited the request (429). "
                "Reduce concurrency or retry after a delay.",
                provider=capabilities.name,
                retry_after=retry_after_seconds(resp.headers.get("retry-after")),
            )
        if resp.status_code != 200:
            # Forget what this endpoint said it was. A transcription failure is
            # the most common way a *replaced* server announces itself — the
            # container was rebuilt, the URL now points somewhere else — and the
            # next attempt should learn what is really there rather than parse
            # its answer against a ten-minute-old belief.
            forget_capabilities(self.endpoint_url)
            raise ProviderError(
                f"Whisper service returned {resp.status_code}: {resp.text[:200]}",
                provider=capabilities.name,
                status_code=resp.status_code,
            )

        data = resp.json()
        raw = [
            seg for seg in data.get("segments", []) if (seg.get("text") or "").strip()
        ]

        if capabilities.word_timestamps:
            words, segments = parse_aligned_segments(raw, diarize=diarize)
            degraded = degradation_codes(words)
        else:
            # Byte for byte what a pre-#352 deployment has always produced: no
            # words on the wire, so every span is spread across its segment and
            # the whole result is marked degraded.
            words, segments = segments_to_words(raw)
            degraded = (DEGRADED_INTERPOLATED_WORDS, DEGRADED_NO_CONFIDENCE)
            if any(seg.get("words") for seg in raw):
                # The declaration is what decides how the body is read, so that
                # what this adapter *says* and what it *returns* can never
                # disagree — and it came from ``/health``. A body with words
                # behind a declaration without them means ``/transcribe`` is
                # reachable and ``/health`` is not, which is one reverse proxy
                # rule away from measured word timings.
                log.warning(
                    "%s returned per-word timings but its /health did not "
                    "answer, so they were not used. Expose /health on %s to "
                    "get measured quote timings and vocabulary bias (#352).",
                    capabilities.name,
                    self.endpoint_url,
                )

        detected = data.get("language") or data.get("detected_language")

        result = TranscriptionResult(
            track_id=track_id,
            words=words,
            segments=segments,
            language=str(detected) if detected else None,
            degraded=degraded,
            speakers=_parse_speakers(data.get("speakers")) if diarize else (),
        )
        log.info(
            "ASR complete: provider=%s track_id=%r segments=%d words=%d",
            capabilities.name,
            track_id,
            len(segments),
            len(words),
        )
        return AsrJob(
            track_id=track_id,
            provider=capabilities.name,
            result=result,
        )

    async def poll(self, job: AsrJob) -> TranscriptionResult | None:
        """Synchronous provider: the result was ready at submit."""
        return job.result
