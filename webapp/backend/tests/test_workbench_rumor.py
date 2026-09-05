"""Tests for the GM Workbench rumor mill generator (#144).

Covers the ``rumor`` tool registered in ``GENERATOR_TOOLS`` end to end through
the shared ``POST …/workbench/{tool_id}/generate`` endpoint: happy path +
persistence, param validation (count bounds), the GM-only boundary, and a unit
test for ``_parse_rumor_output``'s tolerance of malformed replies.

The LLM is mocked at the ``generation_service.generate_structured_text`` seam
(the transport the generic path calls), mirroring
``test_workbench_description.py``.
"""

from unittest.mock import AsyncMock, patch

from httpx import AsyncClient

from app.models.campaign import Campaign
from app.services.generation_service import _parse_rumor_output
from app.providers.llm import LLMConfig

_LLM_CFG = LLMConfig(
    endpoint_url="https://api.openai.com/v1/chat/completions",
    api_key="test-key",
    model="gpt-4o-mini",
    context_tokens=128_000,
    provider="",
)

_RUMORS = (
    '{"rumors": ['
    '{"text": "The old mill hides a smuggler\'s tunnel.", "truth": "true"}, '
    '{"text": "The baron is secretly a doppelganger.", "truth": "false"}, '
    '{"text": "A dragon was seen near the pass, though it was likely just '
    'a wyvern.", "truth": "distorted"}'
    "]}"
)


# ── Generate: happy path + persistence ─────────────────────────────────────────


@patch(
    "app.services.generation_service.generate_structured_text", new_callable=AsyncMock
)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_rumor_returns_tagged_rumors(
    mock_llm_config,
    mock_generate,
    gm_client: AsyncClient,
    campaign: Campaign,
):
    mock_llm_config.return_value = _LLM_CFG
    mock_generate.return_value = _RUMORS

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/rumor/generate",
        json={"count": 3},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["tool_id"] == "rumor"
    assert body["status"] == "ready"
    assert body["error"] is None
    output = body["output"]
    assert set(output.keys()) == {"rumors"}
    assert len(output["rumors"]) == 3
    truths = {r["truth"] for r in output["rumors"]}
    assert truths == {"true", "false", "distorted"}
    for rumor in output["rumors"]:
        assert set(rumor.keys()) == {"text", "truth"}
        assert rumor["text"]

    # Persisted and visible through the #138 history surface.
    history = (
        await gm_client.get(f"/api/campaigns/{campaign.id}/workbench/history")
    ).json()
    assert len(history) == 1
    assert history[0]["id"] == body["id"]
    assert history[0]["status"] == "ready"
    assert history[0]["output"]["rumors"] == output["rumors"]


@patch(
    "app.services.generation_service.generate_structured_text", new_callable=AsyncMock
)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_rumor_default_count_and_prompt_includes_count(
    mock_llm_config,
    mock_generate,
    gm_client: AsyncClient,
    campaign: Campaign,
):
    mock_llm_config.return_value = _LLM_CFG
    mock_generate.return_value = _RUMORS

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/rumor/generate",
        json={},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["params"]["count"] == 5
    user_prompt = mock_generate.await_args.args[0]
    assert "5 rumors" in user_prompt


# ── Validation ───────────────────────────────────────────────────────────────


async def test_rumor_count_out_of_range_is_422(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/rumor/generate",
        json={"count": 0},
    )
    assert resp.status_code == 422

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/rumor/generate",
        json={"count": 13},
    )
    assert resp.status_code == 422


async def test_rumor_entry_ids_must_be_uuids(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/rumor/generate",
        json={"entry_ids": ["not-a-uuid"]},
    )
    assert resp.status_code == 422


# ── GM-only boundary ─────────────────────────────────────────────────────────


async def test_rumor_is_gm_only(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    # No gm_client requested alongside player_client — both fixtures write the
    # shared get_current_user dependency override, so requesting both would
    # make the "player" act as GM and the gate would appear to pass.
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/workbench/rumor/generate",
        json={"count": 3},
    )
    assert resp.status_code == 403


# ── Unit: tolerant parsing ───────────────────────────────────────────────────


def test_parse_rumor_output_handles_malformed_reply():
    # Bare prose, no JSON at all.
    result = _parse_rumor_output("The tavern keeper won't stop talking.")
    assert result["rumors"] == [
        {"text": "The tavern keeper won't stop talking.", "truth": "true"}
    ]

    # A bare JSON list instead of the documented {"rumors": [...]} wrapper.
    result = _parse_rumor_output(
        '[{"text": "A ghost haunts the inn."}, {"text": "Bad harvest coming.", '
        '"truth": "bogus"}]'
    )
    assert result["rumors"] == [
        {"text": "A ghost haunts the inn.", "truth": "true"},
        {"text": "Bad harvest coming.", "truth": "true"},
    ]

    # Empty/garbage input never raises.
    result = _parse_rumor_output("")
    assert result == {"rumors": []}

    result = _parse_rumor_output("{}")
    assert result == {"rumors": []}
