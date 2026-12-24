"""Transport-level tests for ``llm_service`` request-body construction.

Most callers mock at the ``generate_structured_text`` seam, so the actual HTTP
body each provider builds is otherwise untested. These tests patch
``httpx.AsyncClient.post`` to capture the outgoing body and assert the
provider-specific fields — in particular the ``chat_template_kwargs`` reasoning
switch on the llama.cpp / OpenAI-compatible path.
"""

import inspect
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.services import llm_service
from app.providers.llm import DEFAULT_CONTEXT_TOKENS, LLMConfig
from app.services.usage_meter import meter_scope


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


# ── The target travels whole (#484) ───────────────────────────────────────────


def test_generate_structured_text_takes_a_target_and_not_the_loose_fields():
    """The loose form must not creep back in.

    Five parameters describing one destination is a shape a new call site can
    get three-quarters right: seventeen of eighteen sites once omitted the
    context window, and every one of them still compiled, still ran, and
    silently summarised a fraction of a session (#337). One object cannot be
    partly passed.
    """
    params = inspect.signature(llm_service.generate_structured_text).parameters

    assert "target" in params
    for gone in ("endpoint_url", "api_key", "model", "context_tokens", "llm_provider"):
        assert gone not in params, (
            f"{gone!r} is back on generate_structured_text — the destination "
            "belongs to LLMConfig, whole"
        )


# A URL that is neither openai.com, anthropic.com, nor an Ollama endpoint
# (no ":11434" / "ollama"), so it routes to the llama.cpp path.
_LLAMACPP_URL = "http://gpu.lan:8090"

# What the URL sniff cannot read: a self-hoster's own gateway, which every
# substring test misses and which therefore falls through to llama.cpp.
_GATEWAY_URL = "https://llm.example.internal/v1"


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
            "make some json", _target(_LLAMACPP_URL, model="qwen3.5"), json_mode=True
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
            _target(_LLAMACPP_URL, model="qwen3.5"),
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
                "propose lore", _target(_LLAMACPP_URL, model="qwen3.5"), json_mode=True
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
            "tell me a tale", _target(_LLAMACPP_URL, model="qwen3.5"), json_mode=False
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
            "propose lore", _target(_LLAMACPP_URL, model="qwen3.5"), json_mode=True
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
                "propose lore",
                _target(_OPENAI_URL, model="gpt-4o-mini"),
                json_mode=True,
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
                "propose lore",
                _target(_ANTHROPIC_URL, model="claude-haiku-4-5"),
                json_mode=True,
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
                "propose lore", _target(_OLLAMA_URL, model="llama3"), json_mode=True
            )


# --- A prompt the endpoint itself rejected as too large (#613, #614) ---------
#
# A real prompt llm_service.estimate_tokens sized at 27174 tokens was counted
# by llama.cpp at 43382 against a 40960-token window and rejected with:
#
#     {"error":{"code":400,"message":"...","type":"exceed_context_size_error",
#       "n_prompt_tokens":43382,"n_ctx":40960}}
#
# These pin the parsing of that shape into a typed, recoverable exception, and
# that every other 400 shape is completely unaffected.

_EXCEED_CONTEXT_BODY = (
    '{"error":{"code":400,"message":"the request exceeds the available '
    'context size","type":"exceed_context_size_error","n_prompt_tokens":'
    '43382,"n_ctx":40960}}'
)


def _erroring_post(status_code: int, body: str):
    async def _post(self, url, **kwargs):
        return httpx.Response(status_code, text=body)

    return _post


async def test_llamacpp_exceed_context_size_error_is_typed_and_fully_populated():
    with patch.object(
        httpx.AsyncClient, "post", _erroring_post(400, _EXCEED_CONTEXT_BODY)
    ):
        with pytest.raises(llm_service.ContextWindowExceededError) as caught:
            await llm_service.generate_structured_text(
                "a very long prompt",
                _target(_LLAMACPP_URL, model="qwen3.5"),
                json_mode=True,
            )

    exc = caught.value
    # Still a RuntimeError: every caller matching broadly keeps working.
    assert isinstance(exc, RuntimeError)
    assert exc.n_ctx == 40960
    assert exc.n_prompt_tokens == 43382
    assert exc.provider == "llamacpp"
    assert exc.estimated_tokens == llm_service.estimate_tokens(
        "a very long prompt"
    ) + llm_service.estimate_tokens(llm_service._LORE_PROPOSAL_SYSTEM_PROMPT)


async def test_ollama_exceed_context_size_error_is_typed_and_fully_populated():
    with patch.object(
        httpx.AsyncClient, "post", _erroring_post(400, _EXCEED_CONTEXT_BODY)
    ):
        with pytest.raises(llm_service.ContextWindowExceededError) as caught:
            await llm_service.generate_structured_text(
                "a very long prompt",
                _target(_OLLAMA_URL, model="llama3"),
                json_mode=True,
            )

    exc = caught.value
    assert exc.n_ctx == 40960
    assert exc.n_prompt_tokens == 43382
    assert exc.provider == "ollama"


async def test_a_differently_shaped_400_stays_a_plain_runtime_error():
    """The defensive match: a 400 that is not this shape must be untouched."""
    body = '{"error": "model not found"}'
    with patch.object(httpx.AsyncClient, "post", _erroring_post(400, body)):
        with pytest.raises(RuntimeError) as caught:
            await llm_service.generate_structured_text(
                "make some json",
                _target(_LLAMACPP_URL, model="qwen3.5"),
                json_mode=True,
            )

    assert not isinstance(caught.value, llm_service.ContextWindowExceededError)
    # The message is unchanged, character for character — a reworded message
    # is exactly the drive-by "improvement" that would break an operator's grep.
    assert str(caught.value) == f"llama.cpp returned 400: {body}"


