"""Every Workbench tool declares the JSON it answers with (lane 6 PR 2, #732).

``ToolDef.output_schema`` is passed to the transport as ``json_schema``. On
llama.cpp and Ollama the schema becomes a decoding grammar, so dev's small
local model cannot answer with prose; and the e2e fake AI answers any request
carrying a schema with a minimal instance of it, which is how J3's tools get
an answer without a script (survey headline 8).

The schemas are held to what every provider accepts in strict mode: each
object closes its properties (``additionalProperties: false``) and requires
all of them, and nothing beyond the handful of keywords used here appears.
"""

import json
from unittest.mock import AsyncMock, patch

from app.providers.llm import LLMConfig
from app.services import generation_service
from app.services.generation_service import GENERATOR_TOOLS

_LLM_CFG = LLMConfig(
    endpoint_url="https://api.openai.com/v1/chat/completions",
    api_key="test-key",
    model="gpt-4o-mini",
    context_tokens=128_000,
    provider="",
)

_KEYWORDS = {"type", "properties", "required", "additionalProperties", "items", "enum"}
#: What the e2e fake writes for a string: a sentence, not "string".
_SENTENCE = "The lamps sway over the assay yard"


def _strict(schema: dict, where: str) -> None:
    assert set(schema) <= _KEYWORDS, f"{where}: {set(schema) - _KEYWORDS}"
    if schema.get("type") == "object":
        assert schema.get("additionalProperties") is False, where
        assert sorted(schema.get("required", [])) == sorted(schema["properties"]), where
        for key, sub in schema["properties"].items():
            _strict(sub, f"{where}.{key}")
    if schema.get("type") == "array":
        _strict(schema["items"], f"{where}[]")


def _instance(schema: dict):
    """A minimal value, as ``e2e/fakes/fake_ai.py`` builds one."""
    if schema.get("enum"):
        return schema["enum"][0]
    kind = schema.get("type")
    if kind == "object":
        return {k: _instance(schema["properties"][k]) for k in schema["required"]}
    if kind == "array":
        return [_instance(schema["items"])]
    if kind == "integer":
        return 1
    if kind == "number":
        return 1.0
    if kind == "boolean":
        return True
    return _SENTENCE


def test_every_tool_declares_a_strict_output_schema():
    for tool_id, tool in GENERATOR_TOOLS.items():
        assert tool.output_schema, f"{tool_id} has no output schema"
        assert tool.output_schema["type"] == "object"
        _strict(tool.output_schema, tool_id)


def test_a_minimal_answer_to_each_schema_parses_into_something():
    """The fake's answer is the least a model could say; every parser must
    make something of it rather than an empty result."""
    for tool_id, tool in GENERATOR_TOOLS.items():
        if tool.parse_output is None:
            continue  # a custom runner parses (names, below)
        output = tool.parse_output(json.dumps(_instance(tool.output_schema)))
        assert _SENTENCE in json.dumps(output), f"{tool_id}: {output}"


async def test_the_generic_path_sends_the_tools_schema():
    tool = GENERATOR_TOOLS["description"]
    with patch(
        "app.services.generation_service.generate_structured_text",
        new=AsyncMock(return_value=json.dumps(_instance(tool.output_schema))),
    ) as transport:
        await generation_service.run_tool(
            None, tool, None, {"subject": "the assay yard"}, _LLM_CFG
        )
    assert transport.call_args.kwargs["json_schema"] == tool.output_schema


async def test_names_sends_its_schema():
    """Names runs through its own runner, and still sends the schema.

    Its answer is not "anything minimal", though: names refuses fewer than two
    usable options, and a minimal instance has one. So the e2e fake needs a
    script for names (as the survey planned for the plan and read-aloud); a
    ``minItems`` would say it in the schema, but not every provider accepts one
    above 1 in strict mode.
    """
    from app.services import audio_service

    tool = GENERATOR_TOOLS["names"]
    answer = {
        "options": [
            {"name": "Blackwake", "description": "A drowned smuggler's cove."},
            {"name": "Saltreach", "description": "A ferry town on stilts."},
        ]
    }
    with patch(
        "app.services.audio_service.generate_structured_text",
        new=AsyncMock(return_value=json.dumps(answer)),
    ) as transport:
        options = await audio_service.generate_name_options(
            category="settlement",
            prompt=None,
            campaign_name="The Amberwake Accord",
            game_system=None,
            target=_LLM_CFG,
        )
    assert transport.call_args.kwargs["json_schema"] == tool.output_schema
    assert options == answer["options"]
