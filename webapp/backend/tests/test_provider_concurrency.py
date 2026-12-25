"""Provider-aware concurrency caps (#356).

The property under test throughout is the one the issue is about: **a burst
costs latency, not failures**. Every test here is a way of asking whether that
still holds — the lease arithmetic that bounds it, the two places it is
enforced, what happens when a provider says 429 anyway, and finally the whole
thing end to end with eight sessions against two slots.

There is no Redis in this suite (see ``conftest.py`` — external services are
mocked), and none of these behaviours are observable through a mock that simply
records calls: "no more than two at once" is a claim about *state shared between
concurrent callers*. ``tests/fake_redis.py`` is that state, in process, and its
docstring explains why it is hand-written rather than ``fakeredis``.
"""

import asyncio
import json
import types
import uuid
from unittest.mock import patch

import pytest
from celery.exceptions import Retry as CeleryRetry

from app.models.session import AudioProcessingStatus
from app.providers.asr import LocalWhisperProvider
from app.providers.llm import (
    AnthropicProvider,
    LlamaCppProvider,
    OllamaProvider,
    OpenAiProvider,
)
from app.services import provider_slots
from app.services.provider_slots import (
    KIND_ASR,
    KIND_LLM,
    ProviderBusy,
    ProviderRateLimited,
)
from tests.fake_redis import (
    FakeRedis,
    install_fake_redis,
    install_fast_polling,
    install_loop_bound_redis,
)


# ── Fixtures ──────────────────────────────────────────────────────────────────


class Clock:
    """A stand-in for the ``time`` module, so lease expiry is a test input.

    ``step`` makes it advance on every read. A frozen clock is what most of
    these tests want — expiry should happen because the test says so — but a
    wait *ceiling* is by definition reached by the clock moving, so the tests
    about giving up need one that ticks.
    """

    def __init__(self, start: float = 1_700_000_000.0, step: float = 0.0) -> None:
        self.now = start
        self.step = step

    def time(self) -> float:
        self.now += self.step
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class AsyncioShim:
    """``asyncio``, with every sleep recorded and shortened to nothing.

    Patched onto ``provider_slots`` rather than onto the real module, so a
    backoff of "seven seconds, as the provider asked" can be asserted without
    the suite actually waiting seven seconds for it.
    """

    CancelledError = asyncio.CancelledError

    def __init__(self, on_sleep=None) -> None:
        self.slept: list[float] = []
        self._on_sleep = on_sleep

    async def sleep(self, delay):
        self.slept.append(delay)
        if self._on_sleep is not None:
            self._on_sleep(delay)
        await asyncio.sleep(0)

    def create_task(self, coro):
        return asyncio.create_task(coro)


@pytest.fixture
def redis(monkeypatch) -> FakeRedis:
    return install_fake_redis(monkeypatch)


@pytest.fixture
def clock(monkeypatch) -> Clock:
    c = Clock()
    monkeypatch.setattr(provider_slots, "time", c)
    return c


@pytest.fixture
def ticking_clock(monkeypatch) -> Clock:
    """A clock that moves, for the tests where the deadline is the point."""
    c = Clock(step=0.005)
    monkeypatch.setattr(provider_slots, "time", c)
    return c


@pytest.fixture
def fast_polling(monkeypatch):
    """Poll in milliseconds, so a queue drains inside a test rather than a coffee break."""
    install_fast_polling(monkeypatch)


# ── The lease itself ──────────────────────────────────────────────────────────


async def test_a_lease_admits_up_to_the_limit_and_no_further(redis, clock):
    kwargs = {"limit": 2, "ttl": 60.0}
    first = await provider_slots.acquire(KIND_LLM, "llamacpp", "gpu:8080", **kwargs)
    second = await provider_slots.acquire(KIND_LLM, "llamacpp", "gpu:8080", **kwargs)
    third = await provider_slots.acquire(KIND_LLM, "llamacpp", "gpu:8080", **kwargs)

    assert first is not None and second is not None
    assert third is None
    # A refused acquire must leave nothing behind, or the third caller has
    # silently consumed the fourth caller's slot.
    assert redis.in_use(KIND_LLM, "llamacpp", "gpu:8080") == 2

    await provider_slots.release(first)
    fourth = await provider_slots.acquire(KIND_LLM, "llamacpp", "gpu:8080", **kwargs)
    assert fourth is not None
    assert redis.in_use(KIND_LLM, "llamacpp", "gpu:8080") == 2


async def test_a_crashed_holders_lease_expires_rather_than_pinning_the_slot(
    redis, clock
):
    """The reason a slot is a lease and not a lock."""
    held = await provider_slots.acquire(
        KIND_ASR, "local_whisper", "asr:9000", limit=1, ttl=300.0
    )
    assert held is not None
    assert (
        await provider_slots.acquire(
            KIND_ASR, "local_whisper", "asr:9000", limit=1, ttl=300.0
        )
        is None
    )

    # The worker holding it is killed: nothing releases, nothing renews.
    clock.advance(301.0)

    recovered = await provider_slots.acquire(
        KIND_ASR, "local_whisper", "asr:9000", limit=1, ttl=300.0
    )
    assert recovered is not None
    assert redis.in_use(KIND_ASR, "local_whisper", "asr:9000") == 1


async def test_renewing_a_lease_does_not_surrender_its_place(redis, clock):
    """Rank comes from admission order, not from expiry — see the module docstring.

    If it came from expiry, this is the sequence that would put two workers on a
    one-slot GPU: the holder renews (pushing its expiry to the back), a newcomer
    arrives with an earlier expiry, and the newcomer reads itself as rank 0.
    """
    holder = await provider_slots.acquire(
        KIND_ASR, "local_whisper", "asr:9000", limit=1, ttl=300.0
    )
    assert holder is not None

    clock.advance(100.0)
    assert await provider_slots.renew(holder) is True

    assert (
        await provider_slots.acquire(
            KIND_ASR, "local_whisper", "asr:9000", limit=1, ttl=300.0
        )
        is None
    )

    # And a lease that really was lost reports it rather than quietly re-adding
    # itself alongside whoever took over.
    await provider_slots.release(holder)
    assert await provider_slots.renew(holder) is False


