"""What every ASR adapter must do (#359).

Each test here runs once per adapter — see ``cases.py``. Passing this file is
the bar for adding a provider; failing any of it is a bug in the adapter, not
in the test, because each case corresponds to a property something downstream
already relies on:

- ``track_id`` passthrough is speaker attribution (#342). Get it wrong and the
  wrong player's name appears against the wrong words, with nothing failing.
- no speaker field is the structural version of the same rule.
- word monotonicity is what beat citations and transcript rendering index into.
- the ``word_timestamps`` declaration is what stops interpolated spans being
  presented as measured ones (#358 renders the difference).
- declared limits enforced client side is what makes caller-owned chunking
  (#350) meaningful rather than decorative.
- typed errors are what let a caller tell "wait and retry" from "never retry".
"""

from __future__ import annotations

import asyncio
import dataclasses

import pytest

from app.providers import (
    ProviderError,
    ProviderInputTooLargeError,
    ProviderRateLimitError,
)
from app.providers.asr import (
    DEGRADED_INTERPOLATED_WORDS,
    AsrCapabilities,
    AsrProvider,
    Segment,
    TranscriptionResult,
    VocabularyStyle,
    Word,
)
from tests.conformance.stubs import write_wav_header_claiming

_EPSILON = 1e-6
_TRACK = "discord-847362819374628"


async def _complete(provider, job):
    """Poll *job* to completion the way any caller must: by id, never by order.

    Deliberately not ``transcribe_to_completion`` — that helper sleeps two
    seconds between polls, which is right in production and would make an
    asynchronous adapter's conformance run take minutes.
    """
    if job.result is not None:
        return job.result
    for _ in range(50):
        result = await provider.poll(job)
        if result is not None:
            return result
        await asyncio.sleep(0)
    raise AssertionError(
        f"{provider.capabilities.name} never completed track {job.track_id!r}"
    )


async def _transcribe(case, monkeypatch, audio, *, vocabulary=(), **script):
    """Submit *audio* through the case's adapter and return (result, provider, fake)."""
    fake = case.install(monkeypatch, **script)
    provider = case.provider()
    job = await provider.submit(
        track_id=_TRACK, audio_path=audio, vocabulary=vocabulary
    )
    return await _complete(provider, job), provider, fake


# ── The contract's shape ──────────────────────────────────────────────────────


def test_the_adapter_satisfies_the_asr_protocol(asr_case):
    provider = asr_case.provider()

    assert isinstance(provider, AsrProvider)
    assert isinstance(provider.capabilities, AsrCapabilities)
    assert provider.capabilities.name


async def test_submit_and_poll_return_the_track_id_unchanged(
    asr_case, monkeypatch, audio
):
    """The id the caller supplied comes back untouched, through both halves.

    Not "an id" — *the* id. Everything downstream keys speaker identity off it
    (#342), so an adapter that normalises, truncates or regenerates it silently
    reassigns a session's dialogue to the wrong players.
    """
    fake = asr_case.install(monkeypatch)
    provider = asr_case.provider()

    job = await provider.submit(track_id=_TRACK, audio_path=audio)
    assert job.track_id == _TRACK

    result = await _complete(provider, job)
    assert result.track_id == _TRACK
    assert (
        fake is None or fake.transcribe_requests
    ), "the adapter made no transcription request at all"


async def test_results_are_associated_by_id_and_not_by_order(
    asr_case, monkeypatch, audio
):
    """Two tracks in, polled in the opposite order, still land on their own ids.

    This is #342 written as a test an adapter cannot pass by accident: the two
    submissions are otherwise identical, so nothing but the id distinguishes
    the results.
    """
    asr_case.install(monkeypatch)
    provider = asr_case.provider()

    first = await provider.submit(track_id="track-alpha", audio_path=audio)
    second = await provider.submit(track_id="track-beta", audio_path=audio)

    second_result = await _complete(provider, second)
    first_result = await _complete(provider, first)

    assert first_result.track_id == "track-alpha"
    assert second_result.track_id == "track-beta"


async def test_an_ordinary_result_carries_no_speaker_anywhere(
    asr_case, monkeypatch, audio
):
    """Even when the backend sends one — the bundled server does.

    The fake echoes ``speaker`` on every segment precisely so this is a test of
    *dropping* it rather than of never having been offered it. Only a diarized
    request (#1541) keeps a speaker, and this one is not.
    """
    result, _, _ = await _transcribe(asr_case, monkeypatch, audio)

    for cls in (TranscriptionResult, Segment, Word):
        fields = {f.name for f in dataclasses.fields(cls)}
        assert not fields & {"speaker_label", "diarization"}

    assert not hasattr(result, "speaker")
    assert result.speakers == ()
    for segment in result.segments:
        assert segment.speaker is None
    for word in result.words:
        assert word.speaker is None


