"""Deterministic in-process fakes for the wire formats the adapters speak (#359).

Every fake here is an :class:`httpx.MockTransport` handler installed by
replacing ``httpx.AsyncClient`` with a subclass that injects it. That is a
deliberate choice over monkeypatching ``AsyncClient.post``, which is what the
older transport tests do:

- the adapter's real request is *built* — httpx encodes the multipart body, sets
  the boundary, and applies the headers — so "the vocabulary reached the
  request" is asserted against bytes that actually went to a transport, not
  against the kwargs the caller passed. A monkeypatched ``post`` cannot tell an
  adapter that forgot to send a field from one that sent it under the wrong
  name, because it never encodes anything.
- the response comes back through httpx's own status/JSON handling, so an
  adapter that mishandles a 429 body or a non-JSON error page fails here rather
  than in production.

Nothing in this module talks to a network, sleeps, or depends on wall-clock
time. If a case needs a specific status code or stop reason, it scripts one.
"""

from __future__ import annotations

import asyncio
import re
import struct
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import httpx

# ── Audio fixtures ────────────────────────────────────────────────────────────


def write_silence_wav(path: Path, seconds: float = 1.0, rate: int = 16000) -> Path:
    """Write a real 16 kHz mono 16-bit WAV of silence — the pipeline's format.

    Real frames, not a stub file, because the adapters open it and httpx sends
    it: a zero-byte "wav" would exercise a path no recording ever takes.
    """
    frames = int(rate * seconds)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(struct.pack("<%dh" % frames, *([0] * frames)))
    return path


def write_wav_header_claiming(path: Path, seconds: float, rate: int = 16000) -> Path:
    """Write a 44-byte WAV header that *declares* *seconds* of audio.

    The payload is absent. This exists so the "declared limit is enforced client
    side" case can present a 40-minute track without writing 70 MB to disk on
    every CI run — the check reads the header, which is exactly what a real
    caller's duration check reads, so nothing about the assertion is weakened.
    The adapter must refuse this before it ever tries to send it.
    """
    data_bytes = int(rate * seconds) * 2
    header = (
        b"RIFF"
        + struct.pack("<I", 36 + data_bytes)
        + b"WAVEfmt "
        + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
        + b"data"
        + struct.pack("<I", data_bytes)
    )
    path.write_bytes(header)
    return path


# ── Request capture ───────────────────────────────────────────────────────────


@dataclass
class CapturedRequest:
    """One request as the transport saw it."""

    method: str
    url: str
    headers: dict
    content: bytes
    fields: dict = field(default_factory=dict)
    files: dict = field(default_factory=dict)
    json_body: dict | None = None


_DISPOSITION_NAME = re.compile(r'name="([^"]*)"')
_DISPOSITION_FILENAME = re.compile(r'filename="([^"]*)"')


def parse_multipart(content: bytes, content_type: str) -> tuple[dict, dict]:
    """Split a multipart body into ``(fields, files)``.

    Hand-rolled and about twenty lines, because pulling in a parser to read four
    form fields would be more code than this and would hide the thing being
    demonstrated: that the field really is on the wire, under that name.
    """
    match = re.search(r"boundary=([^;]+)", content_type or "")
    if not match:
        return {}, {}
    boundary = b"--" + match.group(1).strip().encode()

    fields: dict = {}
    files: dict = {}
    for part in content.split(boundary):
        if part.startswith(b"\r\n"):
            part = part[2:]
        if part.endswith(b"\r\n"):
            part = part[:-2]
        if not part or part == b"--":
            continue
        head, _, payload = part.partition(b"\r\n\r\n")
        headers = head.decode("utf-8", "replace")
        name_match = _DISPOSITION_NAME.search(headers)
        if not name_match:
            continue
        name = name_match.group(1)
        filename_match = _DISPOSITION_FILENAME.search(headers)
        if filename_match:
            files[name] = {
                "filename": filename_match.group(1),
                "size": len(payload),
                "content": payload,
            }
        else:
            fields[name] = payload.decode("utf-8", "replace")
    return fields, files


def _capture(request: httpx.Request) -> CapturedRequest:
    content_type = request.headers.get("content-type", "")
    captured = CapturedRequest(
        method=request.method,
        url=str(request.url),
        headers=dict(request.headers),
        content=request.content,
    )
    if content_type.startswith("multipart/form-data"):
        captured.fields, captured.files = parse_multipart(request.content, content_type)
    elif content_type.startswith("application/json"):
        import json

        try:
            captured.json_body = json.loads(request.content or b"{}")
        except ValueError:
            captured.json_body = None
    return captured


