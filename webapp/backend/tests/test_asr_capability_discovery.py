"""The bundled server's capabilities are asked for, not assumed (#352).

Two servers answer to ``local_whisper``: the pre-#352 build, which returns
segments only and silently ignores ``initial_prompt``, and the VAD-cut
forced-alignment build, which reports ``api_version: 2`` from ``/health`` and
returns per-word spans. A self-hoster upgrades their images when they choose, so
one adapter faces both and the declaration has to be discovered.

What these pin is the *pessimism*. Every failure to establish that a server is
v2 — an old server, a dead one, a reverse proxy serving an HTML error page,
malformed JSON — must land on "no word timings and no vocabulary", because the
alternative is a pipeline that presents interpolated spans as measured ones and
spends a wiki query per session on a field nothing reads.
"""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from app.providers.asr import (
    VocabularyStyle,
    probe_local_whisper_capabilities,
    reset_capability_cache,
    resolve_capabilities,
)
from app.providers.stub import StubAsrProvider
from app.providers.registry import resolve_asr_provider

pytestmark = [pytest.mark.asyncio, pytest.mark.real_asr_probe]

ENDPOINT = "http://whisper.discovery.invalid:9000"

V2_HEALTH = {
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

V1_HEALTH = {"status": "ok", "device": "cpu", "model": "small", "model_loaded": True}


def _install(monkeypatch, handler):
    """Answer every request in-process, and count the ones that were made."""
    calls: list[str] = []

    def _wrapped(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return handler(request)

    class _Mocked(httpx.AsyncClient):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(_wrapped)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _Mocked)
    return calls


def _json(body, status_code=200):
    return lambda request: httpx.Response(status_code, json=body)


# ── What each answer means ────────────────────────────────────────────────────


async def test_a_v2_server_gets_words_and_vocabulary(monkeypatch):
    _install(monkeypatch, _json(V2_HEALTH))

    caps = await probe_local_whisper_capabilities(ENDPOINT)

    assert caps.word_timestamps is True
    # It declares hotwords, and hotwords are the default since #1315.
    assert caps.vocabulary is VocabularyStyle.HOTWORDS
    assert caps.max_vocabulary_terms == 100
    assert caps.concurrency_limit == 1


async def test_a_v1_server_declares_neither(monkeypatch):
    """The half of #352 that is easy to get wrong.

    ``word_timestamps=False`` is obvious. ``vocabulary=NONE`` is the one that
    matters to a GM: a v1 server accepts ``initial_prompt`` and does nothing
    with it, so declaring the capability would spend a wiki query per session on
    a request that changes nothing and would hide the reason the campaign's
    names keep coming back spelled phonetically.
    """
    _install(monkeypatch, _json(V1_HEALTH))

    caps = await probe_local_whisper_capabilities(ENDPOINT)

    assert caps.word_timestamps is False
    assert caps.vocabulary is VocabularyStyle.NONE
    assert caps.max_vocabulary_terms is None


async def test_a_v2_server_that_disclaims_alignment_is_believed(monkeypatch):
    """The version number opens the door; the server's own flags decide.

    A v2 build compiled without alignment reports ``word_timestamps: false``,
    and declaring it True because the version said 2 would be exactly the lie
    the probe exists to remove.
    """
    body = {
        **V2_HEALTH,
        "capabilities": {**V2_HEALTH["capabilities"], "word_timestamps": False},
    }
    _install(monkeypatch, _json(body))

    caps = await probe_local_whisper_capabilities(ENDPOINT)

    assert caps.word_timestamps is False
    # Vocabulary is a separate flag and is still honoured.
    assert caps.vocabulary is VocabularyStyle.HOTWORDS


async def test_a_v2_server_reports_its_own_concurrency_limit(monkeypatch):
    body = {
        **V2_HEALTH,
        "capabilities": {**V2_HEALTH["capabilities"], "concurrency_limit": 4},
    }
    _install(monkeypatch, _json(body))

    caps = await probe_local_whisper_capabilities(ENDPOINT)

    assert caps.concurrency_limit == 4


@pytest.mark.parametrize(
    "handler",
    [
        pytest.param(_json({"detail": "model not loaded"}, 503), id="server_error"),
        pytest.param(
            lambda request: httpx.Response(200, text="<html>gateway</html>"),
            id="html_from_a_proxy",
        ),
        pytest.param(
            lambda request: httpx.Response(200, json=["not", "an", "object"]),
            id="json_that_is_not_an_object",
        ),
        pytest.param(
            lambda request: (_ for _ in ()).throw(httpx.ConnectError("refused")),
            id="connection_refused",
        ),
    ],
)
async def test_an_unreadable_health_is_the_pessimistic_declaration(
    monkeypatch, handler
):
    """A server we cannot ask has not told us it can align words."""
    _install(monkeypatch, handler)

    caps = await probe_local_whisper_capabilities(ENDPOINT)

    assert caps.name == "local_whisper"
    assert caps.word_timestamps is False
    assert caps.vocabulary is VocabularyStyle.NONE


@pytest.mark.parametrize("slow", [1, 2])
async def test_a_slow_answer_is_asked_for_once_more(monkeypatch, slow):
    """An idle server whose memory was swapped out is slow once, then quick."""
    tries = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        tries["n"] += 1
        if tries["n"] <= slow:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, json=V2_HEALTH)

    _install(monkeypatch, handler)

    caps = await probe_local_whisper_capabilities(ENDPOINT)

    assert tries["n"] == 2
    assert caps.answered is (slow == 1)
    assert caps.word_timestamps is (slow == 1)


