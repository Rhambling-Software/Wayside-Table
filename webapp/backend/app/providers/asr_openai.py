"""The OpenAI-compatible transcription wire shape (#350, #128).

Named for the **wire shape, not the vendor**. ``POST /v1/audio/transcriptions``
with a multipart body is what OpenAI documents, what Groq implements verbatim,
and what most of the self-hostable servers people put in front of a GPU
(faster-whisper-server, speaches, LiteLLM, an OpenAI-compatible gateway) speak.
Selecting ``openai`` in Admin → Bot Settings means "this endpoint talks that
dialect", which is why the endpoint URL is a setting rather than a constant.

Without this adapter the milestone's promise — "no commitment to any single
provider" — rested on one implementation of one bespoke server, and #350's
``vocabulary`` mapping had exactly one adapter to be right about.

## The fields this speaks, and where they come from

Taken from the OpenAI *Create transcription* reference
(``POST https://api.openai.com/v1/audio/transcriptions``) and Groq's
``openai/v1/audio/transcriptions``, which documents the same request and
response:

- request (multipart/form-data): ``file`` (the audio), ``model``,
  ``response_format``, ``prompt``, ``language``, ``timestamp_granularities[]``.
- ``response_format=verbose_json`` is what makes ``segments`` and ``words``
  appear at all; ``json`` and ``text`` return the transcript only.
- ``timestamp_granularities[]`` is an **array** field — repeated, with the
  literal brackets in the name — and requires ``verbose_json``. Asking for
  ``word`` and ``segment`` gets both arrays back.
- the response carries ``text``, ``language``, ``duration``, ``segments[]``
  (``start``, ``end``, ``text``, plus scoring fields this ignores) and, when
  word granularity was requested, ``words[]`` (``word``, ``start``, ``end``).
- errors are ordinary HTTP: 429 with a ``Retry-After`` header when throttled,
  413 when the file exceeds the 25 MB per-request cap, 4xx/5xx otherwise.

No live call was made against OpenAI or Groq while writing this — there are no
keys in this environment. The fake in ``tests/conformance/stubs.py`` is built
from the documented shape above, which means the suite proves the adapter
handles *that*, not that the documentation is accurate. The monthly canary
(#359) is what catches a drift between the two on a real deployment.

## Words are measured here, and that is the point

The bundled server returns segments only, so every word timing in Quest Board
today is interpolated across a sentence (``segments_to_words``). This provider
returns real per-word spans, so ``word_timestamps=True`` and nothing is marked
degraded — the first configuration in which a quote citation lands on the word
rather than near it.

A server speaking this dialect that *cannot* produce ``words`` (some
self-hosted builds omit the granularity support, and OpenAI's newer
``gpt-4o-transcribe`` models accept only ``json``) still works: the adapter
falls back to the same interpolation the local adapter uses and flags the
**result** as degraded. That is deliberately a per-result fact, not a
capability change. ``AsrCapabilities`` describes the configuration — it is read
before anything runs, by #358's panel — while ``TranscriptionResult.degraded``
and ``Word.interpolated`` describe what actually came back. A consumer that
cares about precision reads the word, which is honest either way.

## What it does not do

**Diarization.** Not "the speaker field is ignored" — the contract has nowhere
to put one, and this adapter asks for nothing that would produce one. Speaker
identity comes from the Discord track the caller submitted, which is better
evidence than any model's guess because overlapping speech arrives already
separated.

**Chunking.** 25 MB is roughly 13.6 minutes of the 16 kHz mono 16-bit WAV the
pipeline produces, so a session track will not fit and must be cut. That is the
caller's job (``audio_service.transcribe_with_optional_vad``), and this adapter
holds the caller to it by refusing an oversized file before opening a socket —
``enforce_input_limits`` is the first statement in :meth:`submit`.

**Concurrency.** ``concurrency_limit=None``: the real ceiling is a per-account
rate limit that varies by tier and by model, and a number invented here would
be wrong for everyone. The honest mechanism is 429 plus ``Retry-After``, which
is mapped to :class:`~app.providers.errors.ProviderRateLimitError` and carried
with its advice intact.
"""

