"""The monthly provider canary (#359).

Driven with the conformance suite's own fakes rather than with mocks of the
adapters, so what is being tested is the round trip the canary actually makes:
a real ``LocalWhisperProvider`` sending a real multipart body, and a real
``generate_structured_text`` building a real request, both answered by an
``httpx.MockTransport``.

That matters more here than in most task tests. The canary exists to notice
that a provider stopped answering; a version of it built on mocked provider
calls would keep passing after the adapter it is supposed to exercise stopped
being reachable, which is precisely the failure it is meant to detect.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from unittest.mock import patch

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import settings_service
from app.tasks.canary_tasks import CANARY_SETTING_KEY, _provider_canary_async
from tests.conformance.stubs import LlmFake, WhisperFake, install_transport

WHISPER_URL = "https://whisper.example.test"
LLM_URL = "https://llm.example.test"


@asynccontextmanager
async def _same_task_session(db: AsyncSession):
    """The task's own connection cannot see fixture rows — see #457."""
    yield db


@pytest.fixture
def same_task_session(db: AsyncSession):
    with patch("app.database.task_session", lambda: _same_task_session(db)):
        yield


async def _configure(db: AsyncSession, *, whisper=True, llm=True) -> None:
    if whisper:
        await settings_service.set_setting(
            db, settings_service.KEY_WHISPER, {"endpoint_url": WHISPER_URL}
        )
    if llm:
        await settings_service.set_setting(
            db,
            settings_service.KEY_LLM,
            {
                "endpoint_url": LLM_URL,
                "model": "qwen3-8b",
                "provider": "llamacpp",
            },
        )


