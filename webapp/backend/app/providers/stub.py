"""A deterministic in-process ASR adapter (#359).

Two jobs, both of which need an adapter that is real code rather than a mock:

**It is the second adapter in the conformance suite.** A suite with one
implementation cannot tell a contract from a description of that
implementation. Every property #359 asserts — id passthrough, no speaker field,
monotonic words, declared limits enforced client side, vocabulary reaching the
request truncated — is checked against this adapter *and* against
:class:`~app.providers.asr.LocalWhisperProvider`, and the two differ on purpose
in the places the contract allows them to differ. This one declares
``word_timestamps=True``, spells vocabulary as keyterms, caps its input, and
(in its ``pending_polls`` form) completes asynchronously; the bundled server
does none of those. Between them, both sides of every branch in the contract
are exercised in CI with no network.

**It gives the eval harness a transcription source.** ``evals`` scores
summarisation against golden transcripts with a stub *LLM* provider today
(``evals/providers.py``); an end-to-end run that starts from audio needs an ASR
side that is equally deterministic, and this is it.

It is deliberately **not** registered in ``registry.ASR_PROVIDERS``. A provider
name an operator can select in Admin → Bot Settings that silently returns
invented text is a foot-gun of exactly the shape this milestone is trying to
remove — "the pipeline said it succeeded" is the failure mode, not the fix.
Tests and the eval harness import it directly, which costs one import and
cannot be reached by a misconfiguration.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from app.providers.asr import (
    AsrCapabilities,
    AsrJob,
    TranscriptionResult,
    VocabularyStyle,
    Word,
    enforce_input_limits,
    words_to_segments,
)

log = logging.getLogger(__name__)

#: What the stub "hears" when nobody scripts anything else. Two utterances so
#: that segment derivation has more than one run to work with.
DEFAULT_SCRIPT: tuple[str, ...] = (
    "the party crosses the rope bridge",
    "a troll waits in the ravine below",
)

#: Seconds per word, and the silence between scripted utterances. The gap is
#: comfortably wider than ``asr._SEGMENT_GAP_SECONDS`` (0.8 s) so each utterance
#: becomes its own derived segment — the stub's output shape should look like a
#: real one, not like a single undifferentiated run.
_WORD_SECONDS = 0.4
_UTTERANCE_GAP_SECONDS = 1.2


@dataclass
class StubRequest:
    """What the adapter was asked for. The stub's equivalent of a wire capture.

    A conformance case has to be able to assert that vocabulary *reached the
    provider*, truncated to the declared limit. For an HTTP adapter that is a
    form field on a captured request; for this one it is this record, so the
    suite can ask both adapters the same question.
    """

    track_id: str
    audio_path: Path
    audio_bytes: int
    language: str | None
    keyterms: tuple[str, ...] = ()
    vocabulary_offered: int = 0


@dataclass
class StubAsrProvider:
    """Transcribe without a model, a network, or a nondeterministic byte.

    ``pending_polls`` chooses which half of the submit/poll contract this
    instance exercises. Zero (the default) resolves on submit, like the bundled
    server. Anything higher returns an unresolved job and makes ``poll`` return
    ``None`` that many times first, which is how every managed ASR provider
    behaves and which — without this — no adapter in CI would exercise at all.
    """

    endpoint_url: str = ""
    api_key: str = ""
    script: tuple[str, ...] = DEFAULT_SCRIPT
    pending_polls: int = 0
    #: Deliberately small. Real limits exist to make the caller chunk (#350),
    #: and a limit no test can reach without generating a 25 MB fixture is a
    #: limit the suite would end up skipping. 1 MiB and 300 s are arbitrary but
    #: honestly enforced, which is the property being demonstrated.
    max_bytes: int = 1024 * 1024
    max_audio_seconds: float = 300.0
    max_vocabulary_terms: int = 8
    concurrency_limit: int | None = 4

    requests: list[StubRequest] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.capabilities = AsrCapabilities(
            name="stub",
            # The contract's other branch: words are *measured* here, so
            # nothing is interpolated and nothing is marked degraded. The
            # bundled server takes the opposite branch, so CI covers both.
            word_timestamps=True,
            vocabulary=VocabularyStyle.KEYTERMS,
            max_vocabulary_terms=self.max_vocabulary_terms,
            max_audio_seconds=self.max_audio_seconds,
            max_bytes=self.max_bytes,
            concurrency_limit=self.concurrency_limit,
            async_completion=self.pending_polls > 0,
        )
        self._remaining: dict[str, int] = {}

    @property
    def last_request(self) -> StubRequest | None:
        return self.requests[-1] if self.requests else None

    async def submit(
        self,
        *,
        track_id: str,
        audio_path: Path,
        language: str | None = None,
        vocabulary: tuple[str, ...] = (),
    ) -> AsrJob:
        enforce_input_limits(self.capabilities, audio_path)

        try:
            size = audio_path.stat().st_size
        except OSError:
            size = 0

        keyterms = tuple(vocabulary[: self.capabilities.max_vocabulary_terms or None])
        self.requests.append(
            StubRequest(
                track_id=track_id,
                audio_path=audio_path,
                audio_bytes=size,
                language=language,
                keyterms=keyterms,
                vocabulary_offered=len(vocabulary),
            )
        )

        result = self._transcribe(track_id, language)
        if self.pending_polls <= 0:
            return AsrJob(track_id=track_id, provider="stub", result=result)

        handle = f"stub-job-{len(self.requests)}"
        self._remaining[handle] = self.pending_polls
        return AsrJob(
            track_id=track_id,
            provider="stub",
            handle=handle,
            # Carried on the job rather than recomputed on poll, so the result
            # a caller eventually receives is byte-identical to the one submit
            # produced — an adapter whose answer changes between poll attempts
            # is a bug this stub must not model.
            metadata={"pending_result": result},
        )

    async def poll(self, job: AsrJob) -> TranscriptionResult | None:
        if job.result is not None:
            return job.result
        handle = job.handle or ""
        remaining = self._remaining.get(handle, 0)
        if remaining > 0:
            self._remaining[handle] = remaining - 1
            return None
        return job.metadata.get("pending_result")

    def _transcribe(self, track_id: str, language: str | None) -> TranscriptionResult:
        words: list[Word] = []
        cursor = 0.0
        for utterance in self.script:
            for token in utterance.split():
                words.append(
                    Word(
                        text=token,
                        start=round(cursor, 3),
                        end=round(cursor + _WORD_SECONDS, 3),
                        confidence=0.99,
                        interpolated=False,
                    )
                )
                cursor += _WORD_SECONDS
            cursor += _UTTERANCE_GAP_SECONDS

        return TranscriptionResult(
            track_id=track_id,
            words=tuple(words),
            # Derived, never asserted alongside the words. Same rule the real
            # adapters follow: a provider's own segmentation can disagree with
            # its words, so there is only one source of truth.
            segments=words_to_segments(tuple(words)),
            language=language or "en",
            degraded=(),
        )
