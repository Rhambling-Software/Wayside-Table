"""AssemblyAI's transcription of recorded audio (#1150).

Unlike the other two adapters this one is asynchronous: the audio is uploaded,
a transcript is asked for, and the answer is fetched when it is ready. Read
2026-12-30 from AssemblyAI's own reference (``openapi.yaml`` and the pages
under ``docs/pre-recorded-audio``):

- ``POST /v2/upload`` takes the raw bytes and answers ``upload_url``.
- ``POST /v2/transcript`` takes ``audio_url``, ``speech_models`` (a list),
  ``keyterms_prompt``, ``language_code`` or ``language_detection``.
- ``GET /v2/transcript/{id}`` answers ``status`` (``queued``, ``processing``,
  ``completed``, ``error``) and ``words`` with ``start``/``end`` in
  milliseconds. It may be asked 60 times a minute for each transcript.
- ``DELETE /v2/transcript/{id}`` removes the transcript's text and the audio
  that was uploaded for it.
- The key is the whole ``Authorization`` header, with no ``Bearer``.

**Nothing is left there.** They keep a transcript for weeks unless told
otherwise, so each one is deleted as soon as its words are read, or as soon as
it has failed. Whether they may train on what is sent is a switch in the
account, not in the API: ``docs/OPERATIONS.md`` tells the administrator to turn
it off.

**Clips are joined.** A session is hundreds of clips of a few seconds. Here each
would be an upload, a wait and a deletion, and the model would hear it without
what came before. ``joins_clips`` asks the caller to send a track's speech as
one file (``audio_service``).
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from pathlib import Path

import httpx

from app.providers.asr import (
    AsrCapabilities,
    AsrJob,
    Segment,
    TranscriptionResult,
    VocabularyStyle,
    Word,
    _transcribe_timeout,
    enforce_input_limits,
    retry_after_seconds,
    words_to_segments,
)
from app.providers.errors import ProviderError, ProviderRateLimitError
from app.services.guarded_http import ai_client

log = logging.getLogger(__name__)

DEFAULT_MODEL = "assemblyai-stt-3-7"

#: They take 1,000 for the newest model and 200 for the one before it.
MAX_VOCABULARY_TERMS = 200
#: A longer name is left out: they refuse the whole request for one.
MAX_WORDS_IN_A_TERM = 6

_CHUNK_BYTES = 1024 * 1024
_DELETE_ATTEMPTS = 3


def _language(value: str | None) -> str | None:
    """``en`` for ``en_us``: the rest of the app speaks two-letter codes."""
    code = (value or "").strip().lower().replace("-", "_").split("_", 1)[0]
    return code or None


def _words(raw: list[dict], *, diarized: bool) -> tuple[Word, ...]:
    """Their words in seconds, in order, none ending after the next begins.

    A speaker is kept only where one was asked for (#342)."""
    spans = sorted(
        (
            (int(w["start"]) / 1000, int(w["end"]) / 1000, w)
            for w in raw
            if str(w.get("text") or "").strip()
        ),
        key=lambda item: item[:2],
    )
    words = []
    for index, (start, end, word) in enumerate(spans):
        if index + 1 < len(spans):
            end = min(end, spans[index + 1][0])
        words.append(
            Word(
                text=str(word["text"]).strip(),
                start=start,
                end=max(start, end),
                confidence=word.get("confidence"),
                speaker=word.get("speaker") if diarized else None,
            )
        )
    return tuple(words)


def _voices(segments: tuple[Segment, ...]) -> tuple[dict, ...]:
    """What each voice said in all, as the bundled server reports it.

    ``spread`` is that server's measure of a voice that may be two people. They
    have none, so a GM isn't warned of one."""
    voices: dict[str, dict] = {}
    before = None
    for segment in segments:
        if not segment.speaker:
            continue
        voice = voices.setdefault(
            segment.speaker,
            {"speaker": segment.speaker, "seconds": 0.0, "turns": 0, "spread": None},
        )
        voice["seconds"] += segment.end - segment.start
        voice["turns"] += segment.speaker != before
        before = segment.speaker
    return tuple(voices.values())


async def _chunks(path: Path) -> AsyncIterator[bytes]:
    with path.open("rb") as file:
        while chunk := file.read(_CHUNK_BYTES):
            yield chunk


class AssemblyAiProvider:
    def __init__(
        self,
        endpoint_url: str,
        api_key: str = "",
        model: str = "",
        *,
        campaign_address: bool = False,
    ) -> None:
        self.endpoint_url = (endpoint_url or "").rstrip("/").removesuffix("/v2")
        self.campaign_address = campaign_address
        self.api_key = api_key
        self.model = (model or "").strip()
        self.capabilities = AsrCapabilities(
            name="assemblyai",
            word_timestamps=True,
            vocabulary=VocabularyStyle.KEYTERMS,
            max_vocabulary_terms=MAX_VOCABULARY_TERMS,
            async_completion=True,
            # Past what an account may run at once they queue it themselves.
            enforces_own_rate_limit=True,
            joins_clips=True,
            diarization=True,
        )

    def resolve_model(self) -> str:
        return self.model or DEFAULT_MODEL

    # ── The contract ─────────────────────────────────────────────────────────

    async def submit(
        self,
        *,
        track_id: str,
        audio_path: Path,
        language: str | None = None,
        vocabulary: tuple[str, ...] = (),
        diarize: bool = False,
    ) -> AsrJob:
        enforce_input_limits(self.capabilities, audio_path)
        terms = [t for t in vocabulary if len(t.split()) <= MAX_WORDS_IN_A_TERM]
        terms = terms[:MAX_VOCABULARY_TERMS]
        body: dict[str, object] = {
            "speech_models": [self.resolve_model()],
            # "Um" and "uh". Whisper leaves them out too.
            "disfluencies": False,
        }
        if known := _language(language):
            body["language_code"] = known
        else:
            body["language_detection"] = True
            # Silence is an empty transcript, not a failure.
            body["language_detection_options"] = {"on_no_speech_detected": "fallback"}
        if terms:
            body["keyterms_prompt"] = terms
        if diarize:
            # One microphone for the whole table (#1541). How many people is
            # left to them: a wrong number makes it worse.
            body["speaker_labels"] = True

        # The count and never the terms: they are the players' own names.
        log.info(
            "ASR submit: provider=%s track_id=%r model=%s vocabulary_terms=%d",
            self.capabilities.name,
            track_id,
            self.resolve_model(),
            len(terms),
        )
        async with self._client() as client:
            sent = await client.post(
                self._url("upload"),
                headers={
                    **self._headers(),
                    "Content-Type": "application/octet-stream",
                    "Content-Length": str(audio_path.stat().st_size),
                },
                content=_chunks(audio_path),
            )
            self._raise_for_status(sent)
            body["audio_url"] = sent.json()["upload_url"]
            try:
                asked = await client.post(
                    self._url("transcript"), headers=self._headers(), json=body
                )
                self._raise_for_status(asked)
            except Exception:
                # A file that no transcript was made from can't be deleted.
                log.error(
                    "AssemblyAI has a file of track %r that wasn't used, and it can't "
                    "be deleted from here.",
                    track_id,
                )
                raise
        return AsrJob(
            track_id=track_id,
            provider=self.capabilities.name,
            handle=str(asked.json()["id"]),
        )

    async def poll(self, job: AsrJob) -> TranscriptionResult | None:
        if job.result is not None:
            return job.result
        url = self._url(f"transcript/{job.handle}")
        async with self._client() as client:
            try:
                resp = await client.get(url, headers=self._headers())
            except httpx.TransportError as exc:
                # The transcript is still being made and will be paid for, so a
                # question that got lost is asked again and not started over.
                log.warning("ASR poll of %r: %s", job.track_id, type(exc).__name__)
                return None
            if resp.status_code == 429 or resp.status_code >= 500:
                log.warning("ASR poll of %r: HTTP %d", job.track_id, resp.status_code)
                return None
            self._raise_for_status(resp)
            data = resp.json()
            status = data.get("status")
            if status not in ("completed", "error"):
                return None
            try:
                if status == "error":
                    raise ProviderError(
                        f"{self.capabilities.name} could not transcribe the audio: "
                        f"{str(data.get('error') or 'no reason given')[:200]}",
                        provider=self.capabilities.name,
                    )
                # Only an answer to a request for speakers has ``utterances``.
                diarized = bool(data.get("speaker_labels") or data.get("utterances"))
                words = _words(data.get("words") or [], diarized=diarized)
            finally:
                await self._delete(client, job)
        segments = words_to_segments(words)
        job.result = TranscriptionResult(
            track_id=job.track_id,
            words=words,
            segments=segments,
            speakers=_voices(segments),
            language=_language(data.get("language_code")),
        )
        log.info(
            "ASR complete: provider=%s track_id=%r segments=%d words=%d",
            self.capabilities.name,
            job.track_id,
            len(job.result.segments),
            len(words),
        )
        return job.result

    async def discard(self, job: AsrJob) -> None:
        """Remove what is there for a job nobody waits for any more. Nothing to
        do for one :meth:`poll` has already removed."""
        if job.handle:
            async with self._client() as client:
                await self._delete(client, job)

    # ── Wire handling ────────────────────────────────────────────────────────

    def _client(self) -> httpx.AsyncClient:
        return ai_client(
            timeout=_transcribe_timeout(), campaign_address=self.campaign_address
        )

    def _url(self, path: str) -> str:
        return f"{self.endpoint_url}/v2/{path}"

    def _headers(self) -> dict[str, str]:
        return {"Authorization": self.api_key} if self.api_key else {}

    async def _delete(self, client: httpx.AsyncClient, job: AsrJob) -> None:
        """Remove the transcript and its audio there. A deletion that fails is
        reported, with the id to remove it by, and never loses the words."""
        url = self._url(f"transcript/{job.handle}")
        why = ""
        for _ in range(_DELETE_ATTEMPTS):
            try:
                resp = await client.delete(url, headers=self._headers())
            except httpx.TransportError as exc:
                why = type(exc).__name__
                continue
            if resp.status_code in (200, 204, 404):
                job.handle = ""
                return
            why = f"HTTP {resp.status_code}"
        log.error(
            "The transcript %s of %r couldn't be deleted at %s (%s). It stays there "
            "until their own time limit.",
            job.handle,
            job.track_id,
            self.capabilities.name,
            why,
        )

    def _raise_for_status(self, resp: httpx.Response) -> None:
        if resp.status_code == 200:
            return
        name = self.capabilities.name
        if resp.status_code == 429:
            raise ProviderRateLimitError(
                f"{name} rate-limited the request (429). Retry after a delay.",
                provider=name,
                retry_after=retry_after_seconds(resp.headers.get("retry-after")),
            )
        raise ProviderError(
            f"{name} returned {resp.status_code}: {resp.text[:200]}",
            provider=name,
            status_code=resp.status_code,
        )
