"""Concurrency: what each adapter declares, and that the declaration is obeyed (#359, #356).

Declaring a limit and enforcing one are different things, and #359 could only
assert the first — the enforcement case was written for real and marked
``xfail`` against #356. #356 has landed, so the marker is gone and the case is
live.

## The gate is in the caller, and that is the design

Nothing below asks the *adapter* to serialise itself, and nothing should. The
limit belongs to the endpoint, not to the object: two ``LocalWhisperProvider``
instances pointed at the same box share its slots, and one pointed at a
different box does not, which an adapter holding a semaphore of its own cannot
express. It also cannot express the two things the pipeline actually needs — a
Celery worker that hands itself back to the pool rather than sleeping on a slot,
and a wait that is visible to the GM whose session is queued.

So enforcement is ``app.services.provider_slots``, sitting between the caller
and ``submit``, keyed by ``{kind, provider, host}``. What these cases prove is
that *every* adapter is gated by it, including one that speaks no HTTP at all —
so the property survives a new adapter without that adapter doing anything to
opt in. **Do not add an adapter-level gate to satisfy this file:** it would
double-cap, and the second cap would be the wrong shape.
"""

from __future__ import annotations

import asyncio

import pytest

from app.services import provider_slots
from tests.conformance.stubs import ConcurrencyProbe, WhisperFake, install_transport
from tests.fake_redis import install_fake_redis, install_fast_polling


def test_the_asr_adapter_declares_a_concurrency_limit(asr_case):
    """Well-formed, and present on any adapter that holds a slot while it works.

    ``None`` is a legitimate declaration — it means "no client-side cap", which
    is the right answer for a managed API that polices its own rate limits and
    would rather have the parallelism. It is *not* the right answer for a
    synchronous adapter with nothing policing it, which occupies a server slot
    for the whole duration of a job: an unbounded caller against one of those
    is how a self-hoster takes down their own transcription box with their own
    session.

    The condition used to be ``async_completion`` alone, which was a stand-in
    for "self-hosted" that held only while every adapter was either the bundled
    server or the stub. The OpenAI-compatible adapter (#128) is the
    counterexample: transcription has no asynchronous job API anywhere, so it
    is synchronous, and it is also a managed endpoint that answers an
    over-quota request with a 429 and a Retry-After. So the rule now reads the
    declaration that actually decides it.
    """
    caps = asr_case.provider().capabilities

    assert caps.concurrency_limit is None or isinstance(caps.concurrency_limit, int)
    assert caps.concurrency_limit is None or caps.concurrency_limit > 0

    if not caps.async_completion and not caps.enforces_own_rate_limit:
        assert caps.concurrency_limit is not None, (
            f"{caps.name} completes synchronously and nothing throttles it, so "
            "it holds a slot for the whole job — it must declare how many it "
            "has"
        )


def test_the_llm_adapter_declares_a_concurrency_limit(llm_case):
    """Same rule, weaker: ``None`` is common and correct on the hosted APIs.

    Anthropic and OpenAI declare ``None`` deliberately — they enforce their own
    rate limits and return a 429 we can act on. llama.cpp declares 2 because
    the current deployment runs ``--parallel 2``.
    """
    caps = llm_case.provider().capabilities

    assert caps.concurrency_limit is None or isinstance(caps.concurrency_limit, int)
    assert caps.concurrency_limit is None or caps.concurrency_limit > 0


async def test_the_declared_concurrency_limit_is_enforced(asr_case, monkeypatch, audio):
    """Submit more tracks at once than the adapter says it can take, and count.

    Deliberately oversubscribed: ``limit + 4`` jobs launched together, which
    before #356 all went out at once. Now the extra four queue, and the number
    in flight settles at exactly the declared limit — *exactly*, not merely at
    most, because a gate that never admits its full quota would satisfy an
    upper bound and quietly halve a self-hoster's throughput.

    Two counters, because they answer different questions. The caller-side one
    is the gate itself. The wire-side one (adapters that speak HTTP) is the
    stronger check: it would also catch an adapter that took one slot and then
    fanned out into several requests behind it, which the gate cannot see.

    The hold is a real ``sleep``. Without one the burst would complete one job
    at a time and "how many at once" would be measuring the event loop's
    scheduling rather than the gate — reading 1 no matter what.
    """
    if asr_case.live:
        pytest.skip(
            "live provider: this case deliberately oversubscribes an endpoint, "
            "which is not a thing to do to somebody's real GPU"
        )

    provider = asr_case.provider()
    limit = provider.capabilities.concurrency_limit
    if limit is None:
        pytest.skip("adapter declares no concurrency limit to enforce")

    install_fake_redis(monkeypatch)
    install_fast_polling(monkeypatch)

    wire = None
    if asr_case.speaks_http:
        wire = ConcurrencyProbe(WhisperFake())
        install_transport(monkeypatch, wire.handler)

    in_flight = 0
    peak = 0
    host = provider_slots.endpoint_host(
        getattr(provider, "endpoint_url", "") or asr_case.id
    )

    async def submit_one(index: int) -> None:
        nonlocal in_flight, peak

        async def job() -> None:
            nonlocal in_flight, peak
            in_flight += 1
            peak = max(peak, in_flight)
            try:
                await provider.submit(track_id=f"track-{index}", audio_path=audio)
                await asyncio.sleep(0.02)
            finally:
                in_flight -= 1

        await provider_slots.run_with_slot(
            job,
            kind=provider_slots.KIND_ASR,
            provider=provider.capabilities.name,
            host=host,
            # The *declared* number, not the resolved one: this case is about
            # the declaration being obeyed, and reading an operator override
            # here would make it depend on the environment it runs in.
            limit=limit,
            ttl=60.0,
            wait_seconds=10.0,
        )

    await asyncio.gather(*(submit_one(index) for index in range(limit + 4)))

    assert peak == limit, (
        f"{provider.capabilities.name} declares {limit} concurrent jobs; the "
        f"gate admitted {peak}"
    )
    if wire is not None:
        assert wire.max_in_flight <= limit, (
            f"{provider.capabilities.name} held one slot but had "
            f"{wire.max_in_flight} requests on the wire"
        )