async def test_silence_is_not_taken_for_an_old_server_and_is_soon_forgotten(
    monkeypatch,
):
    from app.providers import asr

    up = {"yes": False}
    clock = {"now": 1000.0}

    def handler(request: httpx.Request) -> httpx.Response:
        if not up["yes"]:
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(200, json=V2_HEALTH)

    calls = _install(monkeypatch, handler)
    monkeypatch.setattr(asr, "time", SimpleNamespace(monotonic=lambda: clock["now"]))

    assert (await probe_local_whisper_capabilities(ENDPOINT)).answered is False
    assert len(calls) == 1  # refused, so not asked again
    up["yes"] = True
    clock["now"] += 29
    assert (await probe_local_whisper_capabilities(ENDPOINT)).answered is False
    clock["now"] += 2
    caps = await probe_local_whisper_capabilities(ENDPOINT)
    assert (caps.answered, caps.word_timestamps) == (True, True)


@pytest.mark.parametrize(
    "status, answered", [(200, True), (404, True), (502, False), (503, False)]
)
async def test_which_answers_count_as_one(monkeypatch, status, answered):
    _install(monkeypatch, _json(V1_HEALTH, status))
    caps = await probe_local_whisper_capabilities(ENDPOINT)
    assert caps.answered is answered


# ── The cache ─────────────────────────────────────────────────────────────────


async def test_the_probe_is_cached_per_endpoint(monkeypatch):
    """A session is hundreds of VAD spans; they share one ``/health``."""
    calls = _install(monkeypatch, _json(V2_HEALTH))

    for _ in range(5):
        await probe_local_whisper_capabilities(ENDPOINT)

    assert len(calls) == 1


async def test_two_endpoints_are_cached_separately(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if "old" in str(request.url):
            return httpx.Response(200, json=V1_HEALTH)
        return httpx.Response(200, json=V2_HEALTH)

    _install(monkeypatch, handler)

    old = await probe_local_whisper_capabilities("http://old.invalid:9000")
    new = await probe_local_whisper_capabilities("http://new.invalid:9000")

    assert old.word_timestamps is False
    assert new.word_timestamps is True


async def test_force_re_probes_an_upgraded_server(monkeypatch):
    version = {"n": 1}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=V1_HEALTH if version["n"] == 1 else V2_HEALTH)

    _install(monkeypatch, handler)

    assert (await probe_local_whisper_capabilities(ENDPOINT)).word_timestamps is False
    version["n"] = 2
    assert (await probe_local_whisper_capabilities(ENDPOINT)).word_timestamps is False

    refreshed = await probe_local_whisper_capabilities(ENDPOINT, force=True)
    assert refreshed.word_timestamps is True