# ── Installing a fake in place of the real client ─────────────────────────────


def install_transport(monkeypatch, handler: Callable[[httpx.Request], httpx.Response]):
    """Point every ``httpx.AsyncClient`` at *handler*.

    Both ``app.providers.asr`` and ``app.services.llm_service`` call
    ``httpx.AsyncClient(...)`` at request time rather than holding a client, so
    replacing the attribute on the ``httpx`` module covers both without either
    module knowing. An adapter that constructs its client some other way — a
    shared client, a session object — will not be intercepted, and that is
    intentional: the suite would fail loudly rather than silently test nothing.
    """

    class _MockedAsyncClient(httpx.AsyncClient):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _MockedAsyncClient)
    return _MockedAsyncClient


# ── The bundled Whisper server ────────────────────────────────────────────────
#
# Two servers wear this name (#352). The pre-#352 build answers /health without
# an ``api_version`` and returns segments with no ``words``; the VAD-cut
# forced-alignment build reports ``api_version: 2`` and per-word spans. Both are
# supported and both are in the suite, because "the adapter still behaves for
# the server the self-hoster has not upgraded yet" is a property with a real
# user behind it.

V1_HEALTH: dict = {
    "status": "ok",
    "device": "cpu",
    "model": "small",
    "model_loaded": True,
}

V2_HEALTH: dict = {
    "status": "ok",
    "device": "cuda",
    "model": "large-v3-turbo",
    "model_loaded": True,
    "api_version": 2,
    "capabilities": {
        "word_timestamps": True,
        "initial_prompt": True,
        "hotwords": True,
        "vad": True,
        "alignment": True,
        "concurrency_limit": 1,
    },
}

V1_WHISPER_SEGMENTS: list[dict] = [
    # A speaker echo is included on purpose: the server sends one and the
    # contract has nowhere to put it, so this is what proves it is dropped
    # rather than merely unused (#342).
    {"start": 0.0, "end": 2.0, "text": "we open the door", "speaker": "SPEAKER_00"},
    # Empty text — real Whisper emits these and they must not become words.
    {"start": 2.0, "end": 3.0, "text": "", "speaker": "SPEAKER_00"},
    {"start": 5.0, "end": 7.5, "text": "a troll waits below", "speaker": "SPEAKER_01"},
]

#: The v1 name, kept because it is the shape the pre-#352 server sends.
DEFAULT_WHISPER_SEGMENTS = V1_WHISPER_SEGMENTS


def _aligned(word: str, start: float, end: float) -> dict:
    return {"word": word, "start": start, "end": end, "score": 0.91}


V2_WHISPER_SEGMENTS: list[dict] = [
    {
        "start": 0.0,
        "end": 2.0,
        "text": "we open the door",
        "speaker": "SPEAKER_00",
        "words": [
            _aligned("we", 0.0, 0.3),
            _aligned("open", 0.3, 0.9),
            _aligned("the", 0.9, 1.2),
            _aligned("door", 1.2, 2.0),
        ],
    },
    {"start": 2.0, "end": 3.0, "text": "", "speaker": "SPEAKER_00", "words": []},
    {
        "start": 5.0,
        "end": 7.5,
        "text": "a troll waits below",
        "speaker": "SPEAKER_01",
        "words": [
            _aligned("a", 5.0, 5.2),
            # Alignment failed on this one word. Real WhisperX does this several
            # times an evening, and the adapter must place it without pretending
            # it was measured — or downgrading the words around it.
            {"word": "troll", "start": None, "end": None, "score": None},
            _aligned("waits", 6.2, 6.8),
            _aligned("below", 6.8, 7.5),
        ],
    },
    {
        # Alignment failed on the whole utterance: the pre-#352 case, one
        # segment at a time.
        "start": 9.0,
        "end": 11.0,
        "text": "and the bridge gives way",
        "speaker": "SPEAKER_01",
        "words": [],
    },
]


