"""Tests for the declared LLM context window and prompt budgeting (#331, #336, #337).

Nothing in the pipeline knew how much context it had. Prompts were assembled and
sent in hope, and an over-long one could be silently front-truncated — taking the
system prompt and speaker legend with it, and summarising the tail of a session
as though it were the whole thing. Ollama was worse still: its default context is
2048-4096 tokens and it truncates silently, and `num_ctx` was never set anywhere
in the repository.
"""

from unittest.mock import patch

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import audio_service, settings_service
from app.services.llm_service import (
    PROMPT_BUDGET_FRACTION,
    effective_prompt_budget_tokens,
    estimate_tokens,
    fits_in_context,
    prompt_budget_tokens,
    record_context_ratio,
)
from app.services.settings_service import (
    LLM_DEFAULT_CONTEXT_TOKENS,
    resolve_context_tokens,
)
from app.providers.llm import DEFAULT_CONTEXT_TOKENS, LLMConfig


def _target(
    endpoint_url: str,
    *,
    api_key: str = "",
    model: str = "",
    context_tokens: int = DEFAULT_CONTEXT_TOKENS,
    provider: str = "",
) -> LLMConfig:
    """A real LLMConfig, never a stand-in for one.

    A double that drifts from the dataclass is a test that keeps passing while
    production breaks, which is the whole reason the target travels as one
    object (#484).
    """
    return LLMConfig(
        endpoint_url=endpoint_url,
        api_key=api_key,
        model=model,
        context_tokens=context_tokens,
        provider=provider,
    )


# Routes to the Ollama transport path, the only one whose request body carries
# a visible, asserted-on trace of context_tokens (options.num_ctx) — see
# _structured_ollama.
_OLLAMA_URL = "http://ollama.lan:11434"


def _capturing_post(captured: list, payload: dict):
    """Record every outgoing request body rather than just the last one, so a
    retry/fallback path's later calls can be checked too."""

    async def _post(self, url, **kwargs):
        captured.append(kwargs.get("json"))
        return httpx.Response(200, json=payload)

    return _post


# ── Estimation and budgeting ──────────────────────────────────────────────────


def test_estimate_scales_with_length():
    assert estimate_tokens("") == 0
    short = estimate_tokens("a" * 340)
    long = estimate_tokens("a" * 3400)
    assert long > short * 5


def test_budget_reserves_room_for_generation():
    # Generation shares the window with the prompt on a self-hosted slot, and a
    # reasoning model spends thinking tokens out of the same budget.
    assert prompt_budget_tokens(100_000) == int(100_000 * PROMPT_BUDGET_FRACTION)
    assert prompt_budget_tokens(100_000) < 100_000


def test_a_transcript_sized_prompt_does_not_fit_a_small_window():
    # ~55k tokens is the review's central estimate for a 3.5 h, 5-speaker
    # session. It must not be considered a fit for a 32k window.
    transcript = "x" * int(55_000 * 3.4)
    assert not fits_in_context(transcript, 32_768)
    assert fits_in_context(transcript, 1_000_000)


# ── Window resolution ─────────────────────────────────────────────────────────


def test_explicit_setting_wins_over_everything():
    assert resolve_context_tokens(65_536, "claude-sonnet-5") == 65_536


@pytest.mark.parametrize(
    "model,expected",
    [
        ("claude-sonnet-5", 1_000_000),
        ("claude-opus-5", 1_000_000),
        ("claude-haiku-5-5", 1_000_000),
        ("claude-haiku-4-5-20251001", 200_000),
    ],
)
def test_known_models_are_inferred(model, expected):
    assert resolve_context_tokens(None, model) == expected


@pytest.mark.parametrize("model", ["", "qwen3.5", "some-local-gguf", None])
def test_unknown_models_fall_back_conservatively(model):
    # Under-estimating costs extra chunks; over-estimating causes silent
    # truncation. An unknown model must never resolve optimistically.
    assert resolve_context_tokens(None, model) == LLM_DEFAULT_CONTEXT_TOKENS


@pytest.mark.parametrize("bad", ["", "abc", -1, 0, None])
def test_unusable_explicit_values_fall_through(bad):
    assert resolve_context_tokens(bad, "qwen3.5") == LLM_DEFAULT_CONTEXT_TOKENS


async def test_llm_config_exposes_the_resolved_window(db: AsyncSession):
    await settings_service.set_setting(
        db,
        settings_service.KEY_LLM,
        {"endpoint_url": "https://llm.example.test", "model": "claude-sonnet-5"},
    )
    cfg = await settings_service.get_llm_config(db)
    assert cfg is not None
    assert cfg.context_tokens == 1_000_000