from __future__ import annotations

import logging
from pathlib import Path
from urllib.parse import urlparse

import httpx

from app.providers.asr import (
    DEGRADED_INTERPOLATED_WORDS,
    DEGRADED_NO_CONFIDENCE,
    AsrCapabilities,
    AsrJob,
    TranscriptionResult,
    VocabularyStyle,
    Word,
    _transcribe_timeout,
    enforce_input_limits,
    retry_after_seconds,
    segments_to_words,
    words_to_segments,
)
from app.services.guarded_http import ai_client
from app.providers.errors import (
    ProviderError,
    ProviderInputTooLargeError,
    ProviderRateLimitError,
)

log = logging.getLogger(__name__)

# Matches ``audio_service._TRANSCRIBE_TIMEOUT``. A managed provider is faster
# than a self-hosted CPU box, but a 13-minute chunk over a domestic uplink is
# still an upload before it is a transcription.
#
# The GPU-profile baseline. What is used is ``QB_ASR_TIMEOUT_SECONDS`` /
# ``QB_AI_PROFILE``, resolved per request (#353) — this adapter's deadline is
# dominated by the *upload*, and an operator on a slow uplink needs the same
# knob as one on slow silicon.
_TRANSCRIBE_TIMEOUT = 600.0

#: OpenAI's and Groq's documented per-request cap. Identical on both, which is
#: why one adapter can declare it: 25 MiB of audio, whatever its duration.
MAX_REQUEST_BYTES = 25 * 1024 * 1024

#: The ``prompt`` field is fed to the model as preceding context and is capped
#: at 224 tokens — Whisper's own prompt window. Beyond it the *tail* is dropped
#: silently, so a long list would quietly lose its last names rather than
#: erroring. Forty invented proper nouns joined with ", " lands comfortably
#: inside that even when each tokenises badly, which fantasy names do.
MAX_VOCABULARY_TERMS = 40

#: Model chosen when the operator left the field blank, by host. Only for hosts
#: whose catalogue is public and stable enough that a default is a kindness
#: rather than a guess; anything else must be named explicitly.
DEFAULT_MODELS: dict[str, str] = {
    "api.openai.com": "whisper-1",
    "api.groq.com": "whisper-large-v3-turbo",
}

#: Whisper reports a detected language as an English *name* ("english"), while
#: the ``language`` request field wants an ISO-639-1 *code* ("en"). Those are
#: not the same string, and the pipeline feeds the first straight back into the
#: second: ``_detect_track_language`` pins a language from one span and sends it
#: on every subsequent request for that track.
#:
#: So both directions are mapped, and an unrecognised value is *dropped* rather
#: than forwarded. Dropping degrades to per-request detection, which is a state
#: the pipeline already handles; forwarding a name the API rejects would fail
#: every span of the track. The map covers the languages a group is plausibly
#: playing in rather than all 99 Whisper knows, because being partial costs a
#: hint and being wrong costs a session.
_LANGUAGE_CODES: dict[str, str] = {
    "arabic": "ar",
    "basque": "eu",
    "bulgarian": "bg",
    "catalan": "ca",
    "chinese": "zh",
    "croatian": "hr",
    "czech": "cs",
    "danish": "da",
    "dutch": "nl",
    "english": "en",
    "estonian": "et",
    "finnish": "fi",
    "french": "fr",
    "galician": "gl",
    "georgian": "ka",
    "german": "de",
    "greek": "el",
    "hebrew": "he",
    "hindi": "hi",
    "hungarian": "hu",
    "icelandic": "is",
    "indonesian": "id",
    "italian": "it",
    "japanese": "ja",
    "korean": "ko",
    "latvian": "lv",
    "lithuanian": "lt",
    "malay": "ms",
    "malayalam": "ml",
    "norwegian": "no",
    "nynorsk": "nn",
    "persian": "fa",
    "polish": "pl",
    "portuguese": "pt",
    "romanian": "ro",
    "russian": "ru",
    "serbian": "sr",
    "slovak": "sk",
    "slovenian": "sl",
    "spanish": "es",
    "swedish": "sv",
    "tagalog": "tl",
    "telugu": "te",
    "thai": "th",
    "turkish": "tr",
    "ukrainian": "uk",
    "urdu": "ur",
    "vietnamese": "vi",
}

