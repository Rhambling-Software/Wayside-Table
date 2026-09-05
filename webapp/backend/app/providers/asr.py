"""The ASR provider contract (#350).

Quest Board spoke one bespoke dialect to one out-of-repo WhisperX server whose
behaviour it could not verify. This module replaces that with a narrow contract
several providers can satisfy.

## The three properties that matter

**Association is by id, never by ordering.** Every job carries a caller-supplied
``track_id`` and returns it untouched. Nothing downstream may zip a request list
against a response list — that is the shape of bug #342 fixed, and the contract
is built so it cannot come back.

**A provider has no say in who was speaking.** :class:`TranscriptionResult`
carries no speaker field at all. Not "the speaker field is ignored" — there is
nowhere to put one. Quest Board knows speaker identity from Discord track
ownership, which is a genuine structural advantage over diarization: overlapping
speech arrives already separated onto clean per-speaker tracks. An adapter that
wanted to relabel a track has no channel through which to do it, which is how
"no adapter can influence speaker attribution" becomes a property of the types
rather than a rule someone has to remember.

**Words are the normalisation target.** Word-level timestamps are the only
representation that serves segment rendering, beat evidence citations, and any
future interjection-level interleaving without a second round trip. Segments are
*derived* from words, never trusted alongside them.

## Word timestamps the bundled server cannot produce

The bundled server is segment-only, and replacing it is #352 — out of repo, and
not a prerequisite for this contract. So a provider **declares**
``word_timestamps``; one that lacks them gets its words interpolated across each
segment by :func:`segments_to_words`, every word marked ``interpolated=True``,
and the result marked degraded.

That keeps the normalisation honest: every consumer reads words and none of them
branches on provider, but nothing claims a precision that was not measured. #358
surfaces the gap to the user. When #352 lands, the local adapter flips the flag
and the interpolation stops being reached.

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
import logging
import re
import wave
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Protocol, runtime_checkable

import httpx

from app.providers.errors import (
    ProviderError,
    ProviderInputTooLargeError,
    ProviderRateLimitError,
)

log = logging.getLogger(__name__)

# 10 minutes — matches ``audio_service._TRANSCRIBE_TIMEOUT``; large tracks take
# a while and a self-hosted CPU box takes considerably longer.
_TRANSCRIBE_TIMEOUT = 600.0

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
    """

    NONE = "none"
    KEYTERMS = "keyterms"
    INITIAL_PROMPT = "initial_prompt"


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


