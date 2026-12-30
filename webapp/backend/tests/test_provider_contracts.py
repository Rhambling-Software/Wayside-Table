"""Tests for the ASR and LLM provider contracts (#350, #351).

The point of v4.2.0 is that a provider can be swapped without a rewrite, and
these are the properties that have to hold for that to be true. Three of them
are structural rather than behavioural, and are tested as such:

- a transcription result has nowhere to put a speaker, so an adapter cannot
  influence attribution even by accident (#342 came back through exactly that
  door once already);
- association is by ``track_id``, never by list position;
- a provider that cannot do something declares it, rather than degrading
  silently (#358 renders the declaration).

The schema-spelling tests deliberately pin the new provider objects to the
endpoints (#281). If someone simplifies one of the four spellings, these fail
before a self-hoster discovers it.
"""

import dataclasses

import httpx
import pytest

from app.providers import (
    AsrCapabilities,
    LocalWhisperProvider,
    TranscriptionResult,
    UnknownProvider,
    VocabularyStyle,
    Word,
    resolve_asr_provider,
    resolve_llm_provider,
    segments_to_words,
    sniff_llm_provider,
    words_to_segments,
)
from app.providers.asr import (
    DEGRADED_INTERPOLATED_WORDS,
    transcribe_to_completion,
)
from app.providers.llm import (
    AnthropicProvider,
    LlamaCppProvider,
    OllamaProvider,
    OpenAiProvider,
    SchemaEnforcement,
    Usage,
)

_SCHEMA = {
    "type": "object",
    "properties": {"beats": {"type": "array", "items": {"type": "string"}}},
    "required": ["beats"],
    "additionalProperties": False,
}


# ── Structural guarantees ────────────────────────────────────────────────────


def test_transcription_result_has_nowhere_to_put_a_track_speaker():
    """The result has no ``speaker`` of its own: a track's identity is the caller's.

    Since #1541 a *diarized* request fills ``Segment.speaker``, ``Word.speaker``
    and ``TranscriptionResult.speakers``, and nothing else does. If someone adds
    a result-level ``speaker`` to make an adapter's life easier, this fails and
    they have to read #342.
    """
    fields = {f.name for f in dataclasses.fields(TranscriptionResult)}
    assert "speaker" not in fields
    assert "speaker_label" not in fields
    assert "diarization" not in fields


def test_segments_carry_no_speaker_even_from_a_server_that_sends_one():
    words, segments = segments_to_words(
        [{"start": 0.0, "end": 1.0, "text": "hello there", "speaker": "SPEAKER_00"}]
    )
    assert segments[0].text == "hello there"
    assert segments[0].speaker is None
    assert all(w.speaker is None for w in words)


# ── Word normalisation ───────────────────────────────────────────────────────


def test_interpolated_words_are_monotonic_and_inside_the_segment():
    words, segments = segments_to_words(
        [{"start": 10.0, "end": 14.0, "text": "the wizard casts fireball"}]
    )
    assert len(words) == 4
    assert [w.text for w in words] == ["the", "wizard", "casts", "fireball"]

    assert words[0].start == 10.0
    for earlier, later in zip(words, words[1:]):
        assert earlier.end <= later.start
        assert earlier.start <= earlier.end
    # The last word is pinned to the segment end so a citation's end timestamp
    # matches the segment's rather than falling fractionally short.
    assert words[-1].end == 14.0

    assert all(w.start >= 10.0 and w.end <= 14.0 for w in words)
    assert segments[0].start == 10.0 and segments[0].end == 14.0


def test_interpolation_allocates_time_by_word_length():
    """ "a" and "extraordinarily" do not take the same time to say."""
    words, _ = segments_to_words(
        [{"start": 0.0, "end": 10.0, "text": "a extraordinarily"}]
    )
    short, long = words
    assert (short.end - short.start) < (long.end - long.start)


def test_every_interpolated_word_is_flagged():
    words, _ = segments_to_words([{"start": 0.0, "end": 2.0, "text": "one two three"}])
    assert words
    assert all(w.interpolated for w in words)
    assert all(w.confidence is None for w in words)