_CODE_TO_NAME = {code: name for name, code in _LANGUAGE_CODES.items()}


class AsrModelNotConfigured(ProviderError):
    """No model was set and the host has no default worth assuming.

    A :class:`~app.providers.errors.ProviderError` rather than a fourth error
    class: to a caller this is "the request cannot be made and retrying will
    not help", which is what ``ProviderError`` already means. It exists as a
    named subclass only so the settings form can catch precisely this and turn
    it into a 400 on the field, instead of matching on a message.
    """


def transcription_url(endpoint_url: str) -> str:
    """The transcription URL for a configured *endpoint_url*.

    Operators write the base URL three different ways and all three are
    reasonable, so all three are accepted rather than documented against:

    - ``https://api.openai.com`` → ``…/v1/audio/transcriptions``
    - ``https://api.groq.com/openai/v1`` → ``…/v1/audio/transcriptions``
      (Groq's base genuinely contains ``/openai/v1``; appending a second
      ``/v1`` is the mistake this exists to prevent)
    - ``https://gw.example/v1/audio/transcriptions`` → used as given, for a
      gateway that routes on the full path
    """
    base = (endpoint_url or "").rstrip("/")
    if base.endswith("/audio/transcriptions"):
        return base
    if base.endswith("/v1"):
        return f"{base}/audio/transcriptions"
    return f"{base}/v1/audio/transcriptions"


def default_model_for(endpoint_url: str) -> str:
    """The model assumed for *endpoint_url*'s host, or "" if none is.

    Host-matched rather than substring-matched. ``"openai.com" in url`` — the
    pre-#351 style of guess — also matches a path, a query string and a
    look-alike domain, and this decides which model an operator is billed for.
    """
    host = (urlparse(endpoint_url or "").hostname or "").lower()
    for known, model in DEFAULT_MODELS.items():
        if host == known or host.endswith(f".{known}"):
            return model
    return ""


def _language_request_value(language: str | None) -> str | None:
    """Coerce *language* to an ISO-639-1 code, or ``None`` to send nothing."""
    value = (language or "").strip().lower()
    if not value:
        return None
    if value in _CODE_TO_NAME:
        return value
    return _LANGUAGE_CODES.get(value)


def _language_result_value(language: str | None) -> str | None:
    """Coerce a reported language to a code, or ``None`` when unrecognised.

    ``None`` is returned rather than the raw string because this value is fed
    back into the next request. An unrecognised language is better reported as
    "not established" — which the caller already handles — than as a token that
    will be rejected on every span that follows.
    """
    return _language_request_value(language)


def _normalise_words(raw: list[dict]) -> tuple[Word, ...]:
    """Build measured :class:`Word` spans, ordered and non-overlapping.

    Two invariants the conformance suite asserts and the transcript renderer
    indexes on: words are ordered by start, and no word ends after the next one
    begins. Real ``words[]`` arrays satisfy both, but a word whose end overran
    its successor by a millisecond would push a word outside the segment
    derived from it, so overlaps are shaved to the successor's start rather
    than trusted. Nothing else about the measurement is touched.
    """
    parsed: list[tuple[float, float, str]] = []
    for item in raw:
        text = str(item.get("word") or item.get("text") or "").strip()
        if not text:
            continue
        try:
            start = float(item["start"])
            end = float(item["end"])
        except (KeyError, TypeError, ValueError):
            # A word without a usable span is not a measured word. Dropping it
            # would lose text, so it is better to have the caller see nothing
            # measured at all and fall back to interpolation.
            return ()
        parsed.append((start, max(start, end), text))

    parsed.sort(key=lambda item: (item[0], item[1]))

    words: list[Word] = []
    for index, (start, end, text) in enumerate(parsed):
        if index + 1 < len(parsed):
            end = min(end, max(start, parsed[index + 1][0]))
        words.append(
            Word(
                text=text,
                start=start,
                end=end,
                # verbose_json carries per-segment scoring (avg_logprob,
                # no_speech_prob) but nothing per word, so there is no
                # confidence to report and none is invented.
                confidence=None,
                interpolated=False,
            )
        )
    return tuple(words)


