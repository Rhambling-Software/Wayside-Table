"""The OpenAI-compatible ASR adapter's own behaviour (#128, #350).

The fifteen properties every adapter must have are asserted once, for all
adapters, in ``tests/conformance`` — this adapter is a case there and passes
them. What is left is what is specific to *this* wire format, and it is the
part a conformance suite cannot reach:

- the request really carries ``response_format=verbose_json`` and both
  ``timestamp_granularities[]`` values, because without them the response has
  no timings at all and every quote citation in the product becomes an estimate
  with nothing reporting it;
- the model is defaulted per host, and refused with a message naming the
  setting when it cannot be;
- a server that returns no ``words`` degrades rather than fails;
- ``language`` is a code on the way out and a name on the way back, and the
  pipeline feeds one straight into the other.

No live call is made here or anywhere in this branch: there is no OpenAI or
Groq key in this environment. Every response below is the documented
``verbose_json`` shape, served by ``tests/conformance/stubs.py`` through an
``httpx.MockTransport``, so what is proven is that the adapter handles the
documented format.
"""

from __future__ import annotations

import pytest

from app.providers import (
    ProviderError,
    ProviderInputTooLargeError,
    ProviderRateLimitError,
)
from app.providers.asr import DEGRADED_INTERPOLATED_WORDS, VocabularyStyle
from app.providers.asr_openai import (
    MAX_REQUEST_BYTES,
    MAX_VOCABULARY_TERMS,
    AsrModelNotConfigured,
    OpenAiCompatibleAsrProvider,
    default_model_for,
    transcription_url,
)
from app.providers.registry import resolve_asr_provider, sniff_asr_provider
from tests.conformance.stubs import (
    OpenAiTranscriptionFake,
    install_transport,
    write_silence_wav,
)

TRACK = "discord-847362819374628"


@pytest.fixture
def audio(tmp_path):
    return write_silence_wav(tmp_path / "track.wav", seconds=1.0)


def _provider(url="https://api.groq.com/openai/v1", **kwargs):
    return OpenAiCompatibleAsrProvider(url, "sk-test", **kwargs)


async def _submit(provider, audio, monkeypatch, **script):
    fake = OpenAiTranscriptionFake(**script)
    install_transport(monkeypatch, fake.handler)
    job = await provider.submit(track_id=TRACK, audio_path=audio, **{})
    return job, fake


# ── The URL, which operators write three different ways ───────────────────────


@pytest.mark.parametrize(
    "configured,expected",
    [
        (
            "https://api.openai.com",
            "https://api.openai.com/v1/audio/transcriptions",
        ),
        (
            "https://api.openai.com/v1",
            "https://api.openai.com/v1/audio/transcriptions",
        ),
        (
            "https://api.openai.com/v1/",
            "https://api.openai.com/v1/audio/transcriptions",
        ),
        # Groq's base genuinely contains ``/openai/v1``. Appending a second
        # ``/v1`` is the mistake this function exists to prevent.
        (
            "https://api.groq.com/openai/v1",
            "https://api.groq.com/openai/v1/audio/transcriptions",
        ),
        # A gateway that routes on the full path, given in full.
        (
            "https://gw.example.test/v1/audio/transcriptions",
            "https://gw.example.test/v1/audio/transcriptions",
        ),
    ],
)
def test_the_transcription_url_accepts_every_reasonable_base(configured, expected):
    assert transcription_url(configured) == expected


# ── The model ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://api.openai.com/v1", "whisper-1"),
        ("https://api.groq.com/openai/v1", "whisper-large-v3-turbo"),
        ("https://eu.api.openai.com/v1", "whisper-1"),
        ("https://whisper.mydomain.test/v1", ""),
        # Host-matched, not substring-matched: the pre-#351 style of guess would
        # read this as OpenAI on the strength of a query string.
        ("https://gw.example.test/v1?upstream=api.openai.com", ""),
    ],
)
def test_the_model_default_is_matched_on_the_host(url, expected):
    assert default_model_for(url) == expected


async def test_a_blank_model_on_a_known_host_sends_that_hosts_default(
    audio, monkeypatch
):
    provider = _provider("https://api.openai.com/v1")
    _, fake = await _submit(provider, audio, monkeypatch)

    assert fake.last_request.fields["model"] == "whisper-1"


async def test_an_explicit_model_wins_over_the_host_default(audio, monkeypatch):
    provider = _provider("https://api.openai.com/v1", model="gpt-4o-transcribe")
    _, fake = await _submit(provider, audio, monkeypatch)

    assert fake.last_request.fields["model"] == "gpt-4o-transcribe"


