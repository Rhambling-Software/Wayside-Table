"""A standard-library client for the same ``POST /transcribe`` the app uses.

Deliberately *not* ``app.providers.asr``. Two of the three callers here run in
the piper authoring container, which has neither the backend's dependencies nor
its configuration, and the third (marker screening) has to be runnable by
somebody re-authoring the scene years from now without standing up the app. So
this speaks the wire format directly, with urllib and a hand-built multipart
body.

The wire format is copied from ``app/providers/asr.py`` ->
``LocalWhisperProvider.submit``: multipart ``audio`` plus a form ``speaker``,
optional
``language``, optional ``initial_prompt``; the response is JSON with a
``segments`` list of ``{start, end, text}``. If that ever diverges, the marker
screening table stops describing the pipeline the tests exercise --
``tests/test_synthetic_session_scorers.py`` pins the field names against the
provider so the divergence is caught rather than discovered.
"""

from __future__ import annotations

import json
import mimetypes
import os
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path

DEFAULT_ENDPOINT_ENV = "QB_SYNTH_ASR_ENDPOINT"
DEFAULT_ENDPOINT = "http://10.3.0.28:8091"

# The field names this client sends and reads. Named so a test can assert them
# against the provider rather than trusting this docstring.
FORM_AUDIO_FIELD = "audio"
FORM_SPEAKER_FIELD = "speaker"
FORM_LANGUAGE_FIELD = "language"
RESPONSE_SEGMENTS_FIELD = "segments"


@dataclass(frozen=True)
class AsrSegment:
    start: float
    end: float
    text: str


@dataclass(frozen=True)
class AsrResponse:
    segments: tuple[AsrSegment, ...]
    language: str | None

    @property
    def text(self) -> str:
        """The segments joined the way ``audio_service.transcribe`` joins them."""
        return " ".join(s.text.strip() for s in self.segments if s.text.strip())


def endpoint_from_env() -> str:
    return os.environ.get(DEFAULT_ENDPOINT_ENV, DEFAULT_ENDPOINT).rstrip("/")


def _multipart(
    fields: dict[str, str], file_field: str, path: Path
) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    parts: list[bytes] = []
    for key, value in fields.items():
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{key}"\r\n\r\n'
                f"{value}\r\n"
            ).encode()
        )
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{file_field}"; '
            f'filename="{path.name}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode()
    )
    parts.append(path.read_bytes())
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def transcribe(
    wav_path: Path,
    *,
    speaker: str,
    endpoint: str | None = None,
    language: str | None = None,
    timeout: float = 900.0,
) -> AsrResponse:
    """Transcribe one WAV. Raises ``RuntimeError`` on any non-200."""
    base = (endpoint or endpoint_from_env()).rstrip("/")
    fields = {FORM_SPEAKER_FIELD: speaker}
    if language:
        fields[FORM_LANGUAGE_FIELD] = language
    body, content_type = _multipart(fields, FORM_AUDIO_FIELD, wav_path)
    request = urllib.request.Request(
        f"{base}/transcribe", data=body, headers={"Content-Type": content_type}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:  # pragma: no cover - server-dependent
        raise RuntimeError(
            f"Whisper service returned {exc.code}: {exc.read()[:200]!r}"
        ) from exc

    segments = tuple(
        AsrSegment(
            start=float(seg.get("start") or 0.0),
            end=float(seg.get("end") or 0.0),
            text=str(seg.get("text") or "").strip(),
        )
        for seg in payload.get(RESPONSE_SEGMENTS_FIELD, [])
        if str(seg.get("text") or "").strip()
    )
    language_out = payload.get("language") or payload.get("detected_language")
    return AsrResponse(
        segments=segments, language=str(language_out) if language_out else None
    )


def health(endpoint: str | None = None, timeout: float = 10.0) -> dict:
    base = (endpoint or endpoint_from_env()).rstrip("/")
    with urllib.request.urlopen(f"{base}/health", timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def is_reachable(endpoint: str | None = None, provider: str = "") -> bool:
    """Only the bundled server says so at ``/health``. Another one is asked by
    sending it the audio."""
    if provider and provider != "local_whisper":
        return True
    try:
        return bool(health(endpoint).get("model_loaded"))
    except Exception:
        return False