class OpenAiCompatibleAsrProvider:
    """``POST /v1/audio/transcriptions`` — OpenAI, Groq, or a compatible server.

    Synchronous, like the bundled adapter: ``submit`` performs the request and
    resolves the job and ``poll`` returns what it already holds. The API has no
    asynchronous mode for transcription, so modelling one would be fiction.
    """

    def __init__(
        self,
        endpoint_url: str,
        api_key: str = "",
        model: str = "",
        *,
        campaign_address: bool = False,
    ) -> None:
        self.endpoint_url = (endpoint_url or "").rstrip("/")
        self.campaign_address = campaign_address
        self.api_key = api_key
        self.model = (model or "").strip()
        self.capabilities = AsrCapabilities(
            name="openai",
            word_timestamps=True,
            vocabulary=VocabularyStyle.INITIAL_PROMPT,
            max_vocabulary_terms=MAX_VOCABULARY_TERMS,
            # Bytes only. The documented cap is a file size, and the duration
            # that maps to depends on the encoding — declaring a second,
            # derived duration limit would refuse valid input for a format the
            # pipeline does not produce.
            max_audio_seconds=None,
            max_bytes=MAX_REQUEST_BYTES,
            concurrency_limit=None,
            async_completion=False,
            # The pairing that makes the None above honest: this endpoint
            # answers a request it cannot take with a 429 and a Retry-After,
            # which is better information than any fixed number could be.
            enforces_own_rate_limit=True,
        )

    # ── Configuration ────────────────────────────────────────────────────────

    def resolve_model(self) -> str:
        """The model to send, or raise naming the setting that is missing."""
        if self.model:
            return self.model
        default = default_model_for(self.endpoint_url)
        if default:
            return default
        raise AsrModelNotConfigured(
            "This transcription endpoint speaks the OpenAI dialect but is not "
            "a host Quest Board has a default model for, so it cannot guess "
            "one. Set Admin → Bot Settings → Whisper (Transcription) → Model "
            "to the model this endpoint serves (for example "
            "'whisper-large-v3-turbo').",
            provider=self.capabilities.name,
        )

    # ── The contract ─────────────────────────────────────────────────────────

    async def submit(
        self,
        *,
        track_id: str,
        audio_path: Path,
        language: str | None = None,
        vocabulary: tuple[str, ...] = (),
    ) -> AsrJob:
        # First, before a file is opened or a socket is: a declared limit is a
        # promise that oversized input fails here rather than after a 25 MB
        # upload that will be refused anyway — and, on a metered provider,
        # possibly billed for (#359).
        enforce_input_limits(self.capabilities, audio_path)

        model = self.resolve_model()
        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        form: dict[str, object] = {
            "model": model,
            # Anything less returns the transcript without timings at all.
            "response_format": "verbose_json",
            # Repeated array field, brackets included — httpx encodes a list
            # value as one part per element, which is the documented form.
            "timestamp_granularities[]": ["word", "segment"],
        }
        request_language = _language_request_value(language)
        if request_language:
            form["language"] = request_language
        terms = vocabulary[: self.capabilities.max_vocabulary_terms or len(vocabulary)]
        if terms:
            form["prompt"] = ", ".join(terms)

        # The term *count*, never the terms: a campaign's proper nouns are its
        # players' invented names and belong in the request, not in a log file
        # somebody greps six months later. Same rule as the audio itself.
        log.info(
            "ASR submit: provider=%s track_id=%r model=%s vocabulary_terms=%d",
            self.capabilities.name,
            track_id,
            model,
            len(terms),
        )

        async with ai_client(
            timeout=_transcribe_timeout(), campaign_address=self.campaign_address
        ) as client:
            with audio_path.open("rb") as fh:
                resp = await client.post(
                    transcription_url(self.endpoint_url),
                    headers=headers,
                    files={"file": (audio_path.name, fh, "audio/wav")},
                    data=form,
                )

        self._raise_for_status(resp)

        result = self._parse(track_id, resp.json())
        log.info(
            "ASR complete: provider=%s track_id=%r segments=%d words=%d%s",
            self.capabilities.name,
            track_id,
            len(result.segments),
            len(result.words),
            f" (degraded: {', '.join(result.degraded)})" if result.degraded else "",
        )
        return AsrJob(
            track_id=track_id,
            provider=self.capabilities.name,
            result=result,
        )

    async def poll(self, job: AsrJob) -> TranscriptionResult | None:
        """Synchronous provider: the result was ready at submit."""
        return job.result

    # ── Wire handling ────────────────────────────────────────────────────────

    def _raise_for_status(self, resp: httpx.Response) -> None:
        if resp.status_code == 200:
            return

        name = self.capabilities.name
        if resp.status_code == 429:
            # The one failure whose remedy is to wait rather than to change
            # something, and the first one a self-hoster switching to a managed
            # provider meets: a per-speaker pass submits several tracks, and
            # every VAD span of every track, in quick succession.
            raise ProviderRateLimitError(
                f"{name} rate-limited the request (429). Reduce concurrency or "
                "retry after a delay.",
                provider=name,
                retry_after=retry_after_seconds(resp.headers.get("retry-after")),
            )
        if resp.status_code == 413:
            # Reached only when the caller's chunking and this adapter's own
            # limit both let something through — a provider whose real cap is
            # lower than the documented one, say. Typed as "never retry as-is"
            # so the span-level retry loop does not send it twice more.
            raise ProviderInputTooLargeError(
                f"{name} rejected the audio as too large (413): " f"{resp.text[:200]}",
                provider=name,
                status_code=413,
            )
        raise ProviderError(
            f"{name} returned {resp.status_code}: {resp.text[:200]}",
            provider=name,
            status_code=resp.status_code,
        )

    def _parse(self, track_id: str, data: dict) -> TranscriptionResult:
        language = _language_result_value(data.get("language"))
        words = _normalise_words(list(data.get("words") or []))

        if words:
            # Segments are derived from the words rather than read alongside
            # them, so the provider's own segmentation can never disagree with
            # its own timings. Same rule every adapter follows.
            return TranscriptionResult(
                track_id=track_id,
                words=words,
                segments=words_to_segments(words),
                language=language,
                # verbose_json has no per-word confidence to report.
                degraded=(DEGRADED_NO_CONFIDENCE,),
            )

        raw_segments = [
            seg
            for seg in (data.get("segments") or [])
            if (seg.get("text") or "").strip()
        ]
        if not raw_segments:
            # Silence, or a server that returned neither array. Either way an
            # empty transcript is a legitimate answer — a player who said
            # nothing is not a failure — and inventing an error here would fail
            # a session over a quiet track.
            return TranscriptionResult(
                track_id=track_id,
                words=(),
                segments=(),
                language=language,
                degraded=(),
            )

        interpolated_words, segments = segments_to_words(raw_segments)
        log.info(
            "ASR: %s returned no word timings for track %r; interpolating them "
            "across %d segment(s). Quote timings from this track are estimates.",
            self.capabilities.name,
            track_id,
            len(segments),
        )
        return TranscriptionResult(
            track_id=track_id,
            words=interpolated_words,
            segments=segments,
            language=language,
            degraded=(DEGRADED_INTERPOLATED_WORDS, DEGRADED_NO_CONFIDENCE),
        )