def test_empty_and_whitespace_segments_are_dropped():
    words, segments = segments_to_words(
        [
            {"start": 0.0, "end": 1.0, "text": "   "},
            {"start": 1.0, "end": 2.0, "text": ""},
            {"start": 2.0, "end": 3.0, "text": "real"},
        ]
    )
    assert len(segments) == 1
    assert segments[0].text == "real"
    assert len(words) == 1


def test_zero_length_segment_does_not_divide_by_zero():
    words, _ = segments_to_words([{"start": 5.0, "end": 5.0, "text": "blink"}])
    assert len(words) == 1
    assert words[0].start == 5.0 and words[0].end == 5.0


def test_words_to_segments_splits_on_a_real_silence():
    words = [
        Word("before", 0.0, 0.5),
        Word("the", 0.5, 0.8),
        # 3 s gap — well past the 0.8 s threshold
        Word("after", 3.8, 4.2),
    ]
    segments = words_to_segments(words)
    assert len(segments) == 2
    assert segments[0].text == "before the"
    assert segments[1].text == "after"
    assert segments[0].start == 0.0 and segments[0].end == 0.8
    assert segments[1].start == 3.8


def test_words_to_segments_keeps_a_continuous_run_together():
    words = [Word("a", 0.0, 0.2), Word("b", 0.3, 0.5), Word("c", 0.6, 0.9)]
    assert len(words_to_segments(words)) == 1


def test_words_to_segments_on_empty_input():
    assert words_to_segments([]) == ()


# ── The local adapter ────────────────────────────────────────────────────────


class _FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.text = str(payload)

    def json(self):
        return self._payload


class _FakeClient:
    """The pre-#352 bundled server: segments only, and no ``api_version``.

    Captures the outgoing request so form fields can be asserted. ``get``
    answers the capability probe (#352) — without it the adapter would attempt
    a real ``/health`` request against a hostname that does not exist, and the
    test would depend on how quickly DNS says no.
    """

    captured: dict = {}
    health: dict = {"status": "ok", "model_loaded": True}

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, **kwargs):
        return _FakeResponse(dict(type(self).health))

    async def post(self, url, **kwargs):
        _FakeClient.captured = {"url": url, **kwargs}
        return _FakeResponse(
            {
                "segments": [
                    {"start": 0.0, "end": 2.0, "text": "we open the door"},
                    {"start": 2.0, "end": 3.0, "text": ""},
                    {"start": 5.0, "end": 7.0, "text": "a troll waits"},
                ],
                "language": "en",
            }
        )