async def test_a_transcription_failure_forgets_what_the_server_said(
    monkeypatch, tmp_path
):
    """The most common way a *replaced* server announces itself.

    The container was rebuilt, or the URL now points somewhere else. The next
    attempt should learn what is really there rather than parse its answer
    against a ten-minute-old belief.
    """
    audio = tmp_path / "track.wav"
    audio.write_bytes(b"RIFF....")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/health"):
            return httpx.Response(200, json=V2_HEALTH)
        return httpx.Response(500, text="boom")

    calls = _install(monkeypatch, handler)
    provider = resolve_asr_provider(ENDPOINT)

    for _ in range(2):
        with pytest.raises(Exception):
            await provider.submit(track_id="t1", audio_path=audio)

    health_calls = [url for url in calls if url.endswith("/health")]
    assert len(health_calls) == 2


async def test_a_rate_limit_keeps_the_cached_answer(monkeypatch, tmp_path):
    """429 says the server is busy, not that it is a different server."""
    audio = tmp_path / "track.wav"
    audio.write_bytes(b"RIFF....")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/health"):
            return httpx.Response(200, json=V2_HEALTH)
        return httpx.Response(429, json={"detail": "slow down"})

    calls = _install(monkeypatch, handler)
    provider = resolve_asr_provider(ENDPOINT)

    for _ in range(3):
        with pytest.raises(Exception):
            await provider.submit(track_id="t1", audio_path=audio)

    assert len([url for url in calls if url.endswith("/health")]) == 1


# ── Where the answer is read ──────────────────────────────────────────────────


async def test_capabilities_is_a_read_and_never_a_request(monkeypatch):
    """Reading the attribute must not open a socket.

    ``capabilities`` is touched from inside async code — the admin page, a
    Celery task — and a blocking probe there would stall an event loop for the
    length of a connection timeout against a server that may not be there.
    """
    calls = _install(monkeypatch, _json(V2_HEALTH))
    provider = resolve_asr_provider(ENDPOINT)

    caps = provider.capabilities

    assert calls == []
    assert caps.word_timestamps is False
    assert caps.vocabulary is VocabularyStyle.NONE


async def test_resolve_capabilities_probes_and_then_the_attribute_agrees(monkeypatch):
    _install(monkeypatch, _json(V2_HEALTH))
    provider = resolve_asr_provider(ENDPOINT)

    resolved = await resolve_capabilities(provider)

    assert resolved.word_timestamps is True
    # The cache is what the attribute reads, so a second adapter against the
    # same endpoint starts from the answer the first one learned.
    assert resolve_asr_provider(ENDPOINT).capabilities.word_timestamps is True


async def test_resolve_capabilities_passes_through_an_adapter_with_nothing_to_probe():
    """An adapter whose capabilities are a fact needs no method to say so."""
    stub = StubAsrProvider()

    assert await resolve_capabilities(stub) is stub.capabilities


async def test_submit_probes_before_it_transcribes(monkeypatch, tmp_path):
    """The shape parsed and the capability declared come from one answer.

    A probe *after* the request would let the adapter parse a v2 body while
    telling #358 the server cannot align words — the two halves would describe
    different servers.
    """
    audio = tmp_path / "track.wav"
    audio.write_bytes(b"RIFF....")
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path.endswith("/health"):
            return httpx.Response(200, json=V2_HEALTH)
        return httpx.Response(200, json={"api_version": 2, "segments": []})

    _install(monkeypatch, handler)
    provider = resolve_asr_provider(ENDPOINT)

    await provider.submit(track_id="t1", audio_path=audio)

    assert seen == ["/health", "/transcribe"]


async def test_the_cache_survives_a_new_adapter_for_the_same_endpoint(monkeypatch):
    """``resolve_asr_provider`` builds a fresh adapter per call.

    Caching on the instance would mean one ``/health`` per VAD span — hundreds
    per session to learn the same answer.
    """
    calls = _install(monkeypatch, _json(V2_HEALTH))

    for _ in range(4):
        await resolve_capabilities(resolve_asr_provider(ENDPOINT))

    assert len(calls) == 1


async def test_reset_clears_it():
    reset_capability_cache()
    assert resolve_asr_provider(ENDPOINT).capabilities.word_timestamps is False