async def test_a_renewed_lease_keeps_its_slot_past_its_first_ttl(redis, clock):
    """#1688: the order key was never renewed, so it ran out during a long
    track. The next session then ranked first and took a slot still in use."""
    ttl = provider_slots.ASR_LEASE_TTL_SECONDS
    held = await provider_slots.acquire(KIND_ASR, "local", "gpu", limit=1, ttl=ttl)
    for _ in range(6):
        clock.advance(provider_slots.ASR_RENEW_SECONDS)
        assert await provider_slots.renew(held)

    assert (
        await provider_slots.acquire(KIND_ASR, "local", "gpu", limit=1, ttl=ttl) is None
    )
    assert redis.in_use(KIND_ASR, "local", "gpu") == 1

    # Both halves run out together once nobody renews them, and neither stays.
    clock.advance(ttl * 2)
    await redis.get("anything")
    assert not redis.zsets


async def test_a_short_lease_does_not_shorten_a_long_one(redis, clock):
    """#1688: LLM leases last as long as their call's timeout. A short call
    beside a long one must not make the long one's slot run out early."""
    long = await provider_slots.acquire(KIND_ASR, "local", "gpu", limit=2, ttl=3600)
    short = await provider_slots.acquire(KIND_ASR, "local", "gpu", limit=2, ttl=60)
    await provider_slots.release(short)
    clock.advance(600)

    assert redis.in_use(KIND_ASR, "local", "gpu") == 1
    assert (
        await provider_slots.acquire(KIND_ASR, "local", "gpu", limit=1, ttl=60) is None
    )
    await provider_slots.release(long)
    assert await provider_slots.acquire(KIND_ASR, "local", "gpu", limit=1, ttl=60)


async def test_looking_at_the_queue_does_not_stop_it(redis, clock):
    """#1688: the admin page dropped a dead lease but left its place in the
    order, which outranked every session after it."""
    assert await provider_slots.acquire(KIND_ASR, "local", "gpu", limit=1, ttl=300)
    clock.advance(301)

    (row,) = await provider_slots.queue_snapshot()
    assert row["in_use"] == 0
    assert redis.in_use(KIND_ASR, "local", "gpu") == 1, "looking changed the queue"

    assert await provider_slots.acquire(KIND_ASR, "local", "gpu", limit=1, ttl=300)


async def test_a_place_no_lease_holds_is_cleared(redis, clock):
    """A queue already stuck by an earlier version frees itself (#1688)."""
    assert await provider_slots.acquire(KIND_ASR, "local", "gpu", limit=1, ttl=300)
    redis.zsets[provider_slots.slot_key(KIND_ASR, "local", "gpu")].clear()

    assert await provider_slots.acquire(KIND_ASR, "local", "gpu", limit=1, ttl=300)


async def test_an_undeclared_limit_never_refuses_but_is_still_counted(redis, clock):
    """Anthropic and OpenAI declare nothing; the admin view must still see them."""
    leases = [
        await provider_slots.acquire(
            KIND_LLM, "anthropic", "api.anthropic.com", limit=None, ttl=60.0
        )
        for _ in range(5)
    ]
    assert all(lease is not None for lease in leases)
    assert redis.in_use(KIND_LLM, "anthropic", "api.anthropic.com") == 5


async def test_redis_being_unreachable_fails_open(monkeypatch, clock):
    """A Redis outage must not also stop every transcription in the product."""

    class Broken:
        def __getattr__(self, name):
            raise ConnectionError("redis is down")

    monkeypatch.setattr(provider_slots, "_redis", lambda: Broken())
    lease = await provider_slots.acquire(
        KIND_ASR, "local_whisper", "asr:9000", limit=1, ttl=60.0
    )
    assert lease is not None
    assert lease.degraded is True
    await provider_slots.release(lease)  # must not raise


# ── One process, many event loops (#573) ──────────────────────────────────────


def test_the_cap_survives_a_worker_running_each_task_in_its_own_loop(monkeypatch):
    """A Celery worker is one process and a new ``asyncio.run`` per task.

    A Redis connection belongs to the loop it was opened on, so one cached for
    the *process* answers the next task with ``RuntimeError: Event loop is
    closed``. Failing open then turns the cap off for everything a worker does
    after its first task — which is what #573 was: every LLM call in the
    post-session fan-out logging "running without a concurrency cap for this
    call" and meaning it.

    Deliberately a synchronous test with real ``asyncio.run`` calls in it. The
    bug is entirely about the boundary between loops, so a test that stayed
    inside one could not see it.
    """
    state, pools = install_loop_bound_redis(monkeypatch)
    host = "10.3.0.28:8090"
    granted = []

    async def one_task():
        granted.append(
            await provider_slots.acquire(KIND_LLM, "llamacpp", host, limit=2, ttl=60.0)
        )

    asyncio.run(one_task())
    asyncio.run(one_task())

    # Both real leases, neither the "we could not reach Redis" consolation prize.
    assert [lease.degraded for lease in granted] == [False, False]
    # And both are in Redis, so the two tasks are counting the same two slots.
    assert state.in_use(KIND_LLM, "llamacpp", host) == 2

    # Which is the point: a third task finds the cap reached and is refused.
    asyncio.run(one_task())
    assert granted[2] is None

    # Three loops, three pools — nothing was carried over a loop boundary.
    assert len(pools) == 3


# ── Declared defaults and the operator override ───────────────────────────────


def test_the_declared_defaults_match_how_each_provider_actually_serves():
    assert OllamaProvider().capabilities.concurrency_limit == 1
    assert LlamaCppProvider().capabilities.concurrency_limit == 2
    assert LocalWhisperProvider("http://asr:9000").capabilities.concurrency_limit == 1
    # Hosted providers police themselves; a guessed number could only be wrong.
    assert AnthropicProvider().capabilities.concurrency_limit is None
    assert OpenAiProvider().capabilities.concurrency_limit is None


