"""Beat extraction is grammar-constrained on the self-hosted path (#353).

This is the property that makes a CPU tier honest rather than merely runnable.

A small model on CPU hardware *will* be worse at finding events than a 9B on a
GPU. What must not happen is that it is worse **invisibly** — that it emits
something JSON-shaped-but-wrong, the tolerant parser rescues it, and a
confidently written summary of a session that did not happen reaches the GM.
The product's defence against that is layered, and the bottom layer is the
decoding grammar:

    llama.cpp compiles a ``json_schema`` in the request into a GBNF grammar and
    constrains sampling with it. A conforming server therefore *cannot* emit
    malformed JSON or an unexpected shape — not "is discouraged from", cannot.

Above it, chronology comes from a code-side sort and attribution from a
code-side validator (v4.0.0), so what a small model loses it loses to
*validation* — beats that fail the check are dropped and the beat validation
rate falls, which the eval harness measures — rather than to plausible fiction.

So this file asserts the bottom layer really is applied, on the wire, at the
transport, for the beat-extraction schema in particular. It matters because it
has silently not been true before: #281 records that llama.cpp's own documented
flat ``response_format`` spelling is *accepted and ignored* by real servers, so
every json_schema call in production was doing nothing at all while every unit
test stayed green. The fix was to send both spellings; the regression test is
here.

The wire fake from ``tests/conformance/stubs.py`` is imported rather than
re-implemented: it installs an ``httpx.MockTransport`` at the ``AsyncClient``
constructor, so what is asserted is the body httpx actually encoded and sent,
not the kwargs a caller passed to a patched ``.post``.
"""

import pytest

from app.providers.llm import LLMConfig
from app.services import beat_service
from app.services.beat_service import EXTRACT_SCHEMA

from tests.conformance.stubs import LlmFake, install_transport

# Neither openai.com nor anthropic.com nor an Ollama port: the llama.cpp path,
# which is what a self-hosted CPU deployment runs.
_LLAMACPP_URL = "http://cpu-box.lan:8092"

_BEATS_JSON = (
    '{"beats":[{"t_start":"00:01:00","t_end":"00:01:30","actors":["Kel"],'
    '"type":"combat","summary":"Kel kills the troll","evidence":["troll"],'
    '"narrated":false}]}'
)


def _target(**overrides) -> LLMConfig:
    return LLMConfig(
        endpoint_url=_LLAMACPP_URL,
        api_key="",
        model="qwen2.5-3b-instruct",
        context_tokens=8192,
        provider="llamacpp",
        **overrides,
    )


@pytest.mark.asyncio
async def test_beat_extraction_sends_the_schema_to_llamacpp(monkeypatch):
    """The exact schema beat extraction uses reaches the wire, both spellings.

    Both, deliberately (#281): "llama.cpp" in the wild is as often a router
    speaking the OpenAI contract as the native server, the two spell this
    differently, and we cannot ask which one an operator has. Sending both
    costs a duplicated schema; guessing one and being wrong costs the guarantee
    entirely, silently — which is what happened.
    """
    fake = LlmFake(provider="llamacpp", text=_BEATS_JSON)
    install_transport(monkeypatch, fake.handler)

    beats = await beat_service.extract_beats(
        "[00:01:00] Kel: I swing", target=_target()
    )

    assert beats and beats[0]["summary"] == "Kel kills the troll"

    body = fake.last_body
    response_format = body["response_format"]
    assert response_format["type"] == "json_schema"
    # The flat form, which llama.cpp's own README documents...
    assert response_format["schema"] == EXTRACT_SCHEMA
    # ...and the OpenAI-nested one, which is the form real servers enforce.
    assert response_format["json_schema"]["schema"] == EXTRACT_SCHEMA
    assert response_format["json_schema"]["strict"] is True


@pytest.mark.asyncio
async def test_the_schema_survives_the_whole_generate_path(monkeypatch):
    """Not just ``apply_schema`` in isolation.

    The failure mode this guards is a transport that builds a body, sets
    ``json_object`` mode and then never calls the provider's spelling at all —
    which passes every test that asserts on ``LlamaCppProvider.apply_schema``
    directly, and ships a pipeline with no grammar.
    """
    fake = LlmFake(provider="llamacpp", text='{"ok": true}')
    install_transport(monkeypatch, fake.handler)

    from app.services.llm_service import generate_structured_text

    await generate_structured_text(
        "anything",
        _target(),
        system_prompt="s",
        json_mode=True,
        json_schema={"type": "object", "properties": {"ok": {"type": "boolean"}}},
    )

    assert "json_schema" in fake.last_body["response_format"]
    # Greedy decoding and no hidden reasoning, the two other things that make a
    # small local model usable for extraction (#232, #423). They travel with
    # the schema and are worth failing together.
    assert fake.last_body["temperature"] == 0
    assert fake.last_body["chat_template_kwargs"] == {"enable_thinking": False}


@pytest.mark.asyncio
async def test_no_schema_leaves_the_advisory_json_mode_alone(monkeypatch):
    """A caller with no fixed shape still gets JSON mode and the tolerant parser.

    Worth pinning because the two are easy to conflate: ``json_object`` is
    advisory and ``json_schema`` is enforced, and a change that made the
    schemaless path *look* constrained would be the more dangerous direction.
    """
    fake = LlmFake(provider="llamacpp", text='{"ok": true}')
    install_transport(monkeypatch, fake.handler)

    from app.services.llm_service import generate_structured_text

    await generate_structured_text(
        "anything", _target(), system_prompt="s", json_mode=True, json_schema=None
    )

    assert fake.last_body["response_format"] == {"type": "json_object"}


@pytest.mark.asyncio
async def test_the_beat_schema_is_closed(monkeypatch):
    """A grammar is only worth having if it excludes things.

    An open schema — no ``required``, additional properties allowed — compiles
    to a grammar that accepts almost anything, which is indistinguishable in
    production from no schema at all.
    """
    beats = EXTRACT_SCHEMA["properties"]["beats"]["items"]

    assert EXTRACT_SCHEMA.get("required") == ["beats"]
    assert EXTRACT_SCHEMA.get("additionalProperties") is False
    assert beats.get("additionalProperties") is False
    for field in ("t_start", "t_end", "actors", "type", "summary", "evidence"):
        assert field in beats["properties"], field
        assert field in beats["required"], field
    # The event kinds are an enum, not a free string: a model that invented a
    # sixth kind would slip past every downstream check, because nothing after
    # extraction validates the vocabulary.
    assert beats["properties"]["type"]["enum"]