async def test_a_non_json_400_body_stays_a_plain_runtime_error():
    """A body that is not JSON at all must not blow up the parser either."""
    body = "<html>502 Bad Gateway</html>"
    with patch.object(httpx.AsyncClient, "post", _erroring_post(400, body)):
        with pytest.raises(RuntimeError) as caught:
            await llm_service.generate_structured_text(
                "make some json", _target(_OLLAMA_URL, model="llama3"), json_mode=True
            )

    assert not isinstance(caught.value, llm_service.ContextWindowExceededError)
    assert str(caught.value) == f"Ollama returned 400: {body}"


async def test_exceed_context_error_body_longer_than_200_chars_still_parses():
    """The existing ``resp.text[:200]`` truncation is for the generic message
    only — parsing must run on the untruncated body, since a longer message
    field would otherwise push n_ctx/n_prompt_tokens past the 200-char cut."""
    body = (
        '{"error":{"code":400,"message":"'
        + ("padding " * 40)
        + '","type":"exceed_context_size_error","n_prompt_tokens":50000,'
        '"n_ctx":40960}}'
    )
    assert len(body) > 200
    with patch.object(httpx.AsyncClient, "post", _erroring_post(400, body)):
        with pytest.raises(llm_service.ContextWindowExceededError) as caught:
            await llm_service.generate_structured_text(
                "make some json",
                _target(_LLAMACPP_URL, model="qwen3.5"),
                json_mode=True,
            )

    assert caught.value.n_prompt_tokens == 50000
    assert caught.value.n_ctx == 40960


async def test_anthropic_and_openai_400s_are_unaffected():
    """Only the llama.cpp and Ollama transports gained this — the two hosted
    providers' 400 handling is completely untouched by #614."""
    for url, model, label in (
        (_OPENAI_URL, "gpt-4o-mini", "OpenAI API"),
        (_ANTHROPIC_URL, "claude-haiku-4-5", "Anthropic API"),
    ):
        body = _EXCEED_CONTEXT_BODY
        with patch.object(httpx.AsyncClient, "post", _erroring_post(400, body)):
            with pytest.raises(RuntimeError) as caught:
                await llm_service.generate_structured_text(
                    "make some json", _target(url, model=model), json_mode=True
                )
        assert not isinstance(caught.value, llm_service.ContextWindowExceededError)
        assert str(caught.value) == f"{label} returned 400: {body}"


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
            "make some json",
            _target(_ANTHROPIC_URL, model="claude-opus-5"),
            json_mode=True,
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
            _target(_ANTHROPIC_URL, model="claude-opus-5"),
            json_mode=True,
            json_schema=_SCHEMA,
        )

    assert captured["json"]["output_config"] == {
        "format": {"type": "json_schema", "schema": _SCHEMA}
    }