def test_the_env_override_beats_the_declared_default(monkeypatch):
    settings = provider_slots.settings
    monkeypatch.setattr(settings, "qb_llm_concurrency_limit", None, raising=False)
    monkeypatch.setattr(settings, "qb_asr_concurrency_limit", None, raising=False)
    assert provider_slots.resolve_limit(KIND_LLM, 2) == 2
    assert provider_slots.resolve_limit(KIND_ASR, 1) == 1

    # The self-hoster running --parallel 4 says so, and is believed.
    monkeypatch.setattr(settings, "qb_llm_concurrency_limit", 4, raising=False)
    assert provider_slots.resolve_limit(KIND_LLM, 2) == 4
    # ...and it does not leak across kinds.
    assert provider_slots.resolve_limit(KIND_ASR, 1) == 1

    monkeypatch.setattr(settings, "qb_asr_concurrency_limit", 3, raising=False)
    assert provider_slots.resolve_limit(KIND_ASR, 1) == 3
    # An override also applies where nothing was declared at all.
    assert provider_slots.resolve_limit(KIND_LLM, None) == 4


def test_a_zero_or_junk_override_is_read_as_unset(monkeypatch):
    settings = provider_slots.settings
    # Taken literally, 0 means "run nothing ever" — which nobody types into a
    # .env meaning that, and which would stop the pipeline with the queue as its
    # only explanation.
    monkeypatch.setattr(settings, "qb_llm_concurrency_limit", 0, raising=False)
    assert provider_slots.resolve_limit(KIND_LLM, 2) == 2
    monkeypatch.setattr(settings, "qb_llm_concurrency_limit", -1, raising=False)
    assert provider_slots.resolve_limit(KIND_LLM, 2) == 2
    monkeypatch.setattr(settings, "qb_llm_concurrency_limit", "nonsense", raising=False)
    assert provider_slots.resolve_limit(KIND_LLM, 2) == 2
    # Nothing declared and nothing overridden is genuinely uncapped.
    monkeypatch.setattr(settings, "qb_llm_concurrency_limit", None, raising=False)
    assert provider_slots.resolve_limit(KIND_LLM, None) is None


def test_the_slot_key_is_per_endpoint_not_per_adapter():
    """Two llama.cpp boxes have four slots between them, not two."""
    assert provider_slots.endpoint_host("http://gpu-a:8080/v1") == "gpu-a:8080"
    assert provider_slots.endpoint_host("https://api.anthropic.com/v1/messages") == (
        "api.anthropic.com"
    )
    # A URL with no scheme is still a host, not a path.
    assert provider_slots.endpoint_host("gpu-b:8080") == "gpu-b:8080"
    assert provider_slots.endpoint_host("") == "unspecified"
    assert provider_slots.slot_key(KIND_LLM, "llamacpp", "gpu-a:8080") != (
        provider_slots.slot_key(KIND_LLM, "llamacpp", "gpu-b:8080")
    )


# ── process_audio: a queue, not a failure ─────────────────────────────────────


def _identity(owner_id: str, label: str):
    return types.SimpleNamespace(owner_id=owner_id, label=label, role="player")


@pytest.fixture
def stub_process_audio_preamble(monkeypatch, tmp_path):
    """Everything ``process_audio`` does before it needs a transcription slot.

    Stubbed rather than fixtured because none of it is what this test is about,
    and the real versions want a committed session row, real multi-hour WAVs and
    a configured Whisper endpoint. What the test does need to stay real is the
    order: the slot decision has to happen before any provider request.
    """
    from app.services import (
        audio_path_service,
        campaign_service,
        game_system_service,
        recorded_tracks,
        settings_service,
        speaker_service,
        transcript_assembly,
    )
    from app.tasks import recording_tasks
    from app.providers.llm import LLMConfig
    from app.services.settings_service import WhisperConfig

    session_dir = tmp_path / "session"
    session_dir.mkdir()
    (session_dir / "111.wav").write_bytes(b"RIFF")
    (session_dir / "speakers.json").write_text(json.dumps({"111": "Kira"}))

    monkeypatch.setattr(
        audio_path_service, "validate_audio_path", lambda *a, **k: session_dir
    )
    monkeypatch.setattr(
        transcript_assembly, "check_tracks_cover_session", lambda *a, **k: None
    )
    monkeypatch.setattr(
        recorded_tracks, "drop_silent_tracks", lambda tracks: (tracks, [])
    )

    async def _no_campaign(*a, **k):
        return None

    monkeypatch.setattr(campaign_service, "get_campaign_even_in_trash", _no_campaign)
    monkeypatch.setattr(
        game_system_service, "resolve_system_prompt_context", _no_campaign
    )

    async def _identities(*a, **k):
        return [_identity("111", "Kira")]

    monkeypatch.setattr(speaker_service, "resolve_speakers", _identities)
    monkeypatch.setattr(speaker_service, "format_legend", lambda ids: "Kira = Kira")

    whisper = WhisperConfig(
        endpoint_url="http://asr:9000", api_key="", provider="local_whisper"
    )
    llm = LLMConfig(
        endpoint_url="http://gpu:8080", api_key="", model="m", provider="llamacpp"
    )

    async def _whisper(*a, **k):
        return whisper

    async def _llm(*a, **k):
        return llm

    async def _vad(*a, **k):
        return None

    monkeypatch.setattr(settings_service, "get_whisper_config", _whisper)
    monkeypatch.setattr(settings_service, "get_llm_config", _llm)
    monkeypatch.setattr(settings_service, "get_vad_config", _vad)

    async def _no_vocabulary(*a, **k):
        return ()

    monkeypatch.setattr(recording_tasks, "resolve_asr_vocabulary", _no_vocabulary)

    return session_dir


@pytest.fixture
def usage_rows(monkeypatch) -> list[str]:
    """Every usage row (#357) this task would write, by status.

    Spied rather than written, because ``record_session_usage`` wants a real
    session and a real transaction and this file has neither. What matters here
    is only *whether* a row is written — a re-queued run has consumed nothing,
    so a row for it would be a charge for work that never happened.
    """
    from app.services import usage_service

    written: list[str] = []

    async def _spy(db, *, status, **kwargs):
        written.append(status)
        return None

    monkeypatch.setattr(usage_service, "record_session_usage", _spy)
    return written