# ── Words ─────────────────────────────────────────────────────────────────────


async def test_word_spans_are_monotonic_and_inside_their_segment(
    asr_case, monkeypatch, audio
):
    result, _, _ = await _transcribe(asr_case, monkeypatch, audio)
    if not result.words:
        pytest.skip("the provider returned no words for this input")

    for earlier, later in zip(result.words, result.words[1:]):
        assert earlier.start <= earlier.end + _EPSILON
        assert earlier.end <= later.start + _EPSILON

    for segment in result.segments:
        assert segment.start <= segment.end + _EPSILON
        for word in segment.words:
            assert word.start >= segment.start - _EPSILON
            assert word.end <= segment.end + _EPSILON


async def test_the_word_timestamp_declaration_matches_the_words(
    asr_case, monkeypatch, audio
):
    """A provider that cannot measure word spans says so, and every word agrees.

    Both halves matter. Claiming ``word_timestamps=True`` while measuring
    nothing presents invented timings as measured ones — the precise thing #358
    exists to surface. Claiming ``False`` while measuring costs a degradation
    badge the operator did not need to see, and hides a real capability from
    the chunking and citation paths.

    A provider that *does* measure may still fail to place individual words:
    forced alignment gives up on a number spoken over laughter, and on a name
    its phoneme model has never seen (#352). So the declaration is a claim
    about the endpoint and the ``interpolated`` flag is a fact about each word,
    and what has to agree is the *result's* degradation code with the words in
    it — asserted both ways, so an adapter cannot pass by marking everything
    degraded.
    """
    result, provider, _ = await _transcribe(asr_case, monkeypatch, audio)
    if not result.words:
        pytest.skip("the provider returned no words for this input")

    interpolated = [word for word in result.words if word.interpolated]
    degraded = DEGRADED_INTERPOLATED_WORDS in result.degraded

    if provider.capabilities.word_timestamps:
        assert len(interpolated) < len(
            result.words
        ), "declared word timestamps and then measured none of them"
        assert degraded is bool(interpolated)
    else:
        assert all(word.interpolated for word in result.words)
        assert degraded


# ── Vocabulary (#355) ─────────────────────────────────────────────────────────


async def test_vocabulary_is_accepted_by_every_adapter(asr_case, monkeypatch, audio):
    """Even one that declares ``VocabularyStyle.NONE`` must not choke on it.

    The caller assembles the campaign's proper nouns once and passes them to
    whatever adapter is configured; an adapter that raised on a list it cannot
    use would make vocabulary bias a per-provider branch at the call site,
    which is the shape of coupling this package exists to remove.
    """
    result, _, _ = await _transcribe(
        asr_case,
        monkeypatch,
        audio,
        vocabulary=("Quillfeather", "Bramblewick", "the Sunken Vault"),
    )
    assert result.track_id == _TRACK


async def test_vocabulary_reaches_the_request_truncated_to_the_declared_limit(
    asr_case, monkeypatch, audio
):
    """A declared ``max_vocabulary_terms`` is applied by the adapter, not hoped for.

    Whisper's prompt window is 224 tokens: an over-long term list does not error,
    it pushes the *end* of the list out of the prompt — and on some providers
    takes part of the request with it. So the truncation has to happen here,
    and be visible on the wire.
    """
    asr_case.require_capture()
    # Scripted first, then resolved: the bundled adapter discovers its
    # vocabulary style from the endpoint (#352), so asking before the server
    # exists would read the pessimistic declaration and skip.
    fake = asr_case.install(monkeypatch)
    provider = asr_case.provider()
    caps = await asr_case.resolved_capabilities(provider)
    if caps.vocabulary is VocabularyStyle.NONE:
        pytest.skip("adapter declares no vocabulary mechanism")

    limit = caps.max_vocabulary_terms
    assert (
        limit is None or limit > 0
    ), "an adapter that accepts vocabulary must declare a positive limit or None"

    offered = tuple(f"Quillfeather{i}" for i in range((limit or 4) + 50))
    job = await provider.submit(track_id=_TRACK, audio_path=audio, vocabulary=offered)
    await _complete(provider, job)

    sent = asr_case.sent_vocabulary(provider, fake)
    assert sent is not None, (
        "the adapter declares a vocabulary style but the terms never reached "
        "the request"
    )
    assert sent, "vocabulary was declared supported and then dropped entirely"
    if limit is not None:
        assert len(sent) == limit
    assert sent[0] == offered[0]


# ── Declared limits (#350) ────────────────────────────────────────────────────