async def test_llm_config_honours_an_explicit_window(db: AsyncSession):
    # The case that most needs it: a self-hosted llama.cpp server whose usable
    # window is --ctx-size divided by --parallel, which nothing outside the
    # server can infer.
    await settings_service.set_setting(
        db,
        settings_service.KEY_LLM,
        {
            "endpoint_url": "https://llm.example.test",
            "model": "qwen3.5",
            "context_tokens": 65_536,
        },
    )
    cfg = await settings_service.get_llm_config(db)
    assert cfg is not None
    assert cfg.context_tokens == 65_536


# ── Per-endpoint calibration, learned from a rejection (#613, #614) ───────────
#
# A real prompt this estimator sized at 27174 tokens was counted by llama.cpp
# at 43382 against a 40960-token window. estimate_tokens itself is out of
# scope (#613's decision) — these test the recovery path built on top of it: a
# cache of how wrong the estimate ran on a given endpoint, and a budget
# function that applies the correction only once one exists.

_ENDPOINT = "http://llm.local:8090"
_OTHER_ENDPOINT = "http://other.llm.local:8090"


def test_an_uncalibrated_endpoint_gets_the_plain_budget():
    """Every call that already succeeds today must be unaffected (#613's scope
    boundary) — this is the state of every endpoint before its first rejection."""
    assert effective_prompt_budget_tokens(32_768, _ENDPOINT) == prompt_budget_tokens(
        32_768
    )


def test_a_ratio_at_or_below_one_is_ignored():
    """The estimate was already pessimistic (or exact) — nothing to correct."""
    record_context_ratio(_ENDPOINT, n_prompt_tokens=1000, estimated_tokens=1000)
    record_context_ratio(_ENDPOINT, n_prompt_tokens=900, estimated_tokens=1000)
    assert effective_prompt_budget_tokens(32_768, _ENDPOINT) == prompt_budget_tokens(
        32_768
    )


def test_a_ratio_above_one_narrows_the_budget():
    # 43382 / 27174 ~= 1.596 — the real measurement behind #613.
    record_context_ratio(_ENDPOINT, n_prompt_tokens=43382, estimated_tokens=27174)
    plain = prompt_budget_tokens(32_768)
    narrowed = effective_prompt_budget_tokens(32_768, _ENDPOINT)
    assert narrowed < plain
    assert narrowed == max(1, int(plain / (43382 / 27174)))


def test_the_highest_ratio_observed_is_kept_not_the_latest():
    """A better (lower) ratio measured later must not erase a worse one on
    file — the budget has to survive the worst under-count seen so far."""
    record_context_ratio(_ENDPOINT, n_prompt_tokens=2000, estimated_tokens=1000)  # 2.0x
    worse_budget = effective_prompt_budget_tokens(32_768, _ENDPOINT)

    record_context_ratio(_ENDPOINT, n_prompt_tokens=1100, estimated_tokens=1000)  # 1.1x
    still_worse_budget = effective_prompt_budget_tokens(32_768, _ENDPOINT)

    assert still_worse_budget == worse_budget


def test_calibration_is_keyed_by_endpoint_not_shared_globally():
    record_context_ratio(_ENDPOINT, n_prompt_tokens=2000, estimated_tokens=1000)
    assert effective_prompt_budget_tokens(
        32_768, _OTHER_ENDPOINT
    ) == prompt_budget_tokens(32_768)
    assert effective_prompt_budget_tokens(32_768, _ENDPOINT) < prompt_budget_tokens(
        32_768
    )


def test_a_zero_estimate_records_nothing():
    """A caller that measured nothing usable must not poison the cache."""
    assert (
        record_context_ratio(_ENDPOINT, n_prompt_tokens=5000, estimated_tokens=0)
        is None
    )
    assert effective_prompt_budget_tokens(32_768, _ENDPOINT) == prompt_budget_tokens(
        32_768
    )


def test_a_trailing_slash_on_the_endpoint_does_not_split_the_cache():
    """The same endpoint with and without a trailing slash is the same cache
    entry — the transports themselves ``rstrip("/")`` before every request."""
    record_context_ratio(f"{_ENDPOINT}/", n_prompt_tokens=2000, estimated_tokens=1000)
    assert effective_prompt_budget_tokens(32_768, _ENDPOINT) < prompt_budget_tokens(
        32_768
    )


