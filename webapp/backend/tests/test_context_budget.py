"""Tests for the declared LLM context window and prompt budgeting (#331, #336, #337).

Nothing in the pipeline knew how much context it had. Prompts were assembled and
sent in hope, and an over-long one could be silently front-truncated — taking the
system prompt and speaker legend with it, and summarising the tail of a session
as though it were the whole thing. Ollama was worse still: its default context is
2048-4096 tokens and it truncates silently, and `num_ctx` was never set anywhere
in the repository.
"""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import settings_service
from app.services.llm_service import (
    PROMPT_BUDGET_FRACTION,
    estimate_tokens,
    fits_in_context,
    prompt_budget_tokens,
)
from app.services.settings_service import (
    LLM_DEFAULT_CONTEXT_TOKENS,
    resolve_context_tokens,
)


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