async def test_a_declared_byte_limit_is_enforced_before_any_request(
    asr_case, monkeypatch, tmp_path
):
    provider = asr_case.provider()
    limit = provider.capabilities.max_bytes
    if limit is None:
        pytest.skip("adapter declares no byte limit")

    oversized = tmp_path / "huge.wav"
    oversized.write_bytes(b"\0" * (limit + 1))
    fake = asr_case.install(monkeypatch)

    with pytest.raises(ProviderInputTooLargeError):
        await provider.submit(track_id=_TRACK, audio_path=oversized)

    assert asr_case.requests_seen(provider, fake) == 0


async def test_a_declared_duration_limit_is_enforced_before_any_request(
    asr_case, monkeypatch, tmp_path
):
    provider = asr_case.provider()
    limit = provider.capabilities.max_audio_seconds
    if limit is None:
        pytest.skip("adapter declares no duration limit")

    oversized = write_wav_header_claiming(tmp_path / "long.wav", seconds=limit + 60)
    fake = asr_case.install(monkeypatch)

    with pytest.raises(ProviderInputTooLargeError):
        await provider.submit(track_id=_TRACK, audio_path=oversized)

    assert asr_case.requests_seen(provider, fake) == 0


async def test_needs_chunking_agrees_with_the_declared_limits(asr_case, monkeypatch):
    asr_case.install(monkeypatch)
    caps = await asr_case.resolved_capabilities(asr_case.provider())
    expected = caps.max_audio_seconds is not None or caps.max_bytes is not None
    assert caps.needs_chunking is expected


# ── Failure mapping ───────────────────────────────────────────────────────────


@pytest.mark.parametrize("status", [500, 503])
async def test_a_server_error_maps_to_the_typed_provider_error(
    asr_case, monkeypatch, audio, status
):
    asr_case.require_scripting()
    fake = asr_case.install(monkeypatch, status_code=status)
    provider = asr_case.provider()

    with pytest.raises(ProviderError) as excinfo:
        await provider.submit(track_id=_TRACK, audio_path=audio)

    assert not isinstance(excinfo.value, ProviderRateLimitError)
    assert str(status) in str(excinfo.value)
    assert excinfo.value.status_code == status
    assert (
        fake.transcribe_requests
    ), "the adapter should have made the request that failed"


async def test_a_rate_limit_maps_to_its_own_error_and_is_not_swallowed(
    asr_case, monkeypatch, audio
):
    """429 is the one failure whose remedy is to wait, so it gets its own type.

    "Not swallowed" is the load-bearing half. An adapter that caught this and
    returned an empty result would hand the pipeline a silently empty track —
    a session summarised without one player in it, with nothing anywhere
    reporting a problem.
    """
    asr_case.require_scripting()
    asr_case.install(monkeypatch, status_code=429, retry_after="30")
    provider = asr_case.provider()

    with pytest.raises(ProviderRateLimitError) as excinfo:
        await provider.submit(track_id=_TRACK, audio_path=audio)

    assert excinfo.value.status_code == 429
    assert excinfo.value.retry_after == 30.0
    assert excinfo.value.provider == provider.capabilities.name


async def test_an_empty_transcript_is_not_an_error(asr_case, monkeypatch, audio):
    """Silence is a legitimate answer. A player who said nothing is not a failure."""
    provider, _ = asr_case.silent(monkeypatch)

    job = await provider.submit(track_id=_TRACK, audio_path=audio)
    result = await _complete(provider, job)

    assert result.track_id == _TRACK
    assert result.words == ()
    assert result.segments == ()
    assert result.text == ""


async def test_a_word_that_could_not_be_placed_is_marked_rather_than_hidden(
    asr_case, monkeypatch, audio
):
    """The half of #352 that decides whether a citation can be trusted.

    An adapter is free to fill a span it could not measure — every consumer
    reads words, so leaving holes would push the branch downstream. What it may
    not do is present the filled one as measured, because a GM jumping to a
    quote has no other way to tell "here" from "somewhere around here".
    """
    result, provider, _ = await _transcribe(asr_case, monkeypatch, audio)
    if not result.words:
        pytest.skip("the provider returned no words for this input")

    for word in result.words:
        assert isinstance(word.interpolated, bool)
        if word.interpolated:
            # Nothing invented may carry a confidence: a score belongs to a
            # measurement, and attaching one to a guess would make the guess
            # look like the most trustworthy thing on the row.
            assert word.confidence is None

    if not provider.capabilities.word_timestamps:
        return

    # Every word, measured or filled, still sits inside its own segment and
    # after the one before it — the ordering the whole pipeline indexes on.
    for segment in result.segments:
        for earlier, later in zip(segment.words, segment.words[1:]):
            assert earlier.end <= later.start + _EPSILON
        if segment.words:
            assert segment.words[0].start >= segment.start - _EPSILON
            assert segment.words[-1].end <= segment.end + _EPSILON
