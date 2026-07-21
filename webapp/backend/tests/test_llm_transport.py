"""Transport-level tests for ``llm_service`` request-body construction.

Most callers mock at the ``generate_structured_text`` seam, so the actual HTTP
body each provider builds is otherwise untested. These tests patch
``httpx.AsyncClient.post`` to capture the outgoing body and assert the
provider-specific fields — in particular the ``chat_template_kwargs`` reasoning
switch on the llama.cpp / OpenAI-compatible path.
"""

from unittest.mock import patch

import httpx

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
        "choices": [
            {"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}
        ]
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