@pytest.fixture
def no_transcription(monkeypatch):
    """Stop the pipeline where transcription would begin.

    Separate from the preamble because one test below deliberately *does* let
    the request happen — against a scripted wire fake — to prove a 429 from the
    provider is handled. Everything else stops here, so a missing transport
    stub can never turn into a real request to a real endpoint.
    """
    from app.services import audio_service

    async def _transcribe(*a, **k):
        raise RuntimeError("transcription stopped here on purpose")

    monkeypatch.setattr(audio_service, "transcribe_with_optional_vad", _transcribe)


_FAKE_SESSION_ROWS: dict[str, types.SimpleNamespace] = {}


async def _load_fake_session(session_id: str) -> types.SimpleNamespace:
    """The row ``fake_task_db`` handed the task, so a test can read it back."""
    return _FAKE_SESSION_ROWS[session_id]


@pytest.fixture
def fake_task_db(monkeypatch):
    """``task_session`` yielding a session row that exists only for this test."""
    from contextlib import asynccontextmanager

    session_id = uuid.uuid4()
    row = types.SimpleNamespace(
        id=session_id,
        campaign_id=uuid.uuid4(),
        transcript_updated_at=None,
        audio_processed_at=None,
        canonical_names=[],
        audio_processing_status=AudioProcessingStatus.processing,
        audio_processing_error=None,
        # Present on every real Session row, and read by the failure path when
        # it tells the bot which session broke (#372). None here on purpose:
        # an untitled, unconfirmed session is the case the bot has to survive.
        title=None,
        confirmed_time=None,
    )
    _FAKE_SESSION_ROWS[str(session_id)] = row

    class _Db:
        async def get(self, model, pk):
            return row

        async def execute(self, *a, **k):
            return None

        def add(self, obj):
            pass

        async def refresh(self, *a, **k):
            pass

        async def rollback(self):
            pass

        async def commit(self):
            pass

    @asynccontextmanager
    async def _session():
        yield _Db()

    monkeypatch.setattr("app.database.task_session", _session)
    return str(session_id)


def test_process_audio_requeues_itself_when_the_transcriber_is_busy(
    redis,
    clock,
    stub_process_audio_preamble,
    no_transcription,
    fake_task_db,
    usage_rows,
):
    """The core of #356: a busy transcriber costs latency, not a failed session.

    Asserted at two points, because either alone would be misleading. The retry
    must carry a short flat countdown — that is what makes a burst drain in
    order-ish rather than in an exponential fan-out — and *no request may have
    been made*, because a queue that still sends the request is not a queue.
    """
    from app.tasks.recording_tasks import process_audio

    # Somebody else already holds the single slot this endpoint declares.
    other = asyncio.run(
        provider_slots.acquire(
            KIND_ASR, "local_whisper", "asr:9000", limit=1, ttl=300.0
        )
    )
    assert other is not None

    retries: list[dict] = []

    def _fake_retry(**kwargs):
        # Celery's own exception type, not a stand-in: the task distinguishes
        # "re-queued" from "out of retries" by catching exactly this, and a
        # stand-in would send the test down the give-up path instead.
        retries.append(kwargs)
        return CeleryRetry()

    with patch.object(process_audio, "retry", _fake_retry), patch(
        "httpx.AsyncClient"
    ) as client:
        with pytest.raises(CeleryRetry):
            process_audio.run(fake_task_db, "/audio/session", "", "", 3600)

    assert client.call_count == 0, "a queued session must not touch the provider"
    assert len(retries) == 1
    countdown = retries[0]["countdown"]
    assert (
        provider_slots.ASR_RETRY_MIN_SECONDS
        <= countdown
        <= provider_slots.ASR_RETRY_MAX_SECONDS
    )
    # Nor for a session that never got a slot at all (#357).
    assert usage_rows == []
    # Large enough that a Saturday-night burst drains rather than giving up.
    assert retries[0]["max_retries"] == provider_slots.ASR_QUEUE_MAX_RETRIES

    # And the GM's page has something to say in the meantime.
    waiting = json.loads(redis.strings[provider_slots.session_wait_key(fake_task_db)])
    assert waiting["kind"] == KIND_ASR
    assert waiting["position"] == 1
    assert waiting["estimated_seconds"] > 0


def test_process_audio_takes_the_slot_when_one_is_free(
    redis,
    clock,
    stub_process_audio_preamble,
    no_transcription,
    fake_task_db,
    usage_rows,
):
    """The counterpart: with a slot free, the task gets on with it.

    It proceeds past the acquire into the transcription — stopped here by the
    fixture — and the assertions are that it did *not* re-queue and that the
    slot came back. A task that dies mid-transcription must not leave a GPU
    reserved for the length of its lease.
    """
    from app.tasks.recording_tasks import process_audio

    retries: list[dict] = []

    def _fake_retry(**kwargs):
        retries.append(kwargs)
        return RuntimeError("should not be reached")

    with patch.object(process_audio, "retry", _fake_retry):
        with pytest.raises(RuntimeError, match="on purpose"):
            process_audio.run(fake_task_db, "/audio/session", "", "", 3600)

    assert retries == []
    assert redis.in_use(KIND_ASR, "local_whisper", "asr:9000") == 0
    # Nothing to tell the GM about: it never waited.
    assert provider_slots.session_wait_key(fake_task_db) not in redis.strings
    # The control for the two re-queue cases above: a run that genuinely failed
    # *does* write its row (#357), so "no row" there is a real distinction and
    # not the spy simply never firing.
    assert usage_rows == ["failed"]


