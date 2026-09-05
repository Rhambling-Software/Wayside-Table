"""Concurrency: what is declared today, and the gap #356 will close (#359).

Declaring a limit and enforcing one are different things, and only the first
exists. A self-hosted deployment serves a small fixed number of slots —
llama.cpp's ``--parallel 2``, one GPU's worth of Whisper — and a per-speaker
transcription pass submits every track at once. The declaration is what a
future scheduler will read; nothing reads it yet.

That gap is deliberately *visible* here rather than absent. The enforcement
case below is written for real and marked ``xfail`` against #356, so the suite
reports a known unimplemented property instead of quietly not testing it. When
#356 lands, the marker comes off and the case passes — or does not, which is
the point.
"""

from __future__ import annotations

import asyncio

import pytest

from tests.conformance.stubs import ConcurrencyProbe, WhisperFake, install_transport


def test_the_asr_adapter_declares_a_concurrency_limit(asr_case):
    """Well-formed, and present on any adapter that holds a slot while it works.

    ``None`` is a legitimate declaration — it means "no client-side cap", which
    is the right answer for a managed API that polices its own rate limits and
    would rather have the parallelism. It is *not* the right answer for a
    synchronous adapter, which occupies a server slot for the whole duration of
    a job: an unbounded caller against one of those is how a self-hoster takes
    down their own transcription box with their own session.
    """
    caps = asr_case.provider().capabilities

    assert caps.concurrency_limit is None or isinstance(caps.concurrency_limit, int)
    assert caps.concurrency_limit is None or caps.concurrency_limit > 0

    if not caps.async_completion:
        assert caps.concurrency_limit is not None, (
            f"{caps.name} completes synchronously, so it holds a slot for the "
            "whole job — it must declare how many it has"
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


@pytest.mark.xfail(
    strict=False,
    reason="#356: the declared concurrency limit is not enforced anywhere yet",
)
async def test_the_declared_concurrency_limit_is_enforced(asr_case, monkeypatch, audio):
    """Submit more tracks than the adapter says it can take, and count.

    A real test, failing for a real reason: nothing between the caller and the
    provider reads ``concurrency_limit``, so all of them go out at once. #356
    adds the gate; this case is what will prove it.
    """
    asr_case.require_scripting()
    provider = asr_case.provider()
    limit = provider.capabilities.concurrency_limit
    if limit is None:
        pytest.skip("adapter declares no concurrency limit to enforce")

    probe = ConcurrencyProbe(WhisperFake())
    install_transport(monkeypatch, probe.handler)

    await asyncio.gather(
        *(
            provider.submit(track_id=f"track-{index}", audio_path=audio)
            for index in range(limit + 2)
        )
    )

    assert probe.max_in_flight <= limit
