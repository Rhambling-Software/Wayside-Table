"""What every LLM adapter must do (#359).

Run once per provider — see ``cases.py``. The properties are the ones the
pipeline's two most expensive bugs came from not having:

- a **declared, positive context window**, because prompts used to be assembled
  and sent in hope (#331, #336, #337);
- **usage read from this provider's own shape**, because only one of the four
  paths read the prompt side, so three of them could be front-truncated in
  silence (#351);
- **truncation handled asymmetrically on purpose** — structured output raises,
  prose returns flagged (#293, #338) — which is a settled decision and is
  pinned here so neither half drifts toward the other;
- **the schema spelled the way the transport spells it**, because llama.cpp's
  flat form and OpenAI's nested form look alike and only one of them is
  enforced on any given endpoint (#281).

Every request is answered by an ``httpx.MockTransport``; nothing here reaches a
network unless ``--live`` is given, and the live cases skip anything that would
cost money or require a stop reason a real endpoint will not produce on demand.
"""

from __future__ import annotations

import logging

import pytest

from app.providers.llm import SchemaEnforcement
from app.services import llm_service
from app.services.llm_service import _apply_json_schema, _check_usage
from tests.conformance.stubs import llm_response_body

_SCHEMA = {
    "type": "object",
    "properties": {"beats": {"type": "array", "items": {"type": "string"}}},
    "required": ["beats"],
    "additionalProperties": False,
}

_LOGGER = "app.services.llm_service"


# ── Declarations ──────────────────────────────────────────────────────────────


def test_capabilities_are_well_formed(llm_case):
    """The declarations other code budgets against have to be usable numbers.

    ``context_tokens`` in particular: the summariser sizes its chunk windows
    from it, so a zero or negative value does not fail here — it silently
    produces a chunk size of nothing and a pipeline that never terminates.
    """
    caps = llm_case.provider().capabilities

    assert caps.name
    assert isinstance(caps.context_tokens, int)
    assert caps.context_tokens > 0
    assert isinstance(caps.schema_enforcement, SchemaEnforcement)
    assert caps.enforces_schema is (
        caps.schema_enforcement is SchemaEnforcement.ENFORCED
    )
    for flag in (
        caps.front_truncates,
        caps.reports_prompt_tokens,
        caps.prompt_caching,
        caps.batch_mode,
        caps.reasoning,
    ):
        assert isinstance(flag, bool)
    assert caps.concurrency_limit is None or caps.concurrency_limit > 0


def test_the_schema_spelling_matches_the_transport(llm_case):
    """A provider claiming ENFORCED must spell the schema the way the transport does.

    ``_apply_json_schema`` is the spelling that was learned against real
    endpoints; the provider object is what new code will call. They have to
    agree, and the failure mode if they do not is invisible — a 200 with an
    unconstrained answer.
    """
    provider = llm_case.provider()
    if not provider.capabilities.enforces_schema:
        pytest.skip("adapter does not claim to enforce schemas")

    from_provider: dict = {}
    provider.apply_schema(from_provider, _SCHEMA)

    from_transport: dict = {}
    _apply_json_schema(from_transport, provider.capabilities.name, _SCHEMA)

    assert from_provider, "a provider claiming ENFORCED spelled no schema at all"
    assert from_provider == from_transport


def test_a_none_schema_leaves_the_body_alone(llm_case):
    body = {"messages": [{"role": "user", "content": "hi"}]}
    llm_case.provider().apply_schema(body, None)
    assert body == {"messages": [{"role": "user", "content": "hi"}]}


# ── Usage ─────────────────────────────────────────────────────────────────────


def test_usage_is_normalised_from_this_providers_own_shape(llm_case):
    """Four providers, four places to look. One :class:`Usage` out of them."""
    provider = llm_case.provider()
    wire = provider.capabilities.name

    truncated = provider.read_usage(
        llm_response_body(
            wire, "partial", prompt_tokens=12_345, completion_tokens=678, truncated=True
        )
    )
    assert truncated.prompt_tokens == 12_345
    assert truncated.completion_tokens == 678
    assert truncated.truncated is True

    clean = provider.read_usage(
        llm_response_body(wire, "whole", prompt_tokens=10, completion_tokens=20)
    )
    assert clean.truncated is False

    if provider.capabilities.reports_prompt_tokens:
        assert clean.prompt_tokens == 10


def test_usage_survives_a_provider_that_reports_nothing(llm_case):
    """A body with no usage block is missing information, not broken.

    Returning ``None`` rather than ``0`` matters: zero consumed prompt tokens
    would trip the front-truncation warning on every such response.
    """
    usage = llm_case.provider().read_usage({})
    assert usage.prompt_tokens is None
    assert usage.truncated is False


# ── Transport behaviour ───────────────────────────────────────────────────────