def test_process_audio_requeues_when_the_transcriber_returns_429(
    redis, clock, stub_process_audio_preamble, fake_task_db, usage_rows, monkeypatch
):
    """Our cap said there was room and the provider disagreed.

    Which is not hypothetical and not a misconfiguration: a shared GPU box, a
    gateway in front of it, or a managed endpoint's per-account limit all look
    exactly like this, and none of them are things the adapter's declared figure
    can know about. So a 429 is the same answer as a full slot arriving from the
    other direction — come back later — and must not be the red banner and Retry
    button a failed transcription gets, because there is nothing for the GM to
    fix and pressing Retry only adds a second copy to the same queue.

    Driven through the real adapter against a scripted wire, so this exercises
    the actual 429 path in ``LocalWhisperProvider`` rather than a stand-in for
    it. ``install_transport`` replaces ``httpx.AsyncClient`` at the constructor.
    """
    from app.tasks.recording_tasks import process_audio
    from tests.conformance.stubs import WhisperFake, install_transport

    fake = WhisperFake(status_code=429, retry_after="7")
    install_transport(monkeypatch, fake.handler)

    retries: list[dict] = []

    def _fake_retry(**kwargs):
        retries.append(kwargs)
        return CeleryRetry()

    with patch.object(process_audio, "retry", _fake_retry):
        with pytest.raises(CeleryRetry):
            process_audio.run(fake_task_db, "/audio/session", "", "", 3600)

    # The provider's own advice, honoured rather than overridden by our jitter:
    # it knows when it will take us and we do not.
    assert len(retries) == 1
    assert retries[0]["countdown"] == 7
    assert retries[0]["max_retries"] == provider_slots.ASR_QUEUE_MAX_RETRIES
    assert fake.requests, "the adapter should have reached the wire"

    # Not failed. This is the assertion the whole case exists for.
    session = asyncio.run(_load_fake_session(fake_task_db))
    assert session.audio_processing_status != AudioProcessingStatus.failed
    assert session.audio_processing_error is None

    # And the slot is back, so the next session in the burst is not blocked
    # behind one the provider has told us to stop sending.
    assert redis.in_use(KIND_ASR, "local_whisper", "asr:9000") == 0

    # No usage row either (#357). A re-queued run consumed nothing — no
    # transcription completed and no LLM call was made — so a `failed` row would
    # be a charge for work that never happened, written afresh every twenty
    # seconds for as long as the queue stays full. The attempt that eventually
    # runs records what it actually cost.
    assert usage_rows == []


def test_a_hostile_retry_after_cannot_park_a_session_for_a_day(
    redis, clock, stub_process_audio_preamble, fake_task_db, monkeypatch
):
    """Honouring the header is right; honouring it unbounded is not.

    ``Retry-After`` is the one number in this path chosen by somebody else's
    server, and a misconfigured gateway sending a day of it would take a session
    out of the pipeline until an admin noticed.
    """
    from app.tasks.recording_tasks import process_audio
    from tests.conformance.stubs import WhisperFake, install_transport

    install_transport(
        monkeypatch, WhisperFake(status_code=429, retry_after="86400").handler
    )

    retries: list[dict] = []

    def _fake_retry(**kwargs):
        retries.append(kwargs)
        return CeleryRetry()

    with patch.object(process_audio, "retry", _fake_retry):
        with pytest.raises(CeleryRetry):
            process_audio.run(fake_task_db, "/audio/session", "", "", 3600)

    assert retries[0]["countdown"] == provider_slots.ASR_RETRY_AFTER_MAX_SECONDS


def test_a_429_with_no_retry_after_falls_back_to_the_queue_countdown(
    redis, clock, stub_process_audio_preamble, fake_task_db, monkeypatch
):
    """Nobody has an opinion, so the flat jittered interval applies."""
    from app.tasks.recording_tasks import process_audio
    from tests.conformance.stubs import WhisperFake, install_transport

    install_transport(monkeypatch, WhisperFake(status_code=429).handler)

    retries: list[dict] = []

    def _fake_retry(**kwargs):
        retries.append(kwargs)
        return CeleryRetry()

    with patch.object(process_audio, "retry", _fake_retry):
        with pytest.raises(CeleryRetry):
            process_audio.run(fake_task_db, "/audio/session", "", "", 3600)

    assert (
        provider_slots.ASR_RETRY_MIN_SECONDS
        <= retries[0]["countdown"]
        <= provider_slots.ASR_RETRY_MAX_SECONDS
    )


# ── The in-task wait ──────────────────────────────────────────────────────────


async def test_an_in_task_wait_acquires_as_soon_as_a_slot_frees(
    redis, clock, fast_polling
):
    """Summarisation waits in place rather than re-running the transcription."""
    held = await provider_slots.acquire(
        KIND_LLM, "llamacpp", "gpu:8080", limit=1, ttl=60.0
    )
    assert held is not None

    async def _free_it_shortly():
        await asyncio.sleep(0.02)
        await provider_slots.release(held)

    releaser = asyncio.create_task(_free_it_shortly())
    lease = await provider_slots.acquire_waiting(
        KIND_LLM, "llamacpp", "gpu:8080", limit=1, ttl=60.0, wait_seconds=5.0
    )
    await releaser

    assert lease is not None
    assert redis.in_use(KIND_LLM, "llamacpp", "gpu:8080") == 1
    await provider_slots.release(lease)


async def test_a_request_path_fails_fast_rather_than_hanging(redis, clock):
    """``/ask`` and the admin Test button: somebody is watching a spinner."""
    held = await provider_slots.acquire(
        KIND_LLM, "llamacpp", "gpu:8080", limit=1, ttl=60.0
    )
    assert held is not None

    with pytest.raises(ProviderBusy) as exc:
        await provider_slots.acquire_waiting(
            KIND_LLM, "llamacpp", "gpu:8080", limit=1, ttl=60.0, wait_seconds=0.0
        )
    # The message has to distinguish our queue from their outage, or it becomes
    # a support ticket about a provider that is working perfectly.
    assert "was not contacted" in str(exc.value)
    assert "QB_LLM_CONCURRENCY_LIMIT" in str(exc.value)


async def test_a_wait_inside_a_request_becomes_a_fail_fast(redis, clock):
    """The rule that cannot be forgotten by a call site that does not know it.

    Two of the workbench's generation endpoints run a tool synchronously inside
    the request, through the same ``generate_structured_text`` a Celery task
    uses. Threading "do not wait" down from each of them would work today and
    break the next time somebody adds a third; the flag is set at the boundary
    instead, so a wait asked for anywhere inside a request is refused.
    """
    held = await provider_slots.acquire(
        KIND_LLM, "llamacpp", "gpu:8080", limit=1, ttl=60.0
    )
    assert held is not None

    token = provider_slots.serving_a_request.set(True)
    try:
        with pytest.raises(ProviderBusy):
            # A ceiling long enough that waiting would hang the test outright.
            await provider_slots.acquire_waiting(
                KIND_LLM, "llamacpp", "gpu:8080", limit=1, ttl=60.0, wait_seconds=900.0
            )
    finally:
        provider_slots.serving_a_request.reset(token)


