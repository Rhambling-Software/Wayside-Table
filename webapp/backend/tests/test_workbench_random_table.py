"""Tests for the GM Workbench random table generator (#147).

Covers the ``random_table`` tool registered in ``GENERATOR_TOOLS`` end to end
through the shared ``POST …/workbench/{tool_id}/generate`` endpoint: happy
path + persistence, param validation (die_size restricted to 6/12/20, prompt
required), the GM-only boundary, and a unit test for
``_parse_random_table_output``'s tolerance of malformed replies.

The LLM is mocked at the ``generation_service.generate_structured_text`` seam
(the transport the generic path calls), mirroring
``test_workbench_description.py``.
"""

from unittest.mock import AsyncMock, patch

from httpx import AsyncClient

from app.models.campaign import Campaign
from app.services.generation_service import _parse_random_table_output
from app.providers.llm import LLMConfig

_LLM_CFG = LLMConfig(
    endpoint_url="https://api.openai.com/v1/chat/completions",
    api_key="test-key",
    model="gpt-4o-mini",
    context_tokens=128_000,
    provider="",
)

_D6_TABLE = (
    '{"die_size": 6, "entries": ['
    '{"roll": 1, "text": "A rusted signpost, illegible."}, '
    '{"roll": 2, "text": "A merchant caravan, wheel broken."}, '
    '{"roll": 3, "text": "A crumbling roadside shrine."}, '
    '{"roll": 4, "text": "Wolves, three of them, watching."}, '
    '{"roll": 5, "text": "A lone traveler asking for directions."}, '
    '{"roll": 6, "text": "An overturned cart, cargo scattered."}'
    "]}"
)


# ── Generate: happy path + persistence ─────────────────────────────────────────


@patch(
    "app.services.generation_service.generate_structured_text", new_callable=AsyncMock
)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_random_table_returns_d6_table(
    mock_llm_config,
    mock_generate,
    gm_client: AsyncClient,
    campaign: Campaign,
):
    mock_llm_config.return_value = _LLM_CFG
    mock_generate.return_value = _D6_TABLE

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/random_table/generate",
        json={"prompt": "random encounters on the road", "die_size": 6},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["tool_id"] == "random_table"
    assert body["status"] == "ready"
    assert body["error"] is None
    output = body["output"]
    assert output["die_size"] == 6
    assert len(output["entries"]) == 6
    assert [e["roll"] for e in output["entries"]] == [1, 2, 3, 4, 5, 6]
    assert all(e["text"] for e in output["entries"])

    # The prompt handed to the transport names the die size and prompt.
    user_prompt = mock_generate.await_args.args[0]
    assert "d6" in user_prompt
    assert "random encounters on the road" in user_prompt

    # Persisted and visible through the #138 history surface.
    history = (
        await gm_client.get(f"/api/campaigns/{campaign.id}/workbench/history")
    ).json()
    assert len(history) == 1
    assert history[0]["id"] == body["id"]
    assert history[0]["output"]["entries"] == output["entries"]


@patch(
    "app.services.generation_service.generate_structured_text", new_callable=AsyncMock
)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_random_table_default_die_size_is_6(
    mock_llm_config,
    mock_generate,
    gm_client: AsyncClient,
    campaign: Campaign,
):
    mock_llm_config.return_value = _LLM_CFG
    mock_generate.return_value = _D6_TABLE

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/random_table/generate",
        json={"prompt": "weird weather"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["params"]["die_size"] == 6


# ── Validation ───────────────────────────────────────────────────────────────


async def test_random_table_bad_die_size_is_422(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/random_table/generate",
        json={"prompt": "loot drops", "die_size": 10},
    )
    assert resp.status_code == 422


async def test_random_table_empty_prompt_is_422(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/random_table/generate",
        json={"prompt": ""},
    )
    assert resp.status_code == 422

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/random_table/generate",
        json={},
    )
    assert resp.status_code == 422


async def test_random_table_entry_ids_must_be_uuids(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/random_table/generate",
        json={"prompt": "loot drops", "entry_ids": ["nope"]},
    )
    assert resp.status_code == 422


# ── GM-only boundary ─────────────────────────────────────────────────────────


async def test_random_table_is_gm_only(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    # No gm_client requested alongside player_client — both fixtures write the
    # shared get_current_user dependency override, so requesting both would
    # make the "player" act as GM and the gate would appear to pass.
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/workbench/random_table/generate",
        json={"prompt": "random encounters"},
    )
    assert resp.status_code == 403


# ── Unit: tolerant parsing ───────────────────────────────────────────────────


def test_parse_random_table_output_handles_malformed_reply():
    # die_size missing, entries have bad/duplicate roll numbers — renumbered.
    result = _parse_random_table_output(
        '{"entries": [{"roll": "x", "text": "A"}, {"text": "B"}, '
        '{"roll": 1, "text": "C"}]}'
    )
    assert result["die_size"] == 3
    assert result["entries"] == [
        {"roll": 1, "text": "A"},
        {"roll": 2, "text": "B"},
        {"roll": 3, "text": "C"},
    ]

    # die_size given as a string is coerced.
    result = _parse_random_table_output(
        '{"die_size": "6", "entries": [{"roll": 1, "text": "A"}]}'
    )
    assert result["die_size"] == 6
    assert result["entries"] == [{"roll": 1, "text": "A"}]

    # Wholly unstructured reply never raises.
    result = _parse_random_table_output("not json at all")
    assert result == {"die_size": 6, "entries": []}

    result = _parse_random_table_output("")
    assert result == {"die_size": 6, "entries": []}
