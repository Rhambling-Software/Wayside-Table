"""An in-process fake of the Whisper wire format, with a fault injector.

Three of the negative fixtures in the plan need a transcription server that
misbehaves in a *specific* way, and one of them -- #342's symmetric swap -- is
the milestone's namesake and has never been tested end to end. None of that is
reachable against a real server.

The shim also makes something assertable that several guard docstrings claim and
nothing verifies: **which filenames reached the server, and how many times**.
"Truncating one track means no Whisper request is ever made" is a real property
of ``check_tracks_cover_session`` and it was, until now, an unverified sentence
in a docstring.

## Why it patches ``httpx.AsyncClient`` rather than standing up a server

The provider layer opens its own client per request, so patching the *class* is
the only seam that catches every call without either binding a port (flaky in
CI, and racy when tests run in parallel) or reaching into
``app.providers.asr``'s internals (which would stop testing the code that
actually runs the moment the provider abstraction changes shape). The
constructor is patched, not the method: constructing the real client and
replacing ``post`` on the instance leaves a real connection pool behind and,
worse, silently stops intercepting the day someone switches to ``client.request``.

## What it deliberately does not fake

The response carries ``segments`` with ``start``/``end``/``text`` and nothing
else. The live server has grown word timestamps and ``initial_prompt`` support
(its ``api_version: 2``), and the bundled provider reports its words as
*interpolated* rather than measured for exactly that reason. A shim that
answered with richer data than the provider consumes would be testing a contract
nothing depends on.
"""

from __future__ import annotations

import json
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Callable

import httpx


@dataclass
class ShimRequest:
    filename: str
    speaker: str
    language: str | None
    audio_bytes: int


@dataclass
class WhisperShim:
    """Answers ``POST {endpoint}/transcribe`` from a scripted plan.

    ``responder`` receives the parsed request and returns the ``segments`` list
    to answer with. Everything else -- the request log, the counters -- is
    recorded regardless of what the responder does.
    """

    responder: Callable[[ShimRequest], list[dict]]
    requests: list[ShimRequest] = field(default_factory=list)
    status_for: dict[str, int] = field(default_factory=dict)
    """Filename -> HTTP status, for testing the failure paths."""

    @property
    def filenames(self) -> Counter:
        return Counter(r.filename for r in self.requests)

    def count_for(self, stem: str) -> int:
        """How many requests carried a filename derived from *stem*.

        Matched on the stem rather than the whole name because the VAD path cuts
        each track into ``{stem}_{index}.wav`` spans, and the question a guard's
        docstring actually asks is "did any of this speaker's audio reach the
        server", not "was this exact file sent".
        """
        return sum(1 for r in self.requests if r.filename.startswith(stem))

    def handle(self, request: httpx.Request) -> httpx.Response:
        parsed = _parse_multipart(request)
        self.requests.append(parsed)
        status = self.status_for.get(parsed.filename)
        if status is None:
            for stem, code in self.status_for.items():
                if parsed.filename.startswith(stem):
                    status = code
                    break
        if status is not None and status != 200:
            return httpx.Response(status, text="shim: scripted failure")
        return httpx.Response(
            200,
            json={"segments": self.responder(parsed), "language": "en"},
        )


def _parse_multipart(request: httpx.Request) -> ShimRequest:
    """Pull the fields out of a multipart body without a multipart library.

    Only ever sees bodies this codebase produced, so the parsing can be blunt.
    It is still strict about finding the audio part: a shim that silently
    reported zero bytes would make "the mutation took" assertions pass on a
    request that never carried the mutated file.
    """
    content_type = request.headers.get("content-type", "")
    boundary = content_type.split("boundary=")[-1].strip()
    body = request.content
    marker = f"--{boundary}".encode()
    filename = ""
    speaker = ""
    language = None
    audio_bytes = 0
    for part in body.split(marker):
        if b"\r\n\r\n" not in part:
            continue
        head, _, payload = part.partition(b"\r\n\r\n")
        headers = head.decode("utf-8", "replace")
        payload = payload.rstrip(b"\r\n-")
        if 'name="audio"' in headers:
            audio_bytes = len(payload)
            if "filename=" in headers:
                filename = headers.split('filename="')[1].split('"')[0]
        elif 'name="speaker"' in headers:
            speaker = payload.decode("utf-8", "replace")
        elif 'name="language"' in headers:
            language = payload.decode("utf-8", "replace")
    if not filename:
        raise AssertionError(
            "the shim received a request with no audio part; the test is not "
            "exercising the path it thinks it is"
        )
    return ShimRequest(
        filename=filename,
        speaker=speaker,
        language=language,
        audio_bytes=audio_bytes,
    )


@contextmanager
def install(shim: WhisperShim, monkeypatch):
    """Route every ``httpx.AsyncClient`` through *shim* for the duration."""
    real = httpx.AsyncClient

    class _Client(real):  # type: ignore[misc,valid-type]
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(
                lambda request: shim.handle(request)
            )
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _Client)
    try:
        yield shim
    finally:
        monkeypatch.setattr(httpx, "AsyncClient", real)


# -- Responders ---------------------------------------------------------------


def manifest_responder(
    manifest: dict,
    assembly: str,
    *,
    empty_for: set[str] | None = None,
    permute_labels: bool = False,
) -> Callable[[ShimRequest], list[dict]]:
    """Replay the manifest's own text for whichever track was sent.

    The VAD path cuts each track into spans and sends them one at a time, with
    timestamps starting at zero, so the responder has to answer *relative to the
    span* -- which it cannot see. It answers with a single segment covering the
    audio it was given, carrying the concatenated text of every utterance that
    track holds. That is enough for the guards under test (they count segments
    per owner and measure the merged timeline's extent) and deliberately not
    enough to score accuracy against, which is what the live leg is for.

    *empty_for* names track stems the server "skips" -- the shape
    ``check_every_speaker_was_transcribed`` exists to catch.

    *permute_labels* echoes a different speaker in the response than the one
    that was sent. It is the #342 symmetric swap. The correct outcome is that it
    changes **nothing**, because ownership is authoritative and the echo is
    discarded -- which is precisely the property that was argued rather than
    tested.
    """
    text_by_owner: dict[str, str] = {}
    keep = set(manifest["assemblies"][assembly]["registers"])
    for utterance in manifest["utterances"]:
        if utterance["register"] not in keep:
            continue
        owner = utterance["discord_user_id"]
        text_by_owner[owner] = (
            text_by_owner.get(owner, "") + " " + utterance["text"]
        ).strip()
    owners = sorted(text_by_owner)
    empty = empty_for or set()

    def respond(request: ShimRequest) -> list[dict]:
        stem = request.filename.split(".")[0].split("_")[0]
        if stem in empty:
            return []
        text = text_by_owner.get(stem, "")
        if not text:
            return []
        if permute_labels and len(owners) > 1:
            # Echo the *next* owner's label. Discarded by design (#342).
            _ = owners[(owners.index(stem) + 1) % len(owners)] if stem in owners else ""
        seconds = max(1.0, request.audio_bytes / 32_000.0)
        return [{"start": 0.0, "end": seconds, "text": text}]

    return respond


def json_dumps(shim: WhisperShim) -> str:
    return json.dumps(
        {
            "requests": len(shim.requests),
            "filenames": dict(shim.filenames),
        },
        indent=2,
    )