async def test_a_blank_model_on_an_unknown_host_is_a_named_configuration_error(
    audio, monkeypatch
):
    """And it fails before the request, not after a pointless upload.

    Guessing which model a stranger's gateway serves is not something that can
    be got right, and a wrong guess is billed. So the adapter says what to set
    and where, rather than picking something.
    """
    provider = _provider("https://whisper.mydomain.test/v1")
    fake = OpenAiTranscriptionFake()
    install_transport(monkeypatch, fake.handler)

    with pytest.raises(AsrModelNotConfigured) as excinfo:
        await provider.submit(track_id=TRACK, audio_path=audio)

    assert "transcription model" in str(excinfo.value)
    assert isinstance(excinfo.value, ProviderError)
    assert fake.requests == []


# ── The request ───────────────────────────────────────────────────────────────


async def test_the_request_asks_for_verbose_json_with_word_timestamps(
    audio, monkeypatch
):
    """Without both, the response carries no timings and nothing would notice.

    ``response_format`` decides whether ``segments`` and ``words`` exist at
    all, and ``timestamp_granularities[]`` decides whether the words do. A
    server given neither returns a perfectly valid transcript with no timings,
    which the adapter would then interpolate — silently turning a provider that
    measures word spans into one that estimates them.
    """
    provider = _provider()
    _, fake = await _submit(provider, audio, monkeypatch)

    request = fake.last_request
    assert request.url.endswith("/openai/v1/audio/transcriptions")
    assert request.headers["authorization"] == "Bearer sk-test"
    assert request.fields["response_format"] == "verbose_json"
    # The array field is repeated, so the parsed-field dict keeps only the last
    # one; the raw body is where both are visible.
    assert request.content.count(b'name="timestamp_granularities[]"') == 2
    assert b"word" in request.content
    assert b"segment" in request.content
    assert request.files["file"]["filename"] == "track.wav"


async def test_vocabulary_is_sent_as_the_prompt_truncated_to_the_declared_limit(
    audio, monkeypatch
):
    provider = _provider()
    fake = OpenAiTranscriptionFake()
    install_transport(monkeypatch, fake.handler)

    offered = tuple(
        f"Quillfeather{index}" for index in range(MAX_VOCABULARY_TERMS + 20)
    )
    await provider.submit(track_id=TRACK, audio_path=audio, vocabulary=offered)

    sent = fake.last_request.fields["prompt"].split(", ")
    assert len(sent) == MAX_VOCABULARY_TERMS
    assert sent[0] == "Quillfeather0"
    assert provider.capabilities.vocabulary is VocabularyStyle.INITIAL_PROMPT


async def test_no_prompt_field_is_sent_when_there_is_no_vocabulary(audio, monkeypatch):
    """An empty ``prompt`` is not the same as no prompt: Whisper treats the
    field as preceding context, and sending an empty one is a request to
    condition on nothing, which is a different thing to ask for."""
    provider = _provider()
    _, fake = await _submit(provider, audio, monkeypatch)

    assert "prompt" not in fake.last_request.fields


async def test_the_prompt_text_is_never_logged(audio, monkeypatch, caplog):
    """A campaign's proper nouns are its players' invented names."""
    provider = _provider()
    fake = OpenAiTranscriptionFake()
    install_transport(monkeypatch, fake.handler)

    with caplog.at_level("INFO"):
        await provider.submit(
            track_id=TRACK,
            audio_path=audio,
            vocabulary=("Quillfeather", "the Sunken Vault"),
        )

    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "Quillfeather" not in logged
    assert "Sunken Vault" not in logged
    assert "vocabulary_terms=2" in logged


# ── Language: a code out, a name back ─────────────────────────────────────────


@pytest.mark.parametrize(
    "given,sent",
    [
        ("en", "en"),
        ("english", "en"),
        ("German", "de"),
        # Not in the map: dropped rather than forwarded. Sending a token the
        # API rejects would fail every span of the track; sending nothing
        # degrades to per-request detection, which the pipeline handles.
        ("Klingon", None),
        (None, None),
        ("", None),
    ],
)
async def test_the_language_hint_is_coerced_to_a_code_or_dropped(
    audio, monkeypatch, given, sent
):
    provider = _provider()
    fake = OpenAiTranscriptionFake()
    install_transport(monkeypatch, fake.handler)

    await provider.submit(track_id=TRACK, audio_path=audio, language=given)

    assert fake.last_request.fields.get("language") == sent