class _FakeV2Client(_FakeClient):
    """The #352 server: ``api_version: 2`` and per-word spans."""

    health: dict = {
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

    async def post(self, url, **kwargs):
        _FakeClient.captured = {"url": url, **kwargs}
        return _FakeResponse(
            {
                "api_version": 2,
                "language": "en",
                "segments": [
                    {
                        "start": 0.0,
                        "end": 2.0,
                        "text": "we open the door",
                        "words": [
                            {"word": "we", "start": 0.0, "end": 0.3, "score": 0.9},
                            {"word": "open", "start": 0.3, "end": 0.9, "score": 0.9},
                            {"word": "the", "start": 0.9, "end": 1.2, "score": 0.8},
                            {"word": "door", "start": 1.2, "end": 2.0, "score": 0.9},
                        ],
                    }
                ],
            }
        )


@pytest.fixture
def fake_http(monkeypatch):
    _FakeClient.captured = {}
    monkeypatch.setattr(httpx, "AsyncClient", _FakeClient)
    return _FakeClient


@pytest.fixture
def fake_http_v2(monkeypatch):
    _FakeClient.captured = {}
    monkeypatch.setattr(httpx, "AsyncClient", _FakeV2Client)
    return _FakeV2Client


@pytest.mark.asyncio
@pytest.mark.real_asr_probe
async def test_local_provider_echoes_the_track_id(tmp_path, fake_http):
    audio = tmp_path / "track.wav"
    audio.write_bytes(b"RIFF....")
    provider = LocalWhisperProvider("http://whisper.lan:9000")

    result = await transcribe_to_completion(
        provider, track_id="discord-4242", audio_path=audio
    )

    assert result.track_id == "discord-4242"
    assert result.language == "en"
    assert result.text == "we open the door a troll waits"


@pytest.mark.asyncio
@pytest.mark.real_asr_probe
async def test_local_provider_declares_its_interpolation(tmp_path, fake_http):
    audio = tmp_path / "track.wav"
    audio.write_bytes(b"RIFF....")
    provider = LocalWhisperProvider("http://whisper.lan:9000")

    assert provider.capabilities.word_timestamps is False
    result = await transcribe_to_completion(provider, track_id="t1", audio_path=audio)

    assert DEGRADED_INTERPOLATED_WORDS in result.degraded
    assert result.words
    assert all(w.interpolated for w in result.words)


@pytest.mark.asyncio
@pytest.mark.real_asr_probe
async def test_local_provider_sends_vocabulary_as_hotwords(tmp_path, fake_http_v2):
    """The v2 server declares hotwords, the default since #1315."""
    audio = tmp_path / "track.wav"
    audio.write_bytes(b"RIFF....")
    provider = LocalWhisperProvider("http://whisper.lan:9000")

    await transcribe_to_completion(
        provider,
        track_id="t1",
        audio_path=audio,
        vocabulary=("Quillfeather", "Bramblewick"),
    )

    form = fake_http_v2.captured["data"]
    assert form["hotwords"] == "Quillfeather, Bramblewick"
    assert "initial_prompt" not in form


@pytest.mark.asyncio
@pytest.mark.real_asr_probe
async def test_vocabulary_is_not_sent_to_a_server_that_ignores_it(tmp_path, fake_http):
    """A v1 server accepts ``initial_prompt`` and does nothing with it (#352).

    Sending it anyway would be harmless on the wire and dishonest everywhere
    else: the adapter declares ``VocabularyStyle.NONE`` for this server, and an
    adapter that sends a field it has said it cannot use is the drift that makes
    a declaration worthless.
    """
    audio = tmp_path / "track.wav"
    audio.write_bytes(b"RIFF....")
    provider = LocalWhisperProvider("http://whisper.lan:9000")

    await transcribe_to_completion(
        provider,
        track_id="t1",
        audio_path=audio,
        vocabulary=("Quillfeather", "Bramblewick"),
    )

    assert "initial_prompt" not in fake_http.captured["data"]


@pytest.mark.asyncio
@pytest.mark.real_asr_probe
async def test_vocabulary_is_truncated_to_the_declared_limit(tmp_path, fake_http_v2):
    audio = tmp_path / "track.wav"
    audio.write_bytes(b"RIFF....")
    provider = LocalWhisperProvider("http://whisper.lan:9000")
    await provider.discover_capabilities()
    limit = provider.capabilities.max_vocabulary_terms
    terms = tuple(f"term{i}" for i in range(limit + 50))

    await transcribe_to_completion(
        provider, track_id="t1", audio_path=audio, vocabulary=terms
    )

    sent = fake_http_v2.captured["data"]["hotwords"].split(", ")
    assert len(sent) == limit


@pytest.mark.asyncio
async def test_local_provider_raises_on_a_server_error(tmp_path, monkeypatch):
    class _Failing(_FakeClient):
        async def post(self, url, **kwargs):
            return _FakeResponse({"detail": "boom"}, status_code=503)

    monkeypatch.setattr(httpx, "AsyncClient", _Failing)
    audio = tmp_path / "track.wav"
    audio.write_bytes(b"RIFF....")

    with pytest.raises(RuntimeError, match="503"):
        await transcribe_to_completion(
            LocalWhisperProvider("http://whisper.lan:9000"),
            track_id="t1",
            audio_path=audio,
        )


def test_needs_chunking_follows_the_declared_limits():
    unlimited = AsrCapabilities(name="x", word_timestamps=True)
    assert unlimited.needs_chunking is False

    capped = AsrCapabilities(name="y", word_timestamps=True, max_bytes=25 * 1024 * 1024)
    assert capped.needs_chunking is True

    timed = AsrCapabilities(name="z", word_timestamps=True, max_audio_seconds=3600)
    assert timed.needs_chunking is True


# ── LLM schema spellings ─────────────────────────────────────────────────────


def _nested(name: str) -> dict:
    """OpenAI's form: the schema one level down, under a name."""
    return {
        "type": "json_schema",
        "json_schema": {"name": name, "schema": _SCHEMA, "strict": True},
    }


@pytest.mark.parametrize(
    "provider,spelled",
    [
        (
            AnthropicProvider(),
            {"output_config": {"format": {"type": "json_schema", "schema": _SCHEMA}}},
        ),
        (OpenAiProvider(), {"response_format": _nested("quest_board_response")}),
        (OllamaProvider(), {"format": _SCHEMA}),
        (
            LlamaCppProvider(),
            {
                "response_format": {
                    **_nested("quest_board_response"),
                    "schema": _SCHEMA,
                }
            },
        ),
    ],
)
def test_each_provider_spells_a_schema_its_own_way(provider, spelled):
    """The four spellings were learned against real endpoints; pin them."""
    body: dict = {}
    provider.apply_schema(body, _SCHEMA)
    assert body == spelled


def test_llamacpp_still_sends_both_schema_spellings():
    """#281: the flat form is silently ignored on some builds, the nested form
    on others. Sending one is a silent loss of the guarantee."""
    body: dict = {}
    LlamaCppProvider().apply_schema(body, _SCHEMA)

    assert body["response_format"]["schema"] == _SCHEMA
    assert body["response_format"]["json_schema"]["schema"] == _SCHEMA
    assert body["response_format"]["json_schema"]["strict"] is True


@pytest.mark.parametrize(
    "provider",
    [AnthropicProvider(), OpenAiProvider(), OllamaProvider(), LlamaCppProvider()],
)
def test_a_none_schema_leaves_the_body_alone(provider):
    body = {"messages": []}
    provider.apply_schema(body, None)
    assert body == {"messages": []}


# ── LLM usage normalisation ──────────────────────────────────────────────────


def test_anthropic_usage_normalisation():
    usage = AnthropicProvider().read_usage(
        {
            "usage": {"input_tokens": 12000, "output_tokens": 900},
            "stop_reason": "max_tokens",
        }
    )
    assert usage == Usage(prompt_tokens=12000, completion_tokens=900, truncated=True)


def test_ollama_usage_normalisation():
    usage = OllamaProvider().read_usage(
        {"prompt_eval_count": 3100, "eval_count": 210, "done_reason": "length"}
    )
    assert usage == Usage(prompt_tokens=3100, completion_tokens=210, truncated=True)


@pytest.mark.parametrize("provider", [OpenAiProvider(), LlamaCppProvider()])
def test_openai_shaped_usage_normalisation(provider):
    usage = provider.read_usage(
        {
            "usage": {"prompt_tokens": 8000, "completion_tokens": 400},
            "choices": [{"finish_reason": "length"}],
        }
    )
    assert usage == Usage(prompt_tokens=8000, completion_tokens=400, truncated=True)


@pytest.mark.parametrize(
    "provider",
    [AnthropicProvider(), OpenAiProvider(), OllamaProvider(), LlamaCppProvider()],
)
def test_usage_on_a_clean_stop_is_not_truncated(provider):
    payloads = {
        "anthropic": {"usage": {"input_tokens": 5}, "stop_reason": "end_turn"},
        "openai": {
            "usage": {"prompt_tokens": 5},
            "choices": [{"finish_reason": "stop"}],
        },
        "llamacpp": {
            "usage": {"prompt_tokens": 5},
            "choices": [{"finish_reason": "stop"}],
        },
        "ollama": {"prompt_eval_count": 5, "done_reason": "stop"},
    }
    assert provider.read_usage(payloads[provider.capabilities.name]).truncated is False


@pytest.mark.parametrize(
    "provider",
    [AnthropicProvider(), OpenAiProvider(), OllamaProvider(), LlamaCppProvider()],
)
def test_usage_survives_a_provider_that_reports_nothing(provider):
    usage = provider.read_usage({})
    assert usage.prompt_tokens is None
    assert usage.truncated is False


# ── Declared capabilities ────────────────────────────────────────────────────


def test_ollama_declares_that_it_front_truncates():
    """The #337 defect: Ollama's default window is 2-4k and it cuts silently, so
    a low prompt_eval_count is a real signal rather than a cache artefact."""
    caps = OllamaProvider().capabilities
    assert caps.front_truncates is True
    assert caps.prompt_caching is False


def test_anthropic_caching_makes_a_low_prompt_count_ambiguous():
    caps = AnthropicProvider().capabilities
    assert caps.prompt_caching is True
    assert caps.front_truncates is False


@pytest.mark.parametrize(
    "provider",
    [AnthropicProvider(), OpenAiProvider(), OllamaProvider(), LlamaCppProvider()],
)
def test_every_provider_declares_schema_enforcement_and_a_window(provider):
    caps = provider.capabilities
    assert isinstance(caps.schema_enforcement, SchemaEnforcement)
    assert caps.context_tokens > 0
    assert caps.enforces_schema is (
        caps.schema_enforcement is SchemaEnforcement.ENFORCED
    )


def test_declared_window_can_be_overridden_by_configuration():
    assert OllamaProvider(context_tokens=8192).capabilities.context_tokens == 8192


# ── Registry ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://api.anthropic.com/v1/messages", "anthropic"),
        ("https://api.openai.com/v1/chat/completions", "openai"),
        ("http://10.3.0.28:11434", "ollama"),
        ("http://my-ollama-box.lan:8080", "ollama"),
        ("http://10.3.0.28:8090", "llamacpp"),
        ("", "llamacpp"),
    ],
)
def test_sniff_reproduces_the_pre_351_dispatch(url, expected):
    """Behaviour-for-behaviour with the old URL substring dispatch, so an
    upgrade changes nothing for a deployment that already worked."""
    assert sniff_llm_provider(url) == expected


