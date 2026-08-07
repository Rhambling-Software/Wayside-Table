"""Transport-level tests for ``llm_service`` request-body construction.

Most callers mock at the ``generate_structured_text`` seam, so the actual HTTP
body each provider builds is otherwise untested. These tests patch
``httpx.AsyncClient.post`` to capture the outgoing body and assert the
provider-specific fields — in particular the ``chat_template_kwargs`` reasoning
switch on the llama.cpp / OpenAI-compatible path.
"""

from unittest.mock import patch

import httpx
import pytest

from app.services import llm_service

# A URL that is neither openai.com, anthropic.com, nor an Ollama endpoint
# (no ":11434" / "ollama"), so it routes to the llama.cpp path.
_LLAMACPP_URL = "http://gpu.lan:8090"


def _capturing_post(captured: dict, payload: dict):
    async def _post(self, url, **kwargs):
        captured["url"] = url
        captured["json"] = kwargs.get("json")
        return httpx.Response(200, json=payload)

    return _post


async def test_llamacpp_json_mode_disables_thinking():
    """Under json_mode the llama.cpp body carries chat_template_kwargs so a
    reasoning model does not burn the token budget on hidden thinking."""
    captured: dict = {}
    payload = {
        "choices": [{"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}]
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        out = await llm_service.generate_structured_text(
            "make some json",
            _LLAMACPP_URL,
            model="qwen3.5",
            json_mode=True,
        )

    assert out == '{"ok": true}'
    assert captured["url"] == f"{_LLAMACPP_URL}/v1/chat/completions"
    assert captured["json"]["response_format"] == {"type": "json_object"}
    assert captured["json"]["chat_template_kwargs"] == {"enable_thinking": False}


async def test_llamacpp_prose_mode_omits_thinking_kwarg():
    """Prose flows (json_mode=False) leave thinking untouched — no
    response_format and no chat_template_kwargs are sent."""
    captured: dict = {}
    payload = {"choices": [{"message": {"content": "a short tale"}}]}
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        out = await llm_service.generate_structured_text(
            "tell me a tale",
            _LLAMACPP_URL,
            model="qwen3.5",
            json_mode=False,
            max_tokens=None,
        )

    assert out == "a short tale"
    assert "response_format" not in captured["json"]
    assert "chat_template_kwargs" not in captured["json"]


# --- Truncation at the output cap (#293) ------------------------------------
#
# A response the model cut short at max_tokens is structurally incomplete, but
# repair_json_object will happily salvage the longest parsing prefix from it —
# so a truncated "12 proposals" arrives as a perfectly valid "3 proposals" and
# nothing downstream can tell. Every provider must reject it under json_mode
# rather than hand it on.

# Deliberately repairable: repair_json_object recovers this to a 1-element
# list. That is exactly the silent data loss #293 is about, so these tests
# assert we refuse it *before* the parser gets the chance.
_TRUNCATED_JSON = '{"proposals":[{"entry_type":"npc","title":"Selle"},'

_OPENAI_URL = "https://api.openai.com/v1/chat/completions"
_ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
_OLLAMA_URL = "http://ollama.lan:11434"


async def test_llamacpp_rejects_truncated_json():
    """finish_reason=length under json_mode must raise, not return a partial."""
    payload = {
        "choices": [
            {"message": {"content": _TRUNCATED_JSON}, "finish_reason": "length"}
        ],
        "usage": {"completion_tokens": 2048},
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        with pytest.raises(RuntimeError, match="max_tokens"):
            await llm_service.generate_structured_text(
                "propose lore", _LLAMACPP_URL, model="qwen3.5", json_mode=True
            )


async def test_llamacpp_truncated_prose_is_returned():
    """Prose is cut short, not corrupted — log it, but hand it back."""
    payload = {
        "choices": [
            {
                "message": {"content": "a tale that stops mid-"},
                "finish_reason": "length",
            }
        ],
        "usage": {"completion_tokens": 2048},
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        out = await llm_service.generate_structured_text(
            "tell me a tale", _LLAMACPP_URL, model="qwen3.5", json_mode=False
        )

    assert out == "a tale that stops mid-"


async def test_llamacpp_finish_reason_stop_is_not_treated_as_truncated():
    """The guard must not fire on a normal completion."""
    payload = {
        "choices": [
            {"message": {"content": '{"proposals":[]}'}, "finish_reason": "stop"}
        ],
        "usage": {"completion_tokens": 7},
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        out = await llm_service.generate_structured_text(
            "propose lore", _LLAMACPP_URL, model="qwen3.5", json_mode=True
        )

    assert out == '{"proposals":[]}'


async def test_openai_rejects_truncated_json():
    payload = {
        "choices": [
            {"message": {"content": _TRUNCATED_JSON}, "finish_reason": "length"}
        ],
        "usage": {"completion_tokens": 2048},
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        with pytest.raises(RuntimeError, match="max_tokens"):
            await llm_service.generate_structured_text(
                "propose lore", _OPENAI_URL, model="gpt-4o-mini", json_mode=True
            )


async def test_anthropic_rejects_truncated_json():
    """Anthropic signals the same condition as stop_reason=max_tokens."""
    payload = {
        "content": [{"type": "text", "text": _TRUNCATED_JSON}],
        "stop_reason": "max_tokens",
        "usage": {"output_tokens": 2048},
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        with pytest.raises(RuntimeError, match="max_tokens"):
            await llm_service.generate_structured_text(
                "propose lore", _ANTHROPIC_URL, model="claude-haiku-4-5", json_mode=True
            )


async def test_ollama_rejects_truncated_json():
    """Ollama signals the same condition as done_reason=length."""
    payload = {
        "response": _TRUNCATED_JSON,
        "done_reason": "length",
        "eval_count": 2048,
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        with pytest.raises(RuntimeError, match="max_tokens"):
            await llm_service.generate_structured_text(
                "propose lore", _OLLAMA_URL, model="llama3", json_mode=True
            )


async def test_truncated_json_would_otherwise_repair_into_a_partial_result():
    """Pins the reason the guard exists.

    Without it, the truncated body above flows into extract_json_object and
    comes back as a well-formed object holding *one* proposal — indistinguishable
    from a session that genuinely produced one.
    """
    recovered, was_repaired = llm_service.repair_json_object(_TRUNCATED_JSON)

    assert was_repaired is True
    assert len(recovered["proposals"]) == 1