async def test_the_reported_language_comes_back_as_a_code(audio, monkeypatch):
    """Because the caller feeds it straight back in (#347).

    ``_detect_track_language`` pins the language from one span and sends it on
    every request for the rest of that track. The API reports a name and
    accepts a code, so an adapter that passed the name through would poison
    every subsequent span of the track it just detected.
    """
    provider = _provider()
    job, _ = await _submit(provider, audio, monkeypatch, language="english")

    assert job.result.language == "en"


async def test_an_unrecognised_reported_language_is_reported_as_unknown(
    audio, monkeypatch
):
    provider = _provider()
    job, _ = await _submit(provider, audio, monkeypatch, language="Old High Draconic")

    assert job.result.language is None


# ── The response ──────────────────────────────────────────────────────────────


async def test_measured_words_are_kept_and_segments_derived_from_them(
    audio, monkeypatch
):
    provider = _provider()
    job, _ = await _submit(provider, audio, monkeypatch)
    result = job.result

    assert provider.capabilities.word_timestamps is True
    assert [word.text for word in result.words] == [
        "we",
        "open",
        "the",
        "door",
        "a",
        "troll",
        "waits",
        "below",
    ]
    assert all(not word.interpolated for word in result.words)
    assert DEGRADED_INTERPOLATED_WORDS not in result.degraded
    # The words' own timings, not the segment boundaries the body also carried:
    # a provider's segmentation can disagree with its words, and there is only
    # one source of truth.
    assert result.words[0].start == 0.0
    assert result.words[3].end == 1.4
    # Two derived runs, split on the 3.6 s gap rather than on the body's
    # ``segments`` array.
    assert len(result.segments) == 2
    assert result.segments[0].text == "we open the door"
    assert result.segments[1].start == 5.0


async def test_a_server_without_word_timestamps_degrades_instead_of_failing(
    audio, monkeypatch
):
    """Some compatible builds have no word granularity, and OpenAI's newer
    transcription models accept only ``json``. Those still work — the words
    are interpolated from the segments and the *result* says so."""
    provider = _provider()
    job, _ = await _submit(provider, audio, monkeypatch, omit_words=True)
    result = job.result

    assert result.text == "we open the door a troll waits below"
    assert all(word.interpolated for word in result.words)
    assert DEGRADED_INTERPOLATED_WORDS in result.degraded
    # The declaration is about the configuration and does not move: #358 reads
    # it before anything has run, and every consumer that cares about precision
    # reads ``Word.interpolated``, which is honest on both branches.
    assert provider.capabilities.word_timestamps is True


async def test_a_whitespace_only_segment_does_not_become_words(audio, monkeypatch):
    provider = _provider()
    job, _ = await _submit(provider, audio, monkeypatch, omit_words=True)

    assert all(word.text.strip() for word in job.result.words)


async def test_overlapping_word_spans_are_shaved_rather_than_trusted(
    audio, monkeypatch
):
    """A word that ends after the next begins would land outside the segment
    derived from it, which is an invariant the transcript renderer indexes on.
    The overlap is shaved to the successor's start; nothing else moves."""
    provider = _provider()
    job, _ = await _submit(
        provider,
        audio,
        monkeypatch,
        words=[
            {"word": "one", "start": 0.0, "end": 0.9},
            {"word": "two", "start": 0.5, "end": 1.2},
        ],
    )
    words = job.result.words

    assert (words[0].start, words[0].end) == (0.0, 0.5)
    assert (words[1].start, words[1].end) == (0.5, 1.2)
    for segment in job.result.segments:
        for word in segment.words:
            assert segment.start <= word.start and word.end <= segment.end


async def test_a_word_without_a_usable_span_falls_back_to_interpolation(
    audio, monkeypatch
):
    """Better a whole transcript with estimated timings than a transcript
    missing the word whose span was malformed."""
    provider = _provider()
    job, _ = await _submit(
        provider,
        audio,
        monkeypatch,
        words=[{"word": "one", "start": 0.0}, {"word": "two", "start": 1, "end": 2}],
    )

    assert DEGRADED_INTERPOLATED_WORDS in job.result.degraded
    assert job.result.text == "we open the door a troll waits below"


async def test_silence_is_an_empty_result_and_not_an_error(audio, monkeypatch):
    provider = _provider()
    job, _ = await _submit(provider, audio, monkeypatch, segments=[], words=[])

    assert job.result.words == ()
    assert job.result.segments == ()
    assert job.result.text == ""


# ── Failures ──────────────────────────────────────────────────────────────────