def test_calibration_never_touches_the_operator_s_llm_config():
    """The learned ratio is process-local and in-memory only (#613, #614) — it
    must never be written to ``LLMConfig`` or persisted settings.

    ``LLMConfig`` is a frozen dataclass specifically so this cannot happen by
    accident: there is no attribute to assign the ratio into even if a caller
    tried.
    """
    import dataclasses

    from app.providers.llm import LLMConfig

    target = LLMConfig(
        endpoint_url=_ENDPOINT, api_key="", model="m", context_tokens=32_768
    )
    record_context_ratio(_ENDPOINT, n_prompt_tokens=43382, estimated_tokens=27174)
    effective_prompt_budget_tokens(target.context_tokens, target.endpoint_url)

    # Unchanged — the correction lives only in the module-level cache.
    assert target.context_tokens == 32_768
    with pytest.raises(dataclasses.FrozenInstanceError):
        target.context_tokens = 999


# ── Admin surface ─────────────────────────────────────────────────────────────


async def test_admin_reports_and_persists_the_context_window(admin_client: AsyncClient):
    resp = await admin_client.get("/api/admin/settings/bot")
    assert resp.status_code == 200
    # Reports what is actually in effect, not the raw stored value — an admin
    # who never set one should still see what the pipeline will budget for.
    assert resp.json()["llm_context_tokens"] == LLM_DEFAULT_CONTEXT_TOKENS

    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "llm_endpoint_url": "https://llm.example.test",
            "llm_context_tokens": 65_536,
        },
    )
    assert resp.status_code == 200
    assert resp.json()["llm_context_tokens"] == 65_536

    resp = await admin_client.get("/api/admin/settings/bot")
    assert resp.json()["llm_context_tokens"] == 65_536


async def test_omitting_the_window_leaves_it_untouched(admin_client: AsyncClient):
    await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "llm_endpoint_url": "https://llm.example.test",
            "llm_context_tokens": 65_536,
        },
    )
    # A PUT that does not mention the field must not reset it.
    await admin_client.put("/api/admin/settings/bot", json={"llm_model": "qwen3.5"})
    resp = await admin_client.get("/api/admin/settings/bot")
    assert resp.json()["llm_context_tokens"] == 65_536


# ── Reaches the transport, not the floor (#336) ────────────────────────────────
#
# LLMConfig.context_tokens was resolved correctly and then dropped on the floor:
# of eighteen generate_structured_text call sites, seventeen never forwarded it,
# so the resolved value never left settings_service. These prove a caller's
# context_tokens actually reaches the wire through a domain function, not just
# that the parameter exists and type-checks.


async def test_context_tokens_reaches_the_wire_through_a_domain_function():
    """Pins #336: a domain function's context_tokens kwarg must reach the
    transport as num_ctx rather than being silently dropped along the way."""
    captured: list = []
    payload = {"response": '{"extracts": []}', "done_reason": "stop"}
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        await audio_service.extract_lore_from_chunk(
            "chunk text", _target(_OLLAMA_URL, model="llama3", context_tokens=131_072)
        )

    assert len(captured) == 1
    assert captured[0]["options"]["num_ctx"] == 131_072


async def test_context_tokens_survives_into_the_statblock_fallback_call():
    """Pins #336 on a retry/fallback path: generate_lore_entry_statblock_targeted
    retries once, then falls back to generate_lore_entry_statblock — every one
    of those calls must carry context_tokens, not just the first attempt."""
    captured: list = []
    # No "values" key on any attempt, so both schema-targeted attempts are
    # rejected and the call falls through to the free-form fallback, which
    # reads the same content as its "markdown" instead.
    payload = {
        "response": '{"markdown": "a statblock", "sidebar_fields": []}',
        "done_reason": "stop",
    }

    class _Fields:
        """The draft fields a creature definition names (lane 11 PR 7)."""

        def describe(self) -> str:
            return "  - ac — AC: a whole number"

        def validate(self, values):
            return dict(values)

    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        result = await audio_service.generate_lore_entry_statblock_targeted(
            "current body",
            "Some NPC",
            "npc",
            _Fields(),
            "D&D 5e",
            None,
            _target(_OLLAMA_URL, model="llama3", context_tokens=131_072),
        )

    # Two rejected schema-targeted attempts + the free-form fallback.
    assert len(captured) == 3
    assert all(call["options"]["num_ctx"] == 131_072 for call in captured)
    assert "values" not in result
    assert result["markdown"] == "a statblock"