async def test_the_schema_reaches_the_request_body(llm_case, monkeypatch):
    llm_case.require_scripting()
    provider = llm_case.provider()
    if not provider.capabilities.enforces_schema:
        pytest.skip("adapter does not claim to enforce schemas")

    fake = llm_case.install(monkeypatch, text='{"beats": ["the door opens"]}')
    await llm_service.generate_structured_text(
        "extract the beats",
        llm_case.target(),
        json_schema=_SCHEMA,
    )

    expected: dict = {}
    provider.apply_schema(expected, _SCHEMA)
    body = fake.last_body
    for key, value in expected.items():
        assert (
            body.get(key) == value
        ), f"{provider.capabilities.name} did not put {key!r} on the wire"


async def test_a_truncated_structured_response_raises(llm_case, monkeypatch):
    """#293. A partial JSON object is not a short answer, it is an untrustworthy one.

    ``repair_json_object`` will faithfully salvage the longest parsing prefix
    from it — turning "12 proposals, 9 of them lost" into "3 proposals", with
    nothing to distinguish that from a session that genuinely had 3.
    """
    llm_case.require_scripting()
    llm_case.install(monkeypatch, text='{"beats": ["a", "b"', truncated=True)

    with pytest.raises(RuntimeError, match="output cap"):
        await llm_service.generate_structured_text(
            "extract the beats", llm_case.target(), json_mode=True
        )


async def test_a_truncated_prose_response_returns_flagged(
    llm_case, monkeypatch, caplog
):
    """#338, and deliberately the opposite of the case above.

    Half a summary a GM can read and correct beats no summary at all. The
    leniency is only defensible while the truncation stays *visible*, so this
    asserts both halves: the text comes back, and the truncation is both logged
    and carried on the returned :class:`Usage` for the caller to record.
    """
    llm_case.require_scripting()
    provider = llm_case.provider()
    wire = provider.capabilities.name
    partial = "The party crossed the bridge and then"
    llm_case.install(monkeypatch, text=partial, truncated=True)

    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        text = await llm_service.generate_structured_text(
            "summarise the session",
            llm_case.target(),
            json_mode=False,
            max_tokens=64,
        )

    assert text == partial
    assert any("output cap" in record.getMessage() for record in caplog.records)

    usage = _check_usage(
        provider=provider,
        payload=llm_response_body(wire, partial, truncated=True),
        prompt="summarise the session",
        json_mode=False,
    )
    assert usage.truncated is True


async def test_an_oversized_prompt_is_reported_by_preflight(
    llm_case, monkeypatch, caplog
):
    """#351 left this a **warning**, on purpose, and this test pins that choice.

    ``estimate_tokens`` is characters over a constant and deliberately runs
    pessimistic, so raising here would refuse prompts that would have worked;
    and this layer cannot route to a chunked path, because only the callers that
    own one (``summarise``, ``extraction_windows``) know how to split their own
    prompt. Refusing to summarise a session beats summarising a tenth of one,
    but it does not beat summarising all of it.

    So the assertion is: the operator is told, **and the request still goes**.
    The day that becomes a hard check — when a provider can declare a real
    tokenizer and ``front_truncates`` is acted on — this test changes
    deliberately rather than a behaviour changing silently.
    """
    llm_case.require_free_requests()
    fake = llm_case.install(monkeypatch, text='{"beats": []}')

    window = 2048
    # Comfortably past PROMPT_BUDGET_FRACTION of the window, in the estimator's
    # own units, so the case does not depend on the exact chars-per-token.
    prompt = "the party argues about rations. " * 800

    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        await llm_service.generate_structured_text(
            prompt, llm_case.target(context_tokens=window)
        )

    assert any(
        "token budget" in record.getMessage() for record in caplog.records
    ), "an over-budget prompt was sent with no warning at all"
    assert fake.requests, "preflight is a warning, not a refusal — it must still send"


async def test_a_provider_error_surfaces_to_the_caller(llm_case, monkeypatch):
    """A 500 is raised, not swallowed into an empty summary.

    See ``LlmCase.error_type`` for why this is still ``RuntimeError`` on the LLM
    side while the ASR side is typed.
    """
    llm_case.require_scripting()
    llm_case.install(monkeypatch, status_code=500)

    with pytest.raises(llm_case.error_type, match="500"):
        await llm_service.generate_structured_text(
            "extract the beats", llm_case.target()
        )


async def test_a_prose_round_trip_returns_text(llm_case, monkeypatch):
    """The one case a live run actually spends tokens on: does it answer at all.

    ``max_tokens=None`` because a local reasoning model spends its budget
    thinking before it writes, and a small cap yields an empty response rather
    than a short one — the #232 shape. This is the same round trip the monthly
    canary makes.
    """
    fake = None if llm_case.live else llm_case.install(monkeypatch, text="OK")

    text = await llm_service.generate_structured_text(
        "Reply with the word OK and nothing else.",
        llm_case.target(),
        system_prompt="You are a health check. Answer in one word.",
        json_mode=False,
        max_tokens=None,
    )

    assert isinstance(text, str)
    assert text.strip(), "the provider returned an empty response"
    if fake is not None:
        assert text == "OK"