@dataclass
class WhisperFake:
    """The bundled server's wire format: multipart in, segments out.

    Scriptable in the ways the conformance cases need — a normal answer, an
    empty one, a 429, a 5xx, and either API version — and it records every
    request so a case can assert what actually reached it.

    ``GET /health`` is answered as well as ``POST /transcribe``, because since
    #352 the adapter's declared capabilities come from the former. A fake that
    only answered transcription would leave the adapter probing a hostname that
    does not resolve, and every case would silently test the v1 branch.
    """

    api_version: int = 2
    segments: list[dict] | None = None
    language: str = "en"
    status_code: int = 200
    error_body: str = "the model is not loaded"
    retry_after: str | None = None
    requests: list[CapturedRequest] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.segments is None:
            self.segments = list(
                V2_WHISPER_SEGMENTS if self.api_version >= 2 else V1_WHISPER_SEGMENTS
            )

    @property
    def health(self) -> dict:
        return dict(V2_HEALTH if self.api_version >= 2 else V1_HEALTH)

    @property
    def last_request(self) -> CapturedRequest | None:
        return self.requests[-1] if self.requests else None

    @property
    def transcribe_requests(self) -> list[CapturedRequest]:
        """Everything except the capability probe."""
        return [r for r in self.requests if not r.url.endswith("/health")]

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(_capture(request))
        if self.status_code == 429:
            headers = {"retry-after": self.retry_after} if self.retry_after else {}
            return httpx.Response(429, json={"detail": "slow down"}, headers=headers)
        if self.status_code != 200:
            return httpx.Response(self.status_code, text=self.error_body)
        if request.url.path.endswith("/health"):
            return httpx.Response(200, json=self.health)
        body = {"segments": self.segments, "language": self.language}
        if self.api_version >= 2:
            body["api_version"] = self.api_version
        return httpx.Response(200, json=body)


# ── The OpenAI-compatible transcription API ───────────────────────────────────
#
# Built from the documented ``verbose_json`` shape rather than from a capture:
# there are no OpenAI or Groq keys in this repository, so nothing here has been
# checked against a live response. What the suite therefore proves is that the
# adapter handles the *documented* body — the monthly canary (#359) is what
# would catch the documentation and the server disagreeing.

#: Word spans as ``timestamp_granularities[]=word`` returns them: ``word``,
#: ``start``, ``end``, and no confidence — verbose_json scores segments, not
#: words. The 3.6 s gap in the middle is wider than ``asr._SEGMENT_GAP_SECONDS``
#: so the adapter's derived segmentation has two runs to find rather than one.
DEFAULT_OPENAI_WORDS: list[dict] = [
    {"word": "we", "start": 0.0, "end": 0.32},
    {"word": "open", "start": 0.32, "end": 0.71},
    {"word": "the", "start": 0.71, "end": 0.88},
    {"word": "door", "start": 0.88, "end": 1.4},
    {"word": "a", "start": 5.0, "end": 5.12},
    {"word": "troll", "start": 5.12, "end": 5.6},
    {"word": "waits", "start": 5.6, "end": 6.1},
    {"word": "below", "start": 6.1, "end": 6.8},
]

#: Segments in the same body. Carries the scoring fields the real API returns
#: so that ignoring them is demonstrated rather than assumed — and a
#: ``speaker``, which the OpenAI API does not send but several compatible
#: servers add when diarization is switched on. The contract has nowhere to put
#: it, and this is what proves it is dropped rather than merely unused.
DEFAULT_OPENAI_SEGMENTS: list[dict] = [
    {
        "id": 0,
        "seek": 0,
        "start": 0.0,
        "end": 2.0,
        "text": " we open the door",
        "tokens": [50364, 264, 2853],
        "temperature": 0.0,
        "avg_logprob": -0.21,
        "compression_ratio": 1.1,
        "no_speech_prob": 0.01,
        "speaker": "SPEAKER_00",
    },
    # Whitespace only. Real Whisper emits these and they must not become words.
    {"id": 1, "seek": 0, "start": 2.0, "end": 3.0, "text": "   "},
    {
        "id": 2,
        "seek": 0,
        "start": 5.0,
        "end": 7.5,
        "text": " a troll waits below",
        "tokens": [50364, 291, 1848],
        "temperature": 0.0,
        "avg_logprob": -0.33,
        "compression_ratio": 1.2,
        "no_speech_prob": 0.02,
        "speaker": "SPEAKER_01",
    },
]