async def test_the_middleware_sets_request_scope(
    gm_client, db, ready_audio_session, redis
):
    """And the flag really is set, through the real middleware stack.

    Asserted from inside a handler rather than by inspecting the middleware,
    because the thing that could quietly break is context propagation across
    Starlette's task boundary — which only a real request exercises.
    """
    ready_audio_session.audio_processing_status = AudioProcessingStatus.processing
    await db.flush()

    seen: list[bool] = []
    original = provider_slots.read_session_wait

    async def _spy(session_id):
        seen.append(provider_slots.serving_a_request.get())
        return await original(session_id)

    with patch.object(provider_slots, "read_session_wait", _spy):
        resp = await gm_client.get(f"/api/sessions/{ready_audio_session.id}")

    assert resp.status_code == 200
    assert seen == [True]
    # ...and it does not leak out of the request it belongs to.
    assert provider_slots.serving_a_request.get() is False


async def test_a_wait_that_never_resolves_gives_up_and_cleans_up(
    redis, ticking_clock, fast_polling
):
    held = await provider_slots.acquire(
        KIND_LLM, "llamacpp", "gpu:8080", limit=1, ttl=60.0
    )
    assert held is not None

    with pytest.raises(ProviderBusy):
        await provider_slots.acquire_waiting(
            KIND_LLM,
            "llamacpp",
            "gpu:8080",
            limit=1,
            ttl=60.0,
            wait_seconds=0.05,
            session_id="s-1",
        )

    # The waiter must not linger in the queue count, or every later estimate is
    # inflated by ghosts.
    assert await provider_slots.waiting_count(KIND_LLM, "llamacpp", "gpu:8080") == 0
    assert await provider_slots.read_session_wait("s-1") is None


# ── 429 ───────────────────────────────────────────────────────────────────────


async def test_a_429_releases_the_slot_and_honours_retry_after(
    redis, clock, monkeypatch
):
    """Sitting on a slot through a backoff starves everyone else for no gain."""
    key = provider_slots.slot_key(KIND_LLM, "anthropic", "api.anthropic.com")
    in_use_during_backoff: list[int] = []

    shim = AsyncioShim(
        on_sleep=lambda _d: in_use_during_backoff.append(len(redis.zsets.get(key, {})))
    )
    monkeypatch.setattr(provider_slots, "asyncio", shim)

    attempts = {"n": 0}

    async def _call():
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise ProviderRateLimited(
                "rate limited", provider="anthropic", retry_after=7.0
            )
        return "ok"

    result = await provider_slots.run_with_slot(
        _call,
        kind=KIND_LLM,
        provider="anthropic",
        host="api.anthropic.com",
        limit=1,
        ttl=60.0,
        wait_seconds=0.0,
    )

    assert result == "ok"
    assert attempts["n"] == 2
    # Waited exactly as long as the provider asked, and did so holding nothing.
    assert shim.slept == [7.0]
    assert in_use_during_backoff == [0]


async def test_a_persistent_429_surfaces_the_typed_error(redis, clock, monkeypatch):
    monkeypatch.setattr(provider_slots, "asyncio", AsyncioShim())

    attempts = {"n": 0}

    async def _call():
        attempts["n"] += 1
        raise ProviderRateLimited("rate limited", provider="openai", retry_after=1.0)

    with pytest.raises(ProviderRateLimited):
        await provider_slots.run_with_slot(
            _call,
            kind=KIND_LLM,
            provider="openai",
            host="api.openai.com",
            limit=None,
            ttl=60.0,
            wait_seconds=0.0,
        )

    assert attempts["n"] == provider_slots.RATE_LIMIT_MAX_ATTEMPTS
    assert redis.in_use(KIND_LLM, "openai", "api.openai.com") == 0


async def test_other_failures_are_not_mistaken_for_a_busy_provider(
    redis, clock, monkeypatch
):
    """A broken provider must look broken, not like a slow queue."""
    monkeypatch.setattr(provider_slots, "asyncio", AsyncioShim())
    attempts = {"n": 0}

    async def _call():
        attempts["n"] += 1
        raise RuntimeError("llama.cpp returned 500")

    with pytest.raises(RuntimeError, match="500"):
        await provider_slots.run_with_slot(
            _call,
            kind=KIND_LLM,
            provider="llamacpp",
            host="gpu:8080",
            limit=2,
            ttl=60.0,
            wait_seconds=0.0,
        )
    assert attempts["n"] == 1
    assert redis.in_use(KIND_LLM, "llamacpp", "gpu:8080") == 0


async def test_an_adapters_own_429_type_is_honoured_too(redis, clock, monkeypatch):
    """Recognised by shape, not by class.

    #359 landed ``ProviderRateLimitError`` under ``app.providers`` with the same
    ``retry_after``, and more adapters will bring more types. Matching on
    ``status_code == 429`` means a new one is honoured without being added to a
    tuple somebody has to remember — forgetting silently converts "wait 30
    seconds" into a failed session.
    """
    monkeypatch.setattr(provider_slots, "asyncio", shim := AsyncioShim())

    class SomeAdaptersOwnError(RuntimeError):
        status_code = 429
        retry_after = 4.0
        provider = "stub_asr"

    attempts = {"n": 0}

    async def _call():
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise SomeAdaptersOwnError("throttled")
        return "ok"

    assert (
        await provider_slots.run_with_slot(
            _call,
            kind=KIND_ASR,
            provider="stub_asr",
            host="asr:9000",
            limit=1,
            ttl=60.0,
            wait_seconds=0.0,
        )
        == "ok"
    )
    assert shim.slept == [4.0]

    # And a typed provider error that is *not* a 429 is left alone.
    class NotAThrottle(RuntimeError):
        status_code = 503

    assert provider_slots.as_rate_limit(NotAThrottle("down")) is None