@dataclass(frozen=True)
class Segment:
    """A run of words. Derived from :attr:`TranscriptionResult.words`.

    Carries no speaker. See the module docstring.
    """

    start: float
    end: float
    text: str
    words: tuple[Word, ...] = ()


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
    """Group *words* into segments, splitting on silences longer than *max_gap*.

    Used for providers that return words natively: segments are derived here so
    that a provider's own segmentation can never disagree with its words.
    """
    if not words:
        return ()
    runs: list[list[Word]] = [[words[0]]]
    for word in words[1:]:
        if word.start - runs[-1][-1].end > max_gap:
            runs.append([word])
        else:
            runs[-1].append(word)
    return tuple(
        Segment(
            start=run[0].start,
            end=run[-1].end,
            text=" ".join(w.text for w in run),
            words=tuple(run),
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


def retry_after_seconds(header_value: str | None) -> float | None:
    """Parse a ``Retry-After`` header, tolerating anything that is not seconds.

    The HTTP-date form is legal and some providers send it; nothing here acts
    on the number yet (#356), so parsing dates would be effort spent on a value
    with no consumer. Unparseable means ``None``, which is honestly "the
    provider gave no usable advice".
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


async def transcribe_to_completion(
    provider: AsrProvider,
    *,
    track_id: str,
    audio_path: Path,
    language: str | None = None,
    vocabulary: tuple[str, ...] = (),
    poll_interval: float = 2.0,
    max_polls: int = 900,
) -> TranscriptionResult:
    """Submit and poll until done. The convenience path for synchronous callers.

    ``max_polls`` at the default interval bounds a job at 30 minutes, which is
    long enough for a slow CPU deployment on a full track and short enough that
    a provider which silently drops a job does not wedge a Celery worker
    forever — one of the eleven stuck states v4.1.0 closed, and not one worth
    reintroducing here.
    """
    job = await provider.submit(
        track_id=track_id,
        audio_path=audio_path,
        language=language,
        vocabulary=vocabulary,
    )
    if job.result is not None:
        return job.result

    for _ in range(max_polls):
        result = await provider.poll(job)
        if result is not None:
            return result
        await asyncio.sleep(poll_interval)

    raise RuntimeError(
        f"{provider.capabilities.name} did not complete track {track_id!r} "
        f"within {max_polls * poll_interval:.0f}s"
    )


class LocalWhisperProvider:
    """Adapter for the bundled WhisperX server — the current default.

    Synchronous: ``submit`` performs the request and resolves the job, and
    ``poll`` simply returns what it already holds. That keeps an asynchronous
    managed provider from forcing a second code path on callers while costing
    the local path nothing.

    Declares ``word_timestamps=False``. The server returns segments only, so
    words are interpolated and the result is marked degraded. #352 replaces this
    server with a VAD-cut forced-alignment build; when it lands, this flag flips
    and :func:`segments_to_words` stops being reached.

    Vocabulary is sent as Whisper's ``initial_prompt`` (#355) — a real bias
    mechanism on this server, though a much blunter one than a managed
    provider's keyterms.
    """

    def __init__(self, endpoint_url: str, api_key: str = "", model: str = "") -> None:
        self.endpoint_url = endpoint_url.rstrip("/")
        self.api_key = api_key
        #: Accepted and unused. The bundled server loads one model at startup
        #: and its ``/transcribe`` form has no field to override it, so there is
        #: nowhere to send this. Kept on the signature so every ASR adapter is
        #: constructed the same way by the registry, and kept as an attribute so
        #: it is visible in a debugger rather than silently dropped on the
        #: floor. Admin → Bot Settings says which providers read it.
        self.model = model
        self.capabilities = AsrCapabilities(
            name="local_whisper",
            word_timestamps=False,
            vocabulary=VocabularyStyle.INITIAL_PROMPT,
            # Whisper's prompt window is 224 tokens; keep well inside it so a
            # long term list cannot push the prompt into truncation.
            max_vocabulary_terms=100,
            max_audio_seconds=None,
            max_bytes=None,
            # One (#356). The bundled WhisperX server holds the model on a
            # single GPU and serialises on it: a second concurrent request does
            # not run alongside the first, it waits behind it while both count
            # against the same request timeout. Its v2 (#352) reports
            # ``concurrency_limit: 1`` for exactly this reason, and a CPU-only
            # deployment is more serial still. An operator running several ASR
            # replicas behind one URL sets QB_ASR_CONCURRENCY_LIMIT.
            concurrency_limit=1,
            async_completion=False,
        )

    async def submit(
        self,
        *,
        track_id: str,
        audio_path: Path,
        language: str | None = None,
        vocabulary: tuple[str, ...] = (),
    ) -> AsrJob:
        # Before anything is opened or read: a limit this adapter declared is a
        # promise to the caller that oversized input fails here, cheaply, and
        # not three minutes into an upload (#359).
        enforce_input_limits(self.capabilities, audio_path)

        url = f"{self.endpoint_url}/transcribe"
        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        # ``speaker`` is required by the server's form contract but its echo is
        # discarded on the way back (#342). The track id is sent so the value is
        # at least traceable in the server's own logs, not because we will read
        # it: identity comes from the caller's Track, never from here.
        form = {"speaker": track_id}
        if language:
            form["language"] = language
        if vocabulary:
            terms = vocabulary[
                : self.capabilities.max_vocabulary_terms or len(vocabulary)
            ]
            form["initial_prompt"] = ", ".join(terms)

        log.info(
            "ASR submit: provider=%s track_id=%r vocabulary_terms=%d",
            self.capabilities.name,
            track_id,
            len(vocabulary),
        )

        async with httpx.AsyncClient(timeout=_TRANSCRIBE_TIMEOUT) as client:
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
            raise ProviderRateLimitError(
                f"{self.capabilities.name} rate-limited the request (429). "
                "Reduce concurrency or retry after a delay.",
                provider=self.capabilities.name,
                retry_after=retry_after_seconds(resp.headers.get("retry-after")),
            )
        if resp.status_code != 200:
            raise ProviderError(
                f"Whisper service returned {resp.status_code}: {resp.text[:200]}",
                provider=self.capabilities.name,
                status_code=resp.status_code,
            )

        data = resp.json()
        raw = [
            seg for seg in data.get("segments", []) if (seg.get("text") or "").strip()
        ]
        words, segments = segments_to_words(raw)
        detected = data.get("language") or data.get("detected_language")

        result = TranscriptionResult(
            track_id=track_id,
            words=words,
            segments=segments,
            language=str(detected) if detected else None,
            degraded=(DEGRADED_INTERPOLATED_WORDS, DEGRADED_NO_CONFIDENCE),
        )
        log.info(
            "ASR complete: provider=%s track_id=%r segments=%d words=%d",
            self.capabilities.name,
            track_id,
            len(segments),
            len(words),
        )
        return AsrJob(
            track_id=track_id,
            provider=self.capabilities.name,
            result=result,
        )

    async def poll(self, job: AsrJob) -> TranscriptionResult | None:
        """Synchronous provider: the result was ready at submit."""
        return job.result