async def test_a_413_is_typed_as_input_too_large_and_never_retried_as_is(
    audio, monkeypatch
):
    """Reached only when the caller's chunking and the declared limit both let
    something through — a provider whose real cap is lower than the documented
    one. Retrying sends the identical file to the identical limit."""
    provider = _provider()
    fake = OpenAiTranscriptionFake(status_code=413, error_body="Maximum content size")
    install_transport(monkeypatch, fake.handler)

    with pytest.raises(ProviderInputTooLargeError) as excinfo:
        await provider.submit(track_id=TRACK, audio_path=audio)

    assert excinfo.value.status_code == 413
    assert excinfo.value.provider == "openai"


async def test_a_429_carries_the_provider_s_own_retry_advice(audio, monkeypatch):
    provider = _provider()
    fake = OpenAiTranscriptionFake(status_code=429, retry_after="17")
    install_transport(monkeypatch, fake.handler)

    with pytest.raises(ProviderRateLimitError) as excinfo:
        await provider.submit(track_id=TRACK, audio_path=audio)

    assert excinfo.value.retry_after == 17.0
    assert not isinstance(excinfo.value, ProviderInputTooLargeError)


async def test_a_429_without_a_retry_after_header_is_still_a_rate_limit(
    audio, monkeypatch
):
    provider = _provider()
    fake = OpenAiTranscriptionFake(status_code=429)
    install_transport(monkeypatch, fake.handler)

    with pytest.raises(ProviderRateLimitError) as excinfo:
        await provider.submit(track_id=TRACK, audio_path=audio)

    assert excinfo.value.retry_after is None


async def test_a_declared_byte_limit_is_refused_with_no_request_made(
    tmp_path, monkeypatch
):
    provider = _provider()
    fake = OpenAiTranscriptionFake()
    install_transport(monkeypatch, fake.handler)
    oversized = tmp_path / "huge.wav"
    oversized.write_bytes(b"\0" * (MAX_REQUEST_BYTES + 1))

    with pytest.raises(ProviderInputTooLargeError):
        await provider.submit(track_id=TRACK, audio_path=oversized)

    assert fake.requests == []


# ── The registry ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://api.openai.com/v1", "openai"),
        ("https://api.groq.com/openai/v1", "openai"),
        ("http://whisper.lan:9000", "local_whisper"),
        ("https://whisper.mydomain.test", "local_whisper"),
        ("", "local_whisper"),
    ],
)
def test_the_sniff_recognises_the_two_managed_hosts_and_nothing_else(url, expected):
    """Everything that is not one of those two is the bundled server, which is
    what an unset provider has always meant — so no existing deployment
    changes behaviour on upgrade. A self-hosted OpenAI-compatible server on a
    custom domain cannot be detected from a URL and has to be selected, which
    is the whole reason the select exists."""
    assert sniff_asr_provider(url) == expected


def test_an_explicit_provider_beats_the_sniff():
    """Both directions, because both are real configurations: a proxy in front
    of OpenAI on your own domain, and a local server reached through a URL that
    happens to mention one."""
    forced = resolve_asr_provider(
        "https://whisper.mydomain.test", provider="openai", model="whisper-1"
    )
    assert forced.capabilities.name == "openai"

    forced_local = resolve_asr_provider(
        "https://api.openai.com/v1", provider="local_whisper"
    )
    assert forced_local.capabilities.name == "local_whisper"


def test_the_model_reaches_the_adapter_through_the_registry():
    provider = resolve_asr_provider(
        "https://api.groq.com/openai/v1", model="whisper-large-v3"
    )
    assert provider.resolve_model() == "whisper-large-v3"


def test_the_bundled_adapter_accepts_a_model_and_does_not_use_it():
    """Uniform construction, so the registry does not have to know which
    adapter takes which argument. The bundled server picks its own model and
    has no field to override it."""
    provider = resolve_asr_provider("http://whisper.lan:9000", model="whisper-1")

    assert provider.capabilities.name == "local_whisper"
    assert provider.model == "whisper-1"


# ── What #358 will say about it ───────────────────────────────────────────────


def test_the_capability_panel_reports_no_gaps_for_this_adapter():
    """The point of adding it. On the bundled server a GM is told quote timings
    are estimated and campaign names cannot be given to the transcriber; on
    this one, neither is true."""
    from app.services.capability_service import derive_capability_gaps

    gaps = derive_capability_gaps(asr=_provider().capabilities)

    assert [gap.code for gap in gaps] == []


def test_the_bundled_server_still_reports_both_of_them():
    """The contrast is the assertion: if this stopped listing gaps, the test
    above would be passing for the wrong reason."""
    from app.providers import LocalWhisperProvider
    from app.services.capability_service import derive_capability_gaps

    gaps = derive_capability_gaps(
        asr=LocalWhisperProvider("http://whisper.lan:9000").capabilities
    )

    assert "asr_no_word_timestamps" in {gap.code for gap in gaps}