def test_a_429_response_becomes_a_typed_error_with_its_retry_after():
    import httpx

    response = httpx.Response(429, headers={"Retry-After": "12"})
    with pytest.raises(ProviderRateLimited) as exc:
        provider_slots.raise_for_rate_limit(response, provider="openai")
    assert exc.value.retry_after == 12.0
    assert exc.value.provider == "openai"

    # A 500 is left entirely alone for the transport's own handling.
    provider_slots.raise_for_rate_limit(httpx.Response(500), provider="openai")
    # ...as is a 429 with no header, which still needs to be a rate limit.
    with pytest.raises(ProviderRateLimited) as bare:
        provider_slots.raise_for_rate_limit(httpx.Response(429), provider="openai")
    assert bare.value.retry_after is None


# ── The burst ─────────────────────────────────────────────────────────────────


async def test_a_burst_of_sessions_never_exceeds_the_declared_limit(
    redis, ticking_clock, fast_polling
):
    """Eight sessions, two slots, and the property the whole issue is about.

    Everything else here tests a mechanism; this tests the outcome. It is the
    Friday-and-Saturday shape the issue describes, and it asserts both halves of
    "a burst should cost latency, not failures": the provider never sees more
    than two concurrent calls, and every session finishes.
    """
    limit = 2
    sessions = 8
    live = 0
    peak = 0
    completed: list[int] = []

    async def _one(index: int) -> None:
        nonlocal live, peak

        async def _call() -> int:
            nonlocal live, peak
            live += 1
            peak = max(peak, live)
            try:
                # A real generation; the await is what lets the others interleave
                # and is therefore where an over-admission would show up.
                await asyncio.sleep(0.01)
                return index
            finally:
                live -= 1

        completed.append(
            await provider_slots.run_with_slot(
                _call,
                kind=KIND_LLM,
                provider="llamacpp",
                host="gpu:8080",
                limit=limit,
                ttl=60.0,
                wait_seconds=10.0,
                session_id=f"session-{index}",
            )
        )

    await asyncio.gather(*(_one(i) for i in range(sessions)))

    assert (
        peak <= limit
    ), f"provider saw {peak} concurrent calls against a limit of {limit}"
    assert peak == limit, "the cap should be used, not merely respected"
    assert sorted(completed) == list(range(sessions)), "every session must finish"
    assert redis.in_use(KIND_LLM, "llamacpp", "gpu:8080") == 0
    assert await provider_slots.waiting_count(KIND_LLM, "llamacpp", "gpu:8080") == 0

    # The wait estimate now has real measurements behind it rather than a guess.
    measured = await provider_slots.typical_hold_seconds(
        KIND_LLM, "llamacpp", "gpu:8080"
    )
    assert 0 < measured < provider_slots._DEFAULT_HOLD_SECONDS[KIND_LLM]
    for index in range(sessions):
        assert await provider_slots.read_session_wait(f"session-{index}") is None


# ── What the two views report ─────────────────────────────────────────────────


async def test_the_queue_snapshot_describes_every_endpoint_seen(redis, clock):
    busy = await provider_slots.acquire(
        KIND_ASR, "local_whisper", "asr:9000", limit=1, ttl=300.0
    )
    assert busy is not None
    assert (
        await provider_slots.acquire(
            KIND_ASR, "local_whisper", "asr:9000", limit=1, ttl=300.0
        )
        is None
    )
    idle = await provider_slots.acquire(
        KIND_LLM, "llamacpp", "gpu:8080", limit=2, ttl=60.0
    )
    await provider_slots.release(idle)

    rows = {
        (r["kind"], r["provider"]): r for r in await provider_slots.queue_snapshot()
    }

    assert set(rows) == {(KIND_ASR, "local_whisper"), (KIND_LLM, "llamacpp")}
    assert rows[(KIND_ASR, "local_whisper")]["in_use"] == 1
    assert rows[(KIND_ASR, "local_whisper")]["limit"] == 1
    assert rows[(KIND_ASR, "local_whisper")]["host"] == "asr:9000"
    # An idle provider is still listed: "nothing queued" and "I cannot see it"
    # must not look the same on an admin page.
    assert rows[(KIND_LLM, "llamacpp")]["in_use"] == 0

    # The busy endpoint has never released a lease: no history, so "busy" not
    # "stuck" (ADMIN-14, §3.2) — a first-ever request in flight must not read
    # as an alarm.
    assert rows[(KIND_ASR, "local_whisper")]["last_finished_at"] is None
    assert rows[(KIND_ASR, "local_whisper")]["verdict"] == "busy"
    # The idle one released cleanly and has nothing in use or waiting: free.
    assert rows[(KIND_LLM, "llamacpp")]["last_finished_at"] is not None
    assert rows[(KIND_LLM, "llamacpp")]["verdict"] == "free"


async def test_a_provider_busy_since_its_last_finish_is_stuck_after_40_minutes(
    redis, clock
):
    """ "Nothing has finished in 40 minutes" reads as stuck; "4 minutes ago"
    reads as merely busy (ADMIN-14, §3.2's drawn example)."""
    first = await provider_slots.acquire(
        KIND_LLM, "llamacpp", "gpu:8080", limit=1, ttl=6000.0
    )
    await provider_slots.release(first)

    still_held = await provider_slots.acquire(
        KIND_LLM, "llamacpp", "gpu:8080", limit=1, ttl=6000.0
    )
    assert still_held is not None

    clock.advance(4 * 60)
    rows = {r["provider"]: r for r in await provider_slots.queue_snapshot()}
    assert rows["llamacpp"]["verdict"] == "busy"

    clock.advance(37 * 60)  # 41 minutes since the one release
    rows = {r["provider"]: r for r in await provider_slots.queue_snapshot()}
    assert rows["llamacpp"]["verdict"] == "stuck"