async def test_llamacpp_sends_the_schema_under_both_spellings():
    """Both, because "llama.cpp" in the wild is not one thing (#281).

    This test previously asserted the flat form alone — the schema directly
    under response_format — on the strength of llama.cpp's own README, and it
    passed, because it pinned what the code did rather than what any server
    does. Probed against a real endpoint, the flat form turned out to be
    silently ignored: an impossible schema returned 200 instead of erroring,
    and an adversarial prompt walked straight through and returned prose. Every
    json_schema call in production was buying nothing.

    A unit test on a wire format can only ever confirm the belief that produced
    it. That is why this one names the endpoint the shape was verified against
    instead of citing documentation.
    """
    captured: dict = {}
    payload = {
        "choices": [{"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}]
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        await llm_service.generate_structured_text(
            "make some json",
            _target(_LLAMACPP_URL, model="qwen3.5"),
            json_mode=True,
            json_schema=_SCHEMA,
        )

    response_format = captured["json"]["response_format"]
    assert response_format["type"] == "json_schema"
    # Native llama.cpp reads this one.
    assert response_format["schema"] == _SCHEMA
    # A router or proxy implementing the OpenAI contract reads this one, and is
    # what actually enforced the grammar when tested.
    assert response_format["json_schema"]["schema"] == _SCHEMA
    assert response_format["json_schema"]["strict"] is True


async def test_the_two_llamacpp_spellings_carry_the_same_schema():
    """They must never drift: whichever the server reads has to be the right one."""
    captured: dict = {}
    payload = {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]}
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        await llm_service.generate_structured_text(
            "make some json",
            _target(_LLAMACPP_URL, model="qwen3.5"),
            json_mode=True,
            json_schema=_SCHEMA,
        )

    rf = captured["json"]["response_format"]
    assert rf["schema"] == rf["json_schema"]["schema"]


async def test_openai_nests_the_schema_under_a_named_json_schema():
    captured: dict = {}
    payload = {
        "choices": [{"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}]
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        await llm_service.generate_structured_text(
            "make some json",
            _target(_OPENAI_URL, model="gpt-4o-mini"),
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
            _target(_OLLAMA_URL, model="llama3"),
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
            "make some json", _target(_LLAMACPP_URL, model="qwen3.5"), json_mode=True
        )
    assert captured["json"]["response_format"] == {"type": "json_object"}

    ollama: dict = {}
    with patch.object(
        httpx.AsyncClient,
        "post",
        _capturing_post(ollama, {"response": '{"ok": true}', "done_reason": "stop"}),
    ):
        await llm_service.generate_structured_text(
            "make some json", _target(_OLLAMA_URL, model="llama3"), json_mode=True
        )
    assert ollama["json"]["format"] == "json"

    anthropic: dict = {}
    with patch.object(
        httpx.AsyncClient,
        "post",
        _capturing_post(anthropic, {"content": [{"type": "text", "text": "{}"}]}),
    ):
        await llm_service.generate_structured_text(
            "make some json",
            _target(_ANTHROPIC_URL, model="claude-opus-5"),
            json_mode=True,
        )
    assert "output_config" not in anthropic["json"]


async def test_prose_mode_never_carries_a_schema():
    # json_mode=False is prose; a schema would turn a storyline into JSON.
    captured: dict = {}
    payload = {"content": [{"type": "text", "text": "a short tale"}]}
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        out = await llm_service.generate_structured_text(
            "tell me a tale",
            _target(_ANTHROPIC_URL, model="claude-opus-5"),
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


# --- Ollama's own thinking toggle (#232) --------------------------------------
#
# _structured_llamacpp's chat_template_kwargs fix (v3.10) only covered the
# OpenAI-compatible path. Ollama's /api/generate has its own boolean for the
# same concept, and json_mode calls never set it — so an Ollama-served
# reasoning model asked for JSON burns its whole budget in the separate
# "thinking" field and "response" comes back empty.


async def test_ollama_json_mode_disables_thinking():
    captured: dict = {}
    payload = {"response": '{"ok": true}', "done_reason": "stop"}
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        out = await llm_service.generate_structured_text(
            "make some json", _target(_OLLAMA_URL, model="llama3"), json_mode=True
        )

    assert out == '{"ok": true}'
    assert captured["json"]["think"] is False


async def test_ollama_prose_mode_omits_thinking_kwarg():
    """Prose deliberately keeps reasoning on — see _structured_llamacpp for why."""
    captured: dict = {}
    payload = {"response": "a short tale", "done_reason": "stop"}
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        out = await llm_service.generate_structured_text(
            "tell me a tale",
            _target(_OLLAMA_URL, model="llama3"),
            json_mode=False,
            max_tokens=None,
        )

    assert out == "a short tale"
    assert "think" not in captured["json"]


# --- Empty content on finish_reason='length' (#232) ---------------------------
#
# _reject_if_truncated only fires once content exists — a response that never
# produced any visible text at all (the whole budget went to hidden
# reasoning_content) takes a different path in _structured_llamacpp entirely,
# and used to land on a generic "may not support json_object mode" message
# that pointed an operator with a reasoning model at the wrong fix.


async def test_llamacpp_empty_content_at_length_names_the_output_cap():
    payload = {
        "choices": [{"message": {"content": ""}, "finish_reason": "length"}],
        "usage": {"completion_tokens": 2048},
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        with pytest.raises(RuntimeError, match="output token limit"):
            await llm_service.generate_structured_text(
                "propose lore", _target(_LLAMACPP_URL, model="qwen3.5"), json_mode=True
            )


async def test_the_output_cap_failure_is_a_type_and_not_only_a_sentence():
    """#507: the preflight probe retries this condition with a larger budget,
    and it has to recognise it without matching the operator-facing wording —
    which is free to change, and did."""
    payload = {
        "choices": [{"message": {"content": ""}, "finish_reason": "length"}],
        "usage": {"completion_tokens": 128},
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        with pytest.raises(llm_service.OutputBudgetExhausted) as caught:
            await llm_service.generate_structured_text(
                "write three sentences",
                _target(_LLAMACPP_URL, model="qwen3.5"),
                json_mode=False,
                max_tokens=128,
            )

    # Still a RuntimeError, so every existing caller and test is unchanged.
    assert isinstance(caught.value, RuntimeError)
    assert caught.value.max_tokens == 128
    assert caught.value.provider == "llamacpp"


async def test_the_tokens_survive_the_output_cap_raise():
    """#507: the answer is missing, the tokens are not.

    The model decoded a full budget's worth and occupied the endpoint for as
    long as it took. The hardware preflight's generation rate is exactly those
    tokens over that wall clock, so the usage has to reach the meter — this
    transport is the only one that raises before ``_check_usage`` records it,
    which is why the bundled reasoning stack measured nothing.
    """
    payload = {
        "choices": [{"message": {"content": ""}, "finish_reason": "length"}],
        "usage": {"prompt_tokens": 197, "completion_tokens": 512},
    }
    with meter_scope() as meter:
        with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
            with pytest.raises(llm_service.OutputBudgetExhausted):
                await llm_service.generate_structured_text(
                    "write three sentences",
                    _target(_LLAMACPP_URL, model="qwen3.5"),
                    json_mode=False,
                    max_tokens=512,
                )

    assert meter.calls == 1
    assert meter.completion_tokens == 512
    assert meter.prompt_tokens == 197
    # And the normalised flag says *why* there is no text, so a caller need not
    # read the operator-facing sentence to find out.
    assert meter.truncated is True


async def test_llamacpp_empty_content_at_stop_keeps_the_generic_message():
    """A model that legitimately returns nothing (finish_reason='stop') is a
    different failure — most likely a json_object-mode-incompatible backend —
    and must not be told to raise max_tokens, which would not fix it."""
    payload = {
        "choices": [{"message": {"content": ""}, "finish_reason": "stop"}],
        "usage": {"completion_tokens": 3},
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        with pytest.raises(RuntimeError, match="may not support json_object mode"):
            await llm_service.generate_structured_text(
                "propose lore", _target(_LLAMACPP_URL, model="qwen3.5"), json_mode=True
            )


# --- "Test LLM" connection probes (#232) --------------------------------------
#
# Admin -> Bot Settings' Test LLM button used a flat max_tokens=16 with no
# thinking-disable at all, on all four providers. A reasoning model spends
# that entire budget on hidden reasoning and the probe comes back with an
# empty reply, which reads as a dead endpoint on a perfectly healthy one.


async def test_llamacpp_probe_disables_thinking_and_raises_the_budget():
    from app.services.audio_service import _TEST_LLM_MAX_TOKENS, test_llm

    captured: dict = {}
    payload = {"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]}
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        out = await test_llm(_target(_LLAMACPP_URL, model="qwen3.5"))

    assert out == "OK"
    assert captured["json"]["max_tokens"] == _TEST_LLM_MAX_TOKENS
    assert _TEST_LLM_MAX_TOKENS > 16
    assert captured["json"]["chat_template_kwargs"] == {"enable_thinking": False}


async def test_llamacpp_probe_reports_reasoning_only_when_content_is_empty():
    """A backend that ignores enable_thinking still burns the probe budget on
    hidden reasoning — the endpoint answered, so this must not look like a
    failed connection test."""
    from app.services.audio_service import _TEST_LLM_REASONING_ONLY_REPLY, test_llm

    payload = {
        "choices": [
            {
                "message": {"content": "", "reasoning_content": "thinking hard..."},
                "finish_reason": "length",
            }
        ]
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        out = await test_llm(_target(_LLAMACPP_URL, model="qwen3.5"))

    assert out == _TEST_LLM_REASONING_ONLY_REPLY


async def test_ollama_probe_disables_thinking():
    from app.services.audio_service import _TEST_LLM_MAX_TOKENS, test_llm

    captured: dict = {}
    payload = {"response": "OK", "done_reason": "stop"}
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        out = await test_llm(_target(_OLLAMA_URL, model="llama3"))

    assert out == "OK"
    assert captured["json"]["think"] is False
    assert captured["json"]["options"]["num_predict"] == _TEST_LLM_MAX_TOKENS


async def test_ollama_probe_reports_reasoning_only_when_response_is_empty():
    from app.services.audio_service import _TEST_LLM_REASONING_ONLY_REPLY, test_llm

    payload = {"response": "", "thinking": "thinking hard...", "done_reason": "stop"}
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        out = await test_llm(_target(_OLLAMA_URL, model="llama3"))

    assert out == _TEST_LLM_REASONING_ONLY_REPLY


async def test_anthropic_probe_raises_the_budget():
    from app.services.audio_service import _TEST_LLM_MAX_TOKENS, test_llm

    captured: dict = {}
    payload = {"content": [{"type": "text", "text": "OK"}]}
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        out = await test_llm(
            _target(_ANTHROPIC_URL, api_key="sk-test", model="claude-haiku-4-5")
        )

    assert out == "OK"
    assert captured["json"]["max_tokens"] == _TEST_LLM_MAX_TOKENS


async def test_openai_probe_raises_the_budget():
    from app.services.audio_service import _TEST_LLM_MAX_TOKENS, test_llm

    captured: dict = {}
    payload = {"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]}
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        out = await test_llm(
            _target(_OPENAI_URL, api_key="sk-test", model="gpt-4o-mini")
        )

    assert out == "OK"
    assert captured["json"]["max_completion_tokens"] == _TEST_LLM_MAX_TOKENS


# ── The output cap and the default model on OpenAI (#1712) ────────────────────


async def _openai_probe(target):
    from app.services.audio_service import test_llm

    await test_llm(target)


async def _openai_summary(target):
    from app.services.audio_service import _summarise_openai

    await _summarise_openai("sum it up", target)


async def _openai_question(target):
    from app.providers.registry import resolve_llm_provider
    from app.services.audio_service import _qa_openai

    await _qa_openai(
        "who?",
        target,
        provider=resolve_llm_provider(target.endpoint_url, provider="openai"),
    )


async def _openai_structured(target):
    await llm_service.generate_structured_text(
        "make some json", target, json_mode=True, max_tokens=2048
    )


_OPENAI_CALLS = [_openai_probe, _openai_summary, _openai_question, _openai_structured]


async def _sent_by(call, url, model):
    captured: dict = {}
    payload = {"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]}
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        await call(_target(url, api_key="sk-test", model=model, provider="openai"))
    return captured["json"]


@pytest.mark.parametrize("call", _OPENAI_CALLS)
@pytest.mark.parametrize(
    ("url", "sent", "not_sent"),
    [
        (_OPENAI_URL, "max_completion_tokens", "max_tokens"),
        (
            "https://eu.api.openai.com/v1/chat/completions",
            "max_completion_tokens",
            "max_tokens",
        ),
        (
            "https://api.groq.com/openai/v1/chat/completions",
            "max_tokens",
            "max_completion_tokens",
        ),
        # Names OpenAI without being it.
        (
            "https://api.openai.com.proxy.example/v1/chat/completions",
            "max_tokens",
            "max_completion_tokens",
        ),
        (
            "https://fakeapi.openai.com/v1/chat/completions",
            "max_tokens",
            "max_completion_tokens",
        ),
    ],
)
async def test_the_output_cap_uses_the_name_the_server_accepts(
    call, url, sent, not_sent
):
    """OpenAI's reasoning models refuse ``max_tokens``; another server that
    speaks the same dialect may know nothing else."""
    body = await _sent_by(call, url, "some-model")

    assert body[sent] > 0
    assert not_sent not in body


@pytest.mark.parametrize("call", _OPENAI_CALLS)
async def test_no_model_chosen_asks_for_the_default_without_hidden_reasoning(call):
    body = await _sent_by(call, _OPENAI_URL, "")

    assert body["model"] == "gpt-6-luna"
    assert body["reasoning_effort"] == "none"


@pytest.mark.parametrize("call", _OPENAI_CALLS)
async def test_a_chosen_model_is_sent_as_named(call):
    """Some models refuse a request that sets the reasoning effort."""
    body = await _sent_by(call, _OPENAI_URL, "gpt-6.2-sol")

    assert body["model"] == "gpt-6.2-sol"
    assert "reasoning_effort" not in body


async def test_openai_probe_reports_reasoning_only_when_billed_but_no_text():
    """o-series reasoning models never return the hidden reasoning text, but
    usage.completion_tokens_details.reasoning_tokens proves the round trip
    reached a live model rather than a broken one."""
    from app.services.audio_service import _TEST_LLM_REASONING_ONLY_REPLY, test_llm

    payload = {
        "choices": [{"message": {"content": ""}, "finish_reason": "length"}],
        "usage": {"completion_tokens_details": {"reasoning_tokens": 64}},
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        out = await test_llm(_target(_OPENAI_URL, api_key="sk-test", model="o1-mini"))

    assert out == _TEST_LLM_REASONING_ONLY_REPLY


# ── Deterministic sampling for structured extraction (#423) ───────────────────


async def test_llamacpp_json_mode_requests_greedy_decoding():
    """Structured extraction is sent at temperature 0.

    We previously sent no sampling parameters at all, so every extraction ran at
    llama.cpp's creative-writing default. Measured end to end that made summary
    coverage vary 8x run to run on one real session — a GM could get 1 of 11
    events or 8 of 11 from the same recording, with nothing reporting a problem.
    Extraction against a fixed schema has one right answer in the transcript;
    variety can only move away from it.
    """
    captured: dict = {}
    payload = {
        "choices": [{"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}]
    }
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        await llm_service.generate_structured_text(
            "extract some json", _target(_LLAMACPP_URL, model="qwen3.5"), json_mode=True
        )

    assert captured["json"]["temperature"] == 0


async def test_llamacpp_prose_mode_leaves_sampling_alone():
    """Prose keeps the operator's sampling, exactly as it keeps their thinking.

    The same boundary #232 drew: for narrative the variety may be wanted, and
    that is not a call this module gets to make on the operator's behalf.
    """
    captured: dict = {}
    payload = {"choices": [{"message": {"content": "a short tale"}}]}
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        await llm_service.generate_structured_text(
            "tell me a tale", _target(_LLAMACPP_URL, model="qwen3.5"), json_mode=False
        )

    assert "temperature" not in captured["json"]


async def test_ollama_json_mode_requests_greedy_decoding():
    """Same rule on the other self-hosted path, carried in Ollama's `options`."""
    captured: dict = {}
    payload = {"response": '{"ok": true}', "done_reason": "stop"}
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        await llm_service.generate_structured_text(
            "extract some json", _target(_OLLAMA_URL, model="llama3"), json_mode=True
        )

    assert captured["json"]["options"]["temperature"] == 0


async def test_ollama_greedy_decoding_does_not_clobber_num_ctx():
    """`options` carries the context window too — setting one must not drop the
    other, which a plain assignment rather than a merge would do."""
    captured: dict = {}
    payload = {"response": '{"ok": true}', "done_reason": "stop"}
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        await llm_service.generate_structured_text(
            "extract some json",
            _target(_OLLAMA_URL, model="llama3", context_tokens=32768),
            json_mode=True,
        )

    assert captured["json"]["options"]["temperature"] == 0
    assert captured["json"]["options"]["num_ctx"] == 32768


async def test_hosted_providers_are_left_at_their_default_temperature():
    """OpenAI and Anthropic deliberately get no temperature (#423).

    Both reject a non-default temperature on their reasoning models, so sending
    0 would turn an intermittent quality problem into a hard 400 for exactly the
    models a GM is most likely to choose. #339 was that mistake already — a
    documented request field that was never put against the real endpoint.
    """
    for url, model, payload in (
        (
            _OPENAI_URL,
            "gpt-4o",
            {
                "choices": [
                    {"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}
                ]
            },
        ),
        (
            _ANTHROPIC_URL,
            "claude-sonnet-4-5",
            {"content": [{"type": "text", "text": '{"ok": true}'}]},
        ),
    ):
        captured: dict = {}
        with patch.object(
            httpx.AsyncClient, "post", _capturing_post(captured, payload)
        ):
            await llm_service.generate_structured_text(
                "extract some json", _target(url, model=model), json_mode=True
            )
        assert "temperature" not in captured["json"], url


# ── num_ctx is unconditional (#337) ───────────────────────────────────────────
#
# The defect these cover is not "num_ctx was never implemented" — it was, and
# the test above proves it works when a caller passes context_tokens. It is that
# the whole protection sat behind `if context_tokens:` while seventeen of
# eighteen generate_structured_text call sites passed nothing, so in practice
# almost every Ollama request in the product fell back to Ollama's 2-4k default
# and was silently truncated.
#
# Each of these fails against the old code with a KeyError: `options` was simply
# absent from the body.


async def test_ollama_sets_num_ctx_without_a_declared_window():
    """The default is a real window, not an absence.

    A caller that declares nothing is the *common* case, not the exotic one, so
    it is the one that has to be safe.
    """
    captured: dict = {}
    payload = {"response": '{"ok": true}', "done_reason": "stop"}
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        await llm_service.generate_structured_text(
            "extract some json", _target(_OLLAMA_URL, model="llama3"), json_mode=True
        )

    assert captured["json"]["options"]["num_ctx"] == llm_service.DEFAULT_CONTEXT_TOKENS
    # Well clear of the 2048-4096 Ollama would have applied on its own — the
    # gap between those two numbers is the whole bug.
    assert captured["json"]["options"]["num_ctx"] > 4096


async def test_ollama_prose_sets_num_ctx_without_a_declared_window():
    """Prose carries the largest prompts in the product, so it mattered most."""
    captured: dict = {}
    payload = {"response": "a summary", "done_reason": "stop"}
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        await llm_service.generate_structured_text(
            "summarise this session",
            _target(_OLLAMA_URL, model="llama3"),
            json_mode=False,
        )

    assert captured["json"]["options"]["num_ctx"] == llm_service.DEFAULT_CONTEXT_TOKENS


async def test_a_declared_window_still_wins_over_the_default():
    """The default is a floor, not a ceiling — #336's plumbing must still land."""
    captured: dict = {}
    payload = {"response": '{"ok": true}', "done_reason": "stop"}
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        await llm_service.generate_structured_text(
            "extract some json",
            _target(_OLLAMA_URL, model="llama3", context_tokens=131072),
            json_mode=True,
        )

    assert captured["json"]["options"]["num_ctx"] == 131072


@pytest.mark.parametrize("bad", [0, -1, None, "", "not-a-number"])
async def test_an_unusable_window_falls_back_rather_than_disabling_num_ctx(bad):
    """A junk value must not reopen the hole it used to open.

    `if context_tokens:` treated 0, None and "" alike as "send no num_ctx at
    all", which is the worst available reading of a bad setting: it silently
    restores Ollama's 2k default.
    """
    captured: dict = {}
    payload = {"response": '{"ok": true}', "done_reason": "stop"}
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        await llm_service.generate_structured_text(
            "extract some json",
            _target(_OLLAMA_URL, model="llama3", context_tokens=bad),
            json_mode=True,
        )

    assert captured["json"]["options"]["num_ctx"] == llm_service.DEFAULT_CONTEXT_TOKENS


# ── Preflight (#336) ──────────────────────────────────────────────────────────


def test_preflight_passes_a_prompt_that_fits():
    assert llm_service.preflight_prompt(
        prompt="short", context_tokens=32768, provider="llama.cpp"
    )


def test_preflight_flags_a_prompt_that_does_not_fit(caplog):
    """Over-budget warns and returns False — it does not raise (see #336)."""
    # 0.7 * 4096 = 2867 tokens of budget; ~3.4 chars/token.
    oversized = "x" * (4096 * 4)
    with caplog.at_level("WARNING"):
        fits = llm_service.preflight_prompt(
            prompt=oversized, context_tokens=4096, provider="llama.cpp"
        )

    assert fits is False
    assert "front-truncates" in caplog.text
    # The prompt itself is never logged.
    assert oversized not in caplog.text


def test_preflight_counts_the_system_prompt_too():
    """The system prompt shares the window — a preflight that ignores it is
    exactly the accounting error that loses the speaker legend."""
    # 0.7 * 8192 = 5734 tokens of budget. The body is ~589 of them on its own;
    # the system prompt adds ~7059, which is what takes the pair over.
    body = "x" * 2000
    system = "y" * 24000
    assert llm_service.preflight_prompt(
        prompt=body, context_tokens=8192, provider="llama.cpp"
    )
    assert not llm_service.preflight_prompt(
        prompt=body, context_tokens=8192, provider="llama.cpp", system_prompt=system
    )


# ── Prose flags, structured raises (#338) ─────────────────────────────────────
#
# The asymmetry is deliberate and these pin it down in both directions, because
# it is the kind of inconsistency a later reader "tidies up" — making prose raise
# would lose GMs half-summaries they could have used; making JSON return would
# hand `repair_json_object` a partial object to salvage, which is #293.


def test_truncated_prose_reports_the_truncation_rather_than_raising():
    """Returning is only defensible if the caller is *told* — the return value
    is what carries the flag up to SummarisationRun.truncated."""
    assert (
        llm_service._reject_if_truncated(
            truncated=True, json_mode=False, provider="llama.cpp"
        )
        is True
    )


def test_truncated_structured_output_still_raises():
    with pytest.raises(RuntimeError, match="partial JSON object cannot be trusted"):
        llm_service._reject_if_truncated(
            truncated=True, json_mode=True, provider="llama.cpp"
        )


@pytest.mark.parametrize("json_mode", [True, False])
def test_an_untruncated_response_reports_nothing(json_mode):
    """The flag must mean "cut off", not "we checked" — a run marked truncated
    on every summary tells a GM nothing."""
    assert (
        llm_service._reject_if_truncated(
            truncated=False, json_mode=json_mode, provider="llama.cpp"
        )
        is False
    )


# ── Prose that replaces a page has to be whole (#1689) ────────────────────────

_CUT_SHORT = "The road north was"

_CUT_SHORT_REPLIES = [
    pytest.param(
        "http://ollama:11434",
        "ollama",
        {
            "response": _CUT_SHORT,
            "done_reason": "length",
            "prompt_eval_count": 40,
            "eval_count": 900,
        },
        id="ollama",
    ),
    pytest.param(
        _LLAMACPP_URL,
        "llamacpp",
        {
            "choices": [
                {"message": {"content": _CUT_SHORT}, "finish_reason": "length"}
            ],
            "usage": {"prompt_tokens": 40, "completion_tokens": 900},
        },
        id="llamacpp",
    ),
    pytest.param(
        "https://api.openai.com/v1/chat/completions",
        "openai",
        {
            "choices": [
                {"message": {"content": _CUT_SHORT}, "finish_reason": "length"}
            ],
            "usage": {"prompt_tokens": 40, "completion_tokens": 900},
        },
        id="openai",
    ),
    pytest.param(
        "https://api.anthropic.com/v1/messages",
        "anthropic",
        {
            "content": [{"type": "text", "text": _CUT_SHORT}],
            "stop_reason": "max_tokens",
            "usage": {"input_tokens": 40, "output_tokens": 900},
        },
        id="anthropic",
    ),
]


@pytest.mark.parametrize("url, provider, payload", _CUT_SHORT_REPLIES)
async def test_prose_that_must_be_whole_is_refused_when_cut_short(
    url, provider, payload
):
    target = _target(url, model="m", api_key="k", provider=provider)
    with meter_scope() as meter:
        with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
            with pytest.raises(llm_service.ReplyCutShort):
                await llm_service.generate_structured_text(
                    "rewrite this page", target, json_mode=False, whole=True
                )
    # Refused, and still paid for.
    assert (meter.calls, meter.completion_tokens) == (1, 900)


@pytest.mark.parametrize("url, provider, payload", _CUT_SHORT_REPLIES)
async def test_other_prose_cut_short_is_still_returned(url, provider, payload):
    target = _target(url, model="m", api_key="k", provider=provider)
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        text = await llm_service.generate_structured_text(
            "summarise this", target, json_mode=False
        )
    assert text == _CUT_SHORT


@pytest.mark.parametrize("url, provider, payload", _CUT_SHORT_REPLIES)
async def test_a_refused_structured_reply_is_still_counted(url, provider, payload):
    target = _target(url, model="m", api_key="k", provider=provider)
    with meter_scope() as meter:
        with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
            with pytest.raises(RuntimeError, match="partial JSON object"):
                await llm_service.generate_structured_text(
                    "propose lore", target, json_mode=True
                )
    assert (meter.calls, meter.completion_tokens) == (1, 900)


async def test_openai_answering_with_no_text_is_an_empty_reply():
    payload = {
        "choices": [
            {"message": {"content": None, "refusal": "No."}, "finish_reason": "stop"}
        ],
        "usage": {"prompt_tokens": 4, "completion_tokens": 2},
    }
    target = _target(
        "https://api.openai.com/v1/chat/completions",
        model="m",
        api_key="k",
        provider="openai",
    )
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        text = await llm_service.generate_structured_text(
            "summarise this", target, json_mode=False
        )
    assert text == ""


# ── Prompt-consumption checking across every provider (#351) ──────────────────
#
# `_warn_if_prompt_truncated` used to be called from exactly one site — the
# Ollama path — so a front-truncated prompt on llama.cpp, Anthropic or OpenAI
# produced no signal at all. Usage reading now goes through the provider, so one
# check covers all four. These assert that it actually does.

_LONG_PROMPT = "the party descends into the crypt. " * 400


def _usage_payload(provider: str, prompt_tokens: int) -> dict:
    """A successful response reporting *prompt_tokens* consumed."""
    return {
        "ollama": {
            "response": '{"ok": true}',
            "done_reason": "stop",
            "prompt_eval_count": prompt_tokens,
        },
        "llamacpp": {
            "choices": [
                {"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}
            ],
            "usage": {"prompt_tokens": prompt_tokens},
        },
        "openai": {
            "choices": [
                {"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}
            ],
            "usage": {"prompt_tokens": prompt_tokens},
        },
        "anthropic": {
            "content": [{"type": "text", "text": '{"ok": true}'}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": prompt_tokens},
        },
    }[provider]


@pytest.mark.parametrize(
    "url,provider",
    [
        (_OLLAMA_URL, "ollama"),
        (_LLAMACPP_URL, "llamacpp"),
    ],
)
async def test_a_short_prompt_count_warns_on_a_non_caching_provider(
    url, provider, caplog
):
    """The regression this closed: llama.cpp never looked at the input side.

    Both self-hosted paths front-truncate and neither caches, so a low count
    here has exactly one meaning — and these are the deployments where the
    window is most likely misconfigured in the first place.
    """
    payload = _usage_payload(provider, prompt_tokens=5)
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        with caplog.at_level("WARNING"):
            await llm_service.generate_structured_text(
                _LONG_PROMPT, _target(url, model="m"), json_mode=True
            )

    assert "may have been truncated" in caplog.text


@pytest.mark.parametrize(
    "url,provider",
    [
        (_ANTHROPIC_URL, "anthropic"),
        (_OPENAI_URL, "openai"),
    ],
)
async def test_a_caching_provider_stays_quiet_because_the_count_is_ambiguous(
    url, provider, caplog
):
    """A low input count on a caching provider means "cache hit" at least as
    often as "truncated", and the two are indistinguishable from here.

    Both hosted providers cache prompt prefixes; neither front-truncates. So
    the check is skipped rather than fired — a warning on every second request
    trains an operator to ignore the one that matters.
    """
    payload = _usage_payload(provider, prompt_tokens=5)
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        with caplog.at_level("WARNING"):
            await llm_service.generate_structured_text(
                _LONG_PROMPT, _target(url, model="m"), json_mode=True
            )

    assert "may have been truncated" not in caplog.text


@pytest.mark.parametrize(
    "url,provider",
    [
        (_OLLAMA_URL, "ollama"),
        (_LLAMACPP_URL, "llamacpp"),
    ],
)
async def test_a_full_prompt_count_warns_on_nobody(url, provider, caplog):
    """The check must mean "short", not "we looked"."""
    payload = _usage_payload(
        provider, prompt_tokens=llm_service.estimate_tokens(_LONG_PROMPT)
    )
    with patch.object(httpx.AsyncClient, "post", _capturing_post({}, payload)):
        with caplog.at_level("WARNING"):
            await llm_service.generate_structured_text(
                _LONG_PROMPT, _target(url, model="m"), json_mode=True
            )

    assert "may have been truncated" not in caplog.text


async def test_an_explicitly_configured_provider_overrides_the_url(caplog):
    """A gateway on a custom domain is no longer read as llama.cpp.

    Asserted through the wire body rather than a log line: the Ollama transport
    is the only one carrying a visible trace (options.num_ctx), so this proves
    the *transport* switched, not merely the label.
    """
    captured: dict = {}
    payload = _usage_payload("ollama", prompt_tokens=900)
    with patch.object(httpx.AsyncClient, "post", _capturing_post(captured, payload)):
        await llm_service.generate_structured_text(
            "make some json",
            _target("https://ai.mycompany.example/v1", model="m", provider="ollama"),
            json_mode=True,
        )

    assert captured["url"].endswith("/api/generate")
    assert captured["json"]["options"]["num_ctx"] == llm_service.DEFAULT_CONTEXT_TOKENS


# ── The explicit provider is honoured on every path (#484) ────────────────────
#
# #351 made provider identity configuration, and generate_structured_text and
# answer_question resolve it. Two paths went on sniffing the URL and ignoring
# the setting: the prose summary dispatcher and the admin connection test. So an
# operator who pinned "anthropic" on their own gateway got structured
# generation and /ask routed correctly, and their session summaries sent to the
# llama.cpp transport — with the Anthropic key in a Bearer header rather than
# x-api-key, against an endpoint that does not speak that contract.
#
# The assertions are on which coroutine was awaited, because "which transport"
# is precisely the thing that was wrong; a body-shape assertion would pass on a
# transport that merely happened to look similar.


async def test_the_prose_summary_honours_an_explicit_provider(monkeypatch):
    """A pinned provider must beat the URL, on the path that carries the
    largest prompts in the product."""
    from app.services import audio_service

    anthropic = AsyncMock(return_value="a summary")
    llamacpp = AsyncMock(return_value="the wrong transport answered")
    monkeypatch.setattr(audio_service, "_summarise_anthropic", anthropic)
    monkeypatch.setattr(audio_service, "_summarise_llamacpp", llamacpp)

    out = await audio_service._dispatch_prose(
        "summarise this session",
        target=_target(
            _GATEWAY_URL,
            api_key="sk-test",
            model="claude-haiku-4-5",
            provider="anthropic",
        ),
        system_prompt="you are a campaign scribe",
    )

    assert out == "a summary"
    anthropic.assert_awaited_once()
    llamacpp.assert_not_awaited()


async def test_the_admin_connection_test_honours_an_explicit_provider(monkeypatch):
    """The probe is only worth anything if it probes what generation will use.

    Reporting a healthy connection through a transport nothing else in the
    product would have chosen is worse than reporting nothing.
    """
    from app.services import audio_service

    anthropic = AsyncMock(return_value="OK")
    llamacpp = AsyncMock(return_value="the wrong transport answered")
    monkeypatch.setattr(audio_service, "_test_llm_anthropic", anthropic)
    monkeypatch.setattr(audio_service, "_test_llm_llamacpp", llamacpp)

    out = await audio_service.test_llm(
        _target(
            _GATEWAY_URL,
            api_key="sk-test",
            model="claude-haiku-4-5",
            provider="anthropic",
        )
    )

    assert out == "OK"
    anthropic.assert_awaited_once()
    llamacpp.assert_not_awaited()


async def test_an_unset_provider_still_falls_back_to_the_url_guess(monkeypatch):
    """The sniff is a migration path with a visible exit, not a dead branch —
    a deployment that has configured nothing must keep working."""
    from app.services import audio_service

    anthropic = AsyncMock(return_value="a summary")
    llamacpp = AsyncMock(return_value="a summary")
    monkeypatch.setattr(audio_service, "_summarise_anthropic", anthropic)
    monkeypatch.setattr(audio_service, "_summarise_llamacpp", llamacpp)

    await audio_service._dispatch_prose(
        "summarise this session",
        target=_target(_GATEWAY_URL, model="qwen3.5"),
        system_prompt="you are a campaign scribe",
    )

    llamacpp.assert_awaited_once()
    anthropic.assert_not_awaited()
