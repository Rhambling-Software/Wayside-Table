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


# --- Structured outputs, four spellings (#339) -------------------------------
#
# JSON output on Anthropic used to be steered by prefilling the assistant turn
# with "{". That was removed on Claude 4.6 and the 5-family and now returns a
# 400, so an operator configuring any current model broke every structured
# feature at once. The replacement is a real schema — which every provider here
# supports, each spelling it differently, and two of them (llama.cpp, Ollama)
# compiling it into a decoding grammar so a small local model *cannot* emit
# malformed JSON.

_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["ok"],
    "properties": {"ok": {"type": "boolean"}},
}


async def test_anthropic_no_longer_prefills_the_assistant_turn():
    """The 400 this exists to prevent: no assistant message may be sent."""
    captured: dict = {}
    payload = {"content": [{"type": "text", "text": '{"ok": true}'}]}
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        out = await llm_service.generate_structured_text(
            "make some json", _ANTHROPIC_URL, model="claude-opus-5", json_mode=True
        )

    roles = [m["role"] for m in captured["json"]["messages"]]
    assert roles == ["user"]
    # And the response is returned whole rather than having a "{" glued back on
    # to compensate for the prefill that is no longer sent.
    assert out == '{"ok": true}'


async def test_anthropic_sends_the_schema_as_output_config_format():
    captured: dict = {}
    payload = {"content": [{"type": "text", "text": '{"ok": true}'}]}
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        await llm_service.generate_structured_text(
            "make some json",
            _ANTHROPIC_URL,
            model="claude-opus-5",
            json_mode=True,
            json_schema=_SCHEMA,
        )

    assert captured["json"]["output_config"] == {
        "format": {"type": "json_schema", "schema": _SCHEMA}
    }


async def test_llamacpp_puts_the_schema_directly_under_response_format():
    """Not nested under a "json_schema" key — that is OpenAI's shape, not this one.

    The two look interchangeable and are not, and getting it wrong fails only at
    runtime against a backend the developer may not have to hand.
    """
    captured: dict = {}
    payload = {
        "choices": [{"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}]
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        await llm_service.generate_structured_text(
            "make some json",
            _LLAMACPP_URL,
            model="qwen3.5",
            json_mode=True,
            json_schema=_SCHEMA,
        )

    assert captured["json"]["response_format"] == {
        "type": "json_schema",
        "schema": _SCHEMA,
    }


async def test_openai_nests_the_schema_under_a_named_json_schema():
    captured: dict = {}
    payload = {
        "choices": [{"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}]
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        await llm_service.generate_structured_text(
            "make some json",
            _OPENAI_URL,
            model="gpt-4o-mini",
            json_mode=True,
            json_schema=_SCHEMA,
        )

    assert captured["json"]["response_format"]["type"] == "json_schema"
    assert captured["json"]["response_format"]["json_schema"]["schema"] == _SCHEMA
    assert captured["json"]["response_format"]["json_schema"]["strict"] is True


async def test_ollama_replaces_the_json_string_with_the_schema():
    captured: dict = {}
    payload = {"response": '{"ok": true}', "done_reason": "stop"}
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        await llm_service.generate_structured_text(
            "make some json",
            _OLLAMA_URL,
            model="llama3",
            json_mode=True,
            json_schema=_SCHEMA,
        )

    assert captured["json"]["format"] == _SCHEMA


async def test_no_schema_leaves_each_provider_in_plain_json_mode():
    """Most callers have no fixed shape and must keep working unchanged."""
    captured: dict = {}
    payload = {
        "choices": [{"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}]
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        await llm_service.generate_structured_text(
            "make some json", _LLAMACPP_URL, model="qwen3.5", json_mode=True
        )
    assert captured["json"]["response_format"] == {"type": "json_object"}

    ollama: dict = {}
    with patch.object(
        httpx.AsyncClient,
        "post",
        _capturing_post(ollama, {"response": '{"ok": true}', "done_reason": "stop"}),
    ):
        await llm_service.generate_structured_text(
            "make some json", _OLLAMA_URL, model="llama3", json_mode=True
        )
    assert ollama["json"]["format"] == "json"

    anthropic: dict = {}
    with patch.object(
        httpx.AsyncClient,
        "post",
        _capturing_post(anthropic, {"content": [{"type": "text", "text": "{}"}]}),
    ):
        await llm_service.generate_structured_text(
            "make some json", _ANTHROPIC_URL, model="claude-opus-5", json_mode=True
        )
    assert "output_config" not in anthropic["json"]


async def test_prose_mode_never_carries_a_schema():
    # json_mode=False is prose; a schema would turn a storyline into JSON.
    captured: dict = {}
    payload = {"content": [{"type": "text", "text": "a short tale"}]}
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        out = await llm_service.generate_structured_text(
            "tell me a tale",
            _ANTHROPIC_URL,
            model="claude-opus-5",
            json_mode=False,
            json_schema=_SCHEMA,
        )

    assert out == "a short tale"
    assert "output_config" not in captured["json"]


async def test_the_shipped_schemas_satisfy_the_strictest_provider():
    """Anthropic requires additionalProperties: false on every object, and
    OpenAI's strict mode additionally requires every property in `required`.
    A schema that misses either is rejected at request time, on a provider the
    developer may not be testing against."""
    from app.services.audio_service import _HIGHLIGHTS_SCHEMA
    from app.services.beat_service import EXTRACT_SCHEMA

    def _check(node):
        if not isinstance(node, dict):
            return
        if node.get("type") == "object":
            assert node.get("additionalProperties") is False, node
            assert set(node.get("required", [])) == set(
                node.get("properties", {})
            ), node
        for child in (node.get("properties") or {}).values():
            _check(child)
        _check(node.get("items"))

    _check(EXTRACT_SCHEMA)
    _check(_HIGHLIGHTS_SCHEMA)


async def test_truncated_json_would_otherwise_repair_into_a_partial_result():
    """Pins the reason the guard exists.

    Without it, the truncated body above flows into extract_json_object and
    comes back as a well-formed object holding *one* proposal — indistinguishable
    from a session that genuinely produced one.
    """
    recovered, was_repaired = llm_service.repair_json_object(_TRUNCATED_JSON)

    assert was_repaired is True
    assert len(recovered["proposals"]) == 1