def _route(monkeypatch, whisper: WhisperFake, llm: LlmFake):
    """One transport for both providers, dispatching on the path.

    The canary talks to two different services in one task; routing on the path
    is what lets a single ``MockTransport`` stand in for both without either
    adapter knowing it is being tested.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/transcribe"):
            return whisper.handler(request)
        return llm.handler(request)

    install_transport(monkeypatch, handler)


# ── The happy month ───────────────────────────────────────────────────────────


async def test_a_healthy_deployment_records_both_sides_ok(
    db: AsyncSession, same_task_session, monkeypatch
):
    await _configure(db)
    whisper, llm = WhisperFake(), LlmFake(provider="llamacpp", text="OK")
    _route(monkeypatch, whisper, llm)

    record = await _provider_canary_async()

    assert record["asr_ok"] is True
    assert record["llm_ok"] is True
    assert record["asr_provider"] == "local_whisper"
    assert record["llm_provider"] == "llamacpp"
    assert record["error"] == ""
    assert record["ran_at"]

    # Both round trips really happened, rather than being skipped into a pass.
    assert whisper.requests
    assert llm.requests


async def test_the_result_is_readable_from_app_settings(
    db: AsyncSession, same_task_session, monkeypatch
):
    """The whole point of writing it: an admin (and #358's panel) can read it."""
    await _configure(db)
    _route(monkeypatch, WhisperFake(), LlmFake(provider="llamacpp", text="OK"))

    await _provider_canary_async()

    stored = await settings_service.get_setting(db, CANARY_SETTING_KEY)
    assert stored is not None
    assert set(stored) == {
        "ran_at",
        "asr_ok",
        "llm_ok",
        "asr_provider",
        "llm_provider",
        "error",
    }
    assert stored["asr_ok"] is True


async def test_silence_transcribing_to_nothing_is_a_pass(
    db: AsyncSession, same_task_session, monkeypatch
):
    """The input is one second of silence; an empty transcript is the right answer.

    A provider that invented words for silence would be the alarming result,
    not this one.
    """
    await _configure(db)
    _route(
        monkeypatch,
        WhisperFake(segments=[]),
        LlmFake(provider="llamacpp", text="OK"),
    )

    record = await _provider_canary_async()
    assert record["asr_ok"] is True


# ── The month something is wrong ──────────────────────────────────────────────


async def test_an_asr_outage_is_recorded_and_warned_about(
    db: AsyncSession, same_task_session, monkeypatch, caplog
):
    await _configure(db)
    _route(
        monkeypatch,
        WhisperFake(status_code=503),
        LlmFake(provider="llamacpp", text="OK"),
    )

    with caplog.at_level(logging.WARNING, logger="app.tasks.canary_tasks"):
        record = await _provider_canary_async()

    assert record["asr_ok"] is False
    assert record["llm_ok"] is True
    assert "asr:" in record["error"]
    assert "503" in record["error"]
    assert any(
        "provider_canary" in r.getMessage() for r in caplog.records
    ), "a failed round trip must be visible in the logs, not only in a settings row"

    # Recorded even though it failed. The months it says "no" are the point.
    stored = await settings_service.get_setting(db, CANARY_SETTING_KEY)
    assert stored["asr_ok"] is False


async def test_an_llm_outage_is_recorded_independently(
    db: AsyncSession, same_task_session, monkeypatch
):
    await _configure(db)
    _route(
        monkeypatch,
        WhisperFake(),
        LlmFake(provider="llamacpp", status_code=500),
    )

    record = await _provider_canary_async()

    assert record["asr_ok"] is True
    assert record["llm_ok"] is False
    assert "llm:" in record["error"]


async def test_a_rate_limited_asr_is_a_failure_not_a_crash(
    db: AsyncSession, same_task_session, monkeypatch
):
    """A 429 reaches the canary as a typed error and is recorded like any other.

    Worth its own case because the canary is the one caller that must never
    raise: a task that dies leaves no record at all, which reads identically to
    a task that never ran.
    """
    await _configure(db)
    _route(
        monkeypatch,
        WhisperFake(status_code=429),
        LlmFake(provider="llamacpp", text="OK"),
    )

    record = await _provider_canary_async()

    assert record["asr_ok"] is False
    assert "rate-limited" in record["error"]


async def test_an_empty_llm_response_is_a_failure(
    db: AsyncSession, same_task_session, monkeypatch
):
    await _configure(db)
    _route(monkeypatch, WhisperFake(), LlmFake(provider="llamacpp", text="   "))

    record = await _provider_canary_async()
    assert record["llm_ok"] is False
    assert "empty" in record["error"]


# ── The month nothing is configured ───────────────────────────────────────────


async def test_nothing_configured_reports_unknown_rather_than_failure(
    db: AsyncSession, same_task_session, monkeypatch
):
    """``None``, not ``False``.

    A deployment that has never configured transcription is not broken, and a
    red light for it would train an operator to ignore the field — which is
    what the field is for.
    """
    _route(monkeypatch, WhisperFake(), LlmFake(provider="llamacpp"))

    record = await _provider_canary_async()

    assert record["asr_ok"] is None
    assert record["llm_ok"] is None
    assert "not configured" in record["error"]
    assert record["asr_provider"] == ""
    assert record["llm_provider"] == ""


async def test_one_side_configured_is_reported_per_side(
    db: AsyncSession, same_task_session, monkeypatch
):
    await _configure(db, whisper=True, llm=False)
    _route(monkeypatch, WhisperFake(), LlmFake(provider="llamacpp"))

    record = await _provider_canary_async()

    assert record["asr_ok"] is True
    assert record["llm_ok"] is None


# ── Wiring ────────────────────────────────────────────────────────────────────


def test_the_canary_is_registered_and_scheduled_monthly():
    """A task nobody schedules is a task that never runs."""
    from app.tasks.celery_app import celery_app

    entry = celery_app.conf.beat_schedule["provider-canary"]
    assert entry["task"] == "app.tasks.canary_tasks.provider_canary"
    # Monthly: between 28 and 31 days, expressed in seconds.
    assert 28 * 86400 <= entry["schedule"] <= 31 * 86400
    assert "app.tasks.canary_tasks" in celery_app.conf.include