async def test_admin_queue_endpoint_reports_the_declared_shape(
    admin_client, redis, clock
):
    lease = await provider_slots.acquire(
        KIND_ASR, "local_whisper", "asr:9000", limit=1, ttl=300.0
    )
    assert lease is not None

    resp = await admin_client.get("/api/admin/ai/queue")
    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body, list) and body

    row = body[0]
    assert set(row) == {
        "kind",
        "provider",
        "host",
        "limit",
        "in_use",
        "waiting",
        "estimated_wait_seconds",
        "last_finished_at",
        "verdict",
    }
    assert row["kind"] == KIND_ASR
    assert row["provider"] == "local_whisper"
    assert row["in_use"] == 1
    # Nothing against this endpoint has been released yet — held, not stuck:
    # there is no history yet to call the wait unusual (ADMIN-14, §3.2).
    assert row["last_finished_at"] is None
    assert row["verdict"] == "busy"


async def test_the_queue_endpoint_is_admin_only(gm_client):
    resp = await gm_client.get("/api/admin/ai/queue")
    assert resp.status_code == 403


async def test_a_queued_session_says_so_on_its_own_page(
    gm_client, db, ready_audio_session, redis
):
    """The GM-facing half: "queued behind N" rather than a spinner and silence."""
    ready_audio_session.audio_processing_status = AudioProcessingStatus.processing
    await db.flush()

    await provider_slots.record_session_wait(
        str(ready_audio_session.id), kind=KIND_ASR, position=3, estimated_seconds=1200
    )

    resp = await gm_client.get(f"/api/sessions/{ready_audio_session.id}")
    assert resp.status_code == 200
    body = resp.json()
    assert "processing_wait" in body
    wait = body["processing_wait"]
    assert wait["kind"] == KIND_ASR
    assert wait["position"] == 3
    assert wait["estimated_seconds"] == 1200
    assert wait["since"]


async def test_a_session_that_is_not_waiting_reports_nothing(
    gm_client, ready_audio_session, redis
):
    """Additive and null by default — the ordinary session is unchanged."""
    resp = await gm_client.get(f"/api/sessions/{ready_audio_session.id}")
    assert resp.status_code == 200
    assert resp.json()["processing_wait"] is None


# ── The estimate ──────────────────────────────────────────────────────────────


async def test_the_estimate_uses_a_median_of_recent_holds(redis, clock):
    """One four-hour session must not quadruple every estimate for the evening."""
    key = provider_slots._hold_key(KIND_LLM, "llamacpp", "gpu:8080")
    redis.lists[key] = ["60", "60", "60", "60", "14400"]
    assert (
        await provider_slots.typical_hold_seconds(KIND_LLM, "llamacpp", "gpu:8080")
        == 60.0
    )

    # With nothing measured yet, a deliberately generous default: an estimate
    # that is too low reads as a broken product.
    fresh = await provider_slots.typical_hold_seconds(
        KIND_ASR, "local_whisper", "asr:9000"
    )
    assert fresh == provider_slots._DEFAULT_HOLD_SECONDS[KIND_ASR]

    # A window of instant failures is not a promise of no wait at all.
    redis.lists[provider_slots._hold_key(KIND_ASR, "local_whisper", "asr:9000")] = [
        "0.000",
        "0.000",
    ]
    assert (
        await provider_slots.typical_hold_seconds(KIND_ASR, "local_whisper", "asr:9000")
        == provider_slots._DEFAULT_HOLD_SECONDS[KIND_ASR]
    )


def test_the_estimate_counts_rounds_not_positions():
    # Four ahead of you on two lanes is two rounds of waiting, not four.
    assert (
        provider_slots.estimate_wait_seconds(position=4, limit=2, typical=60.0) == 120
    )
    assert provider_slots.estimate_wait_seconds(position=1, limit=2, typical=60.0) == 60
    # An uncapped provider is treated as one lane rather than dividing by zero.
    assert (
        provider_slots.estimate_wait_seconds(position=3, limit=None, typical=10.0) == 30
    )


def test_retry_after_accepts_both_spellings():
    assert provider_slots.parse_retry_after("30") == 30.0
    assert provider_slots.parse_retry_after(None) is None
    assert provider_slots.parse_retry_after("nonsense") is None
    # An HTTP-date form, which OpenAI has been known to send.
    from email.utils import format_datetime
    from datetime import datetime, timedelta, timezone

    later = datetime.now(timezone.utc) + timedelta(seconds=45)
    parsed = provider_slots.parse_retry_after(format_datetime(later))
    assert parsed is not None and 30 <= parsed <= 60


async def test_a_wait_keeps_its_original_start_time(redis, clock):
    """Each retry is a fresh process; re-stamping would reset the GM's clock."""
    await provider_slots.record_session_wait(
        "s-9", kind=KIND_ASR, position=1, estimated_seconds=600
    )
    first = await provider_slots.read_session_wait("s-9")

    await provider_slots.record_session_wait(
        "s-9", kind=KIND_ASR, position=4, estimated_seconds=2400
    )
    second = await provider_slots.read_session_wait("s-9")

    assert second["since"] == first["since"]
    assert second["position"] == 4

    await provider_slots.clear_session_wait("s-9")
    assert await provider_slots.read_session_wait("s-9") is None


async def test_a_429_inside_a_request_is_not_waited_out(redis):
    attempts = {"n": 0}

    async def _call():
        attempts["n"] += 1
        raise ProviderRateLimited("rate limited", provider="openai", retry_after=120)

    token = provider_slots.serving_a_request.set(True)
    try:
        with pytest.raises(ProviderRateLimited):
            await provider_slots.run_with_slot(
                _call,
                kind=KIND_LLM,
                provider="openai",
                host="api.openai.com",
                limit=None,
                ttl=60.0,
                wait_seconds=0.0,
            )
    finally:
        provider_slots.serving_a_request.reset(token)

    assert attempts["n"] == 1
    assert redis.in_use(KIND_LLM, "openai", "api.openai.com") == 0


async def test_the_queue_view_does_not_quote_redis(admin_client, monkeypatch):
    async def _down():
        raise OSError("redis://secret-host:6379 refused")

    monkeypatch.setattr(provider_slots, "queue_snapshot", _down)
    resp = await admin_client.get("/api/admin/ai/queue")
    assert resp.status_code == 503
    assert "secret-host" not in resp.text