@dataclass
class OpenAiTranscriptionFake:
    """``POST /v1/audio/transcriptions`` answering with ``verbose_json``.

    ``omit_words`` drops the ``words`` array from the body entirely, which is
    what a compatible server without word-granularity support does — and what
    sends the adapter down its interpolation fallback. It is a constructor
    switch rather than a second fake because the *only* difference is one
    absent key, and two classes would suggest two wire formats.
    """

    segments: list[dict] = field(default_factory=lambda: list(DEFAULT_OPENAI_SEGMENTS))
    words: list[dict] = field(default_factory=lambda: list(DEFAULT_OPENAI_WORDS))
    omit_words: bool = False
    # The API reports the detected language as an English name, not a code.
    # That asymmetry is the adapter's problem to solve, so the fake states it.
    language: str = "english"
    duration: float = 7.5
    status_code: int = 200
    error_body: str = "the upstream model is overloaded"
    retry_after: str | None = None
    requests: list[CapturedRequest] = field(default_factory=list)

    @property
    def last_request(self) -> CapturedRequest | None:
        return self.requests[-1] if self.requests else None

    @property
    def transcribe_requests(self) -> list[CapturedRequest]:
        """All of them: this API has no capability probe to filter out (#352).

        Present so every ASR fake answers the same question — the conformance
        case that counts requests must not have to know which adapter's fake it
        is holding.
        """
        return list(self.requests)

    def body(self) -> dict:
        payload = {
            "task": "transcribe",
            "language": self.language,
            "duration": self.duration,
            "text": " ".join(
                (seg.get("text") or "").strip() for seg in self.segments
            ).strip(),
            "segments": self.segments,
        }
        if not self.omit_words:
            payload["words"] = self.words
        return payload

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(_capture(request))
        if self.status_code == 429:
            headers = {"retry-after": self.retry_after} if self.retry_after else {}
            return httpx.Response(
                429,
                json={"error": {"message": "Rate limit reached", "type": "rate_limit"}},
                headers=headers,
            )
        if self.status_code != 200:
            return httpx.Response(self.status_code, text=self.error_body)
        return httpx.Response(200, json=self.body())


@dataclass
class AssemblyAiFake:
    """Upload, ask, fetch, delete (#1150). Answers ``processing`` *pending*
    times before the transcript is ready."""

    #: ``(text, start, end)`` in milliseconds, as they send them.
    words: list[tuple[str, int, int]] = field(
        default_factory=lambda: [
            ("The", 200, 400),
            ("dragon", 400, 900),
            ("sleeps.", 900, 1500),
            ("Quietly,", 3000, 3600),
            ("now.", 3600, 4000),
        ]
    )
    #: Accepted so one script fits every adapter; only an empty one matters.
    segments: list[dict] | None = None
    language: str = "en_us"
    #: The speaker of each word, for a request with ``speaker_labels``.
    voices: str = "AAABB"
    pending: int = 1
    upload_status: int = 200
    status_code: int = 200
    error_body: str = "the model is overloaded"
    retry_after: str | None = None
    #: What each question about a transcript answers before the scripted reply.
    poll_answers: list[object] = field(default_factory=list)
    failure: str | None = None
    delete_status: int = 200
    requests: list[CapturedRequest] = field(default_factory=list)
    _asked: dict[str, int] = field(default_factory=dict)

    def _named(self, method: str, ending: str) -> list[CapturedRequest]:
        return [
            r for r in self.requests if r.method == method and r.url.endswith(ending)
        ]

    @property
    def uploads(self) -> list[CapturedRequest]:
        return self._named("POST", "/v2/upload")

    @property
    def transcribe_requests(self) -> list[CapturedRequest]:
        return self._named("POST", "/v2/transcript")

    @property
    def deleted(self) -> list[str]:
        return [r.url.rsplit("/", 1)[1] for r in self.requests if r.method == "DELETE"]

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(_capture(request))
        path = request.url.path
        if request.method == "DELETE":
            return httpx.Response(self.delete_status, json={})
        if path == "/v2/upload":
            return httpx.Response(
                self.upload_status,
                json={"upload_url": f"https://up.invalid/{len(self.uploads)}"},
            )
        if request.method == "POST":
            if self.status_code != 200:
                headers = {"retry-after": self.retry_after} if self.retry_after else {}
                return httpx.Response(
                    self.status_code, text=self.error_body, headers=headers
                )
            handle = f"t{len(self.transcribe_requests)}"
            return httpx.Response(200, json={"id": handle, "status": "queued"})
        handle = path.rsplit("/", 1)[1]
        if self.poll_answers:
            answer = self.poll_answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return httpx.Response(answer, text="busy")
        self._asked[handle] = self._asked.get(handle, 0) + 1
        if self._asked[handle] <= self.pending:
            return httpx.Response(200, json={"id": handle, "status": "processing"})
        if self.failure:
            return httpx.Response(
                200, json={"id": handle, "status": "error", "error": self.failure}
            )
        words = [] if self.segments == [] else self.words
        asked = self.transcribe_requests[int(handle[1:]) - 1].json_body
        return httpx.Response(
            200,
            json={
                "id": handle,
                "status": "completed",
                "language_code": self.language,
                "speaker_labels": bool(asked.get("speaker_labels")),
                # A speaker nobody asked for, for the adapter to drop.
                "words": [
                    {
                        "text": text,
                        "start": start,
                        "end": end,
                        "confidence": 0.9,
                        "speaker": self.voices[i % len(self.voices)],
                    }
                    for i, (text, start, end) in enumerate(words)
                ],
            },
        )


