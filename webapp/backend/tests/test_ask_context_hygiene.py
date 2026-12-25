"""`/ask` context hygiene across every provider (#426).

#340 bounded what goes *into* the `/ask` prompt. Nothing checked what came back:
all four `_qa_*` functions skipped `_reject_if_truncated`, so an answer cut off
at the output cap was indistinguishable from a complete one — it is prose, so it
simply stops. `_qa_ollama` was worse, sending no `options` dict at all, so the
*prompt* was silently cut to Ollama's 2-4k default and the model answered a
question it had only been shown part of.

Truncation flags rather than raises, per Ryan's call on #338 recorded in
`_reject_if_truncated`. These pin both halves: the flag is set when the model
ran out of room, and it is *not* set on a clean stop — a flag that is always on
tells a GM nothing.
"""

from unittest.mock import patch

import httpx
import pytest

from app.services import ask_service, llm_service, summary_writer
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


_ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
_OPENAI_URL = "https://api.openai.com/v1/chat/completions"
_OLLAMA_URL = "http://ollama.lan:11434"
_LLAMACPP_URL = "http://gpu.lan:8090"

_SUMMARIES = [{"title": "Session 1", "summary": "The party entered the crypt."}]


def _capturing_post(captured: dict, payload: dict):
    async def _post(self, url, **kwargs):
        captured["url"] = url
        captured["json"] = kwargs.get("json")
        return httpx.Response(200, json=payload)

    return _post


def _payload(provider: str, *, cut: bool) -> dict:
    """A response that either ran out of output budget or stopped cleanly."""
    return {
        "ollama": {
            "response": "The party entered the crypt and",
            "done_reason": "length" if cut else "stop",
            "eval_count": 4096,
        },
        "llamacpp": {
            "choices": [
                {
                    "message": {"content": "The party entered the crypt and"},
                    "finish_reason": "length" if cut else "stop",
                }
            ],
            "usage": {"completion_tokens": 4096},
        },
        "openai": {
            "choices": [
                {
                    "message": {"content": "The party entered the crypt and"},
                    "finish_reason": "length" if cut else "stop",
                }
            ],
            "usage": {"completion_tokens": 4096},
        },
        "anthropic": {
            "content": [{"type": "text", "text": "The party entered the crypt and"}],
            "stop_reason": "max_tokens" if cut else "end_turn",
            "usage": {"output_tokens": 4096},
        },
    }[provider]


async def _ask(url: str, payload: dict, captured: dict | None = None):
    with patch.object(
        httpx.AsyncClient,
        "post",
        _capturing_post(captured if captured is not None else {}, payload),
    ):
        return await ask_service.answer_question(
            "What happened in the crypt?",
            _SUMMARIES,
            "Test Campaign",
            _target(url, model="m"),
        )


# ── The flag ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "url,provider",
    [
        (_ANTHROPIC_URL, "anthropic"),
        (_OPENAI_URL, "openai"),
        (_OLLAMA_URL, "ollama"),
        (_LLAMACPP_URL, "llamacpp"),
    ],
)
async def test_a_truncated_answer_is_flagged_on_every_provider(url, provider):
    """The regression: none of the four checked this, so a half-answer looked
    exactly like a whole one."""
    result = await _ask(url, _payload(provider, cut=True))

    assert result.truncated is True
    # Flagged, not raised — half an answer a GM can read beats none (#338).
    assert result.text == "The party entered the crypt and"


@pytest.mark.parametrize(
    "url,provider",
    [
        (_ANTHROPIC_URL, "anthropic"),
        (_OPENAI_URL, "openai"),
        (_OLLAMA_URL, "ollama"),
        (_LLAMACPP_URL, "llamacpp"),
    ],
)
async def test_a_complete_answer_is_not_flagged(url, provider):
    """The flag has to mean "cut off", not "we checked"."""
    result = await _ask(url, _payload(provider, cut=False))

    assert result.truncated is False


# ── Output budget ────────────────────────────────────────────────────────────


async def test_ollama_sends_both_num_ctx_and_num_predict():
    """`_qa_ollama` sent no `options` dict whatsoever, so Ollama applied its own
    2-4k window to the prompt and its own cap to the answer (#426, #337).

    Merged in one literal rather than assigned twice — the structured path has a
    test for exactly that mistake."""
    captured: dict = {}
    await _ask(_OLLAMA_URL, _payload("ollama", cut=False), captured)

    options = captured["json"]["options"]
    assert options["num_ctx"] == llm_service.DEFAULT_CONTEXT_TOKENS
    assert options["num_predict"] == summary_writer._PROSE_MAX_TOKENS


@pytest.mark.parametrize(
    "url,provider,field",
    [
        (_ANTHROPIC_URL, "anthropic", "max_tokens"),
        (_OPENAI_URL, "openai", "max_completion_tokens"),
        (_LLAMACPP_URL, "llamacpp", "max_tokens"),
    ],
)
async def test_every_provider_sends_a_real_output_cap(url, provider, field):
    """Anthropic and OpenAI hardcoded 1024 — small for prose drawn from ten
    sessions and a wiki slice — and llama.cpp sent none at all, taking whatever
    the server happened to default to."""
    captured: dict = {}
    await _ask(url, _payload(provider, cut=False), captured)

    assert captured["json"][field] == summary_writer._PROSE_MAX_TOKENS
    assert captured["json"][field] > 1024


async def test_a_declared_window_reaches_ollamas_num_ctx():
    """The window is the operator's, not a constant — #331's whole point."""
    captured: dict = {}
    with patch.object(
        httpx.AsyncClient,
        "post",
        _capturing_post(captured, _payload("ollama", cut=False)),
    ):
        await ask_service.answer_question(
            "What happened?",
            _SUMMARIES,
            "Test Campaign",
            _target(_OLLAMA_URL, model="m", context_tokens=8192),
        )

    assert captured["json"]["options"]["num_ctx"] == 8192


# ── Provider selection ───────────────────────────────────────────────────────


async def test_an_explicit_provider_overrides_the_url():
    """/ask repeated the URL sniff independently of llm_service, which is part
    of why it drifted. It now shares the registry (#351)."""
    captured: dict = {}
    with patch.object(
        httpx.AsyncClient,
        "post",
        _capturing_post(captured, _payload("ollama", cut=False)),
    ):
        await ask_service.answer_question(
            "What happened?",
            _SUMMARIES,
            "Test Campaign",
            _target("https://ai.mycompany.example/v1", model="m", provider="ollama"),
        )

    assert captured["url"].endswith("/api/generate")