def test_configured_provider_beats_the_url():
    """The whole point: a gateway on a custom domain is no longer misread."""
    provider = resolve_llm_provider(
        "https://ai.mycompany.example/v1", provider="anthropic"
    )
    assert provider.capabilities.name == "anthropic"


def test_unset_provider_falls_back_to_sniffing():
    provider = resolve_llm_provider("https://api.openai.com/v1/chat/completions")
    assert provider.capabilities.name == "openai"


def test_a_proxied_llamacpp_is_still_misread_without_configuration():
    """Documents the limit of the fallback, and why the config field exists."""
    assert resolve_llm_provider(
        "https://ai.mycompany.example/v1"
    ).capabilities.name == ("llamacpp")


def test_unknown_provider_raises_rather_than_defaulting():
    with pytest.raises(UnknownProvider, match="anthropc"):
        resolve_llm_provider("http://x", provider="anthropc")


def test_provider_name_is_case_and_space_insensitive():
    assert resolve_llm_provider(
        "http://x", provider="  Anthropic "
    ).capabilities.name == ("anthropic")


def test_resolve_passes_the_configured_window_through():
    provider = resolve_llm_provider(
        "http://x", provider="llamacpp", context_tokens=16384
    )
    assert provider.capabilities.context_tokens == 16384


@pytest.mark.parametrize("bad", [0, -1, None, "", "not-a-number"])
def test_a_junk_window_falls_back_instead_of_raising(bad):
    """Mirrors test_llm_transport's guard, now that the registry owns coercion.

    Raising here would trade #337's silent hole for a dead pipeline: a typo in
    one settings field would fail every generation in the product.
    """
    provider = resolve_llm_provider("http://x", provider="ollama", context_tokens=bad)
    assert provider.capabilities.context_tokens == 32_768


def test_asr_resolves_to_the_bundled_server_by_default():
    """And declares nothing it has not yet been told (#352).

    ``capabilities`` before any probe is the pessimistic answer: no word
    timings, no vocabulary. Both turn on once ``/health`` reports
    ``api_version: 2`` — see ``tests/test_asr_capability_discovery.py``.
    """
    provider = resolve_asr_provider("http://whisper.lan:9000")
    assert provider.capabilities.name == "local_whisper"
    assert provider.capabilities.word_timestamps is False
    assert provider.capabilities.vocabulary is VocabularyStyle.NONE


def test_unknown_asr_provider_raises():
    with pytest.raises(UnknownProvider, match="nobody-has-heard-of"):
        resolve_asr_provider("http://x", provider="nobody-has-heard-of")