@dataclass
class ConcurrencyProbe:
    """Wraps a fake and records how many requests were in flight at once.

    The handler is a coroutine — ``httpx.MockTransport`` awaits an awaitable
    result — and sleeps, so concurrent submissions genuinely overlap instead of
    completing instantly one after another. Without the sleep, "how many at
    once" would measure the event loop's scheduling rather than the adapter's
    behaviour, and would read as 1 no matter what the adapter did.
    """

    fake: WhisperFake
    delay: float = 0.02
    in_flight: int = 0
    max_in_flight: int = 0

    async def handler(self, request: httpx.Request) -> httpx.Response:
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            await asyncio.sleep(self.delay)
            return self.fake.handler(request)
        finally:
            self.in_flight -= 1


# ── The four LLM wire shapes ──────────────────────────────────────────────────


def llm_response_body(
    provider: str,
    text: str,
    *,
    prompt_tokens: int = 900,
    completion_tokens: int = 40,
    truncated: bool = False,
) -> dict:
    """A success body in *provider*'s own shape, with its own stop reason.

    Four providers report the same two facts — how many tokens, and why it
    stopped — in four different places. Building the bodies here, once, is what
    lets the conformance cases assert ``read_usage`` normalises them without
    each case knowing which provider it is running against.
    """
    if provider == "anthropic":
        return {
            "content": [{"type": "text", "text": text}],
            "usage": {
                "input_tokens": prompt_tokens,
                "output_tokens": completion_tokens,
            },
            "stop_reason": "max_tokens" if truncated else "end_turn",
        }
    if provider == "ollama":
        return {
            "response": text,
            "prompt_eval_count": prompt_tokens,
            "eval_count": completion_tokens,
            "done_reason": "length" if truncated else "stop",
        }
    # OpenAI and llama.cpp share the Chat Completions shape, which is also what
    # most gateways in front of either speak.
    return {
        "choices": [
            {
                "message": {"role": "assistant", "content": text},
                "finish_reason": "length" if truncated else "stop",
            }
        ],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
        },
    }


@dataclass
class LlmFake:
    """One provider's HTTP endpoint, scripted.

    ``text`` is what the model "returns"; the rest chooses the stop reason, the
    reported usage, and the status code. Requests are captured with their JSON
    body so a case can assert the schema was spelled into the request rather
    than merely accepted by ``apply_schema``.
    """

    provider: str
    text: str = '{"ok": true}'
    prompt_tokens: int = 900
    completion_tokens: int = 40
    truncated: bool = False
    status_code: int = 200
    error_body: str = "upstream model unavailable"
    requests: list[CapturedRequest] = field(default_factory=list)

    @property
    def last_request(self) -> CapturedRequest | None:
        return self.requests[-1] if self.requests else None

    @property
    def last_body(self) -> dict:
        last = self.last_request
        return (last.json_body if last else None) or {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(_capture(request))
        if self.status_code != 200:
            return httpx.Response(self.status_code, text=self.error_body)
        return httpx.Response(
            200,
            json=llm_response_body(
                self.provider,
                self.text,
                prompt_tokens=self.prompt_tokens,
                completion_tokens=self.completion_tokens,
                truncated=self.truncated,
            ),
        )
