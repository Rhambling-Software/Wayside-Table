"""Tests for the GM Workbench loot parcel generator (#149).

Covers the ``loot_parcel`` tool registered in ``GENERATOR_TOOLS`` end to end
through the shared ``POST …/workbench/{tool_id}/generate`` endpoint: happy
path + persistence, param validation (source required), the GM-only
boundary, and a unit test for ``_parse_loot_parcel_output``'s tolerance of
malformed replies.

The LLM is mocked at the ``generation_service.generate_structured_text`` seam
(the transport the generic path calls), mirroring
``test_workbench_description.py``. Item field names (name/qty/est_value/
currency/notes) are asserted to match ``LootEntry`` exactly, since the
result is meant to map directly onto the party loot ledger (#112).
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from httpx import AsyncClient

from app.models.campaign import Campaign
from app.services.generation_service import _parse_loot_parcel_output

_LLM_CFG = SimpleNamespace(
    endpoint_url="https://api.openai.com/v1/chat/completions",
    api_key="test-key",
    model="gpt-4o-mini",
    context_tokens=128_000,
    provider="",
)

_PARCEL = (
    '{"items": ['
    '{"name": "Potion of healing", "qty": 2, "est_value": "50", '
    '"currency": "gp", "notes": "corked, faint glow"}, '
    '{"name": "Silver signet ring", "qty": 1, "est_value": "15", '
    '"currency": "gp", "notes": "bears an unfamiliar crest"}'
    '], "flavor": "Found in a lockbox beneath the bandit captain\'s bedroll."}'
)


# ── Generate: happy path + persistence ─────────────────────────────────────────


@patch(
    "app.services.generation_service.generate_structured_text", new_callable=AsyncMock
)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_loot_parcel_returns_itemized_parcel(
    mock_llm_config,
    mock_generate,
    gm_client: AsyncClient,
    campaign: Campaign,
):
    mock_llm_config.return_value = _LLM_CFG
    mock_generate.return_value = _PARCEL

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/loot_parcel/generate",
        json={"source": "bandit captain's hideout", "party_level": "level 4, 4 PCs"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["tool_id"] == "loot_parcel"
    assert body["status"] == "ready"
    assert body["error"] is None
    output = body["output"]
    assert set(output.keys()) == {"items", "flavor"}
    assert len(output["items"]) == 2
    for item in output["items"]:
        assert set(item.keys()) == {"name", "qty", "est_value", "currency", "notes"}
    assert output["items"][0]["name"] == "Potion of healing"
    assert output["items"][0]["qty"] == 2
    assert output["flavor"].startswith("Found in a lockbox")

    # The prompt handed to the transport names the source and party hint.
    user_prompt = mock_generate.await_args.args[0]
    assert "bandit captain's hideout" in user_prompt
    assert "level 4, 4 PCs" in user_prompt

    # Persisted and visible through the #138 history surface.
    history = (
        await gm_client.get(f"/api/campaigns/{campaign.id}/workbench/history")
    ).json()
    assert len(history) == 1
    assert history[0]["id"] == body["id"]
    assert history[0]["output"]["items"] == output["items"]


@patch(
    "app.services.generation_service.generate_structured_text", new_callable=AsyncMock
)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_loot_parcel_party_level_optional(
    mock_llm_config,
    mock_generate,
    gm_client: AsyncClient,
    campaign: Campaign,
):
    mock_llm_config.return_value = _LLM_CFG
    mock_generate.return_value = _PARCEL

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/loot_parcel/generate",
        json={"source": "an abandoned wizard's tower", "party_level": "   "},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["params"]["party_level"] is None


# ── Validation ───────────────────────────────────────────────────────────────


async def test_loot_parcel_empty_source_is_422(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/loot_parcel/generate",
        json={"source": ""},
    )
    assert resp.status_code == 422

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/loot_parcel/generate",
        json={},
    )
    assert resp.status_code == 422


# ── GM-only boundary ─────────────────────────────────────────────────────────


async def test_loot_parcel_is_gm_only(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    # No gm_client requested alongside player_client — both fixtures write the
    # shared get_current_user dependency override, so requesting both would
    # make the "player" act as GM and the gate would appear to pass.
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/workbench/loot_parcel/generate",
        json={"source": "a dead dragon's hoard"},
    )
    assert resp.status_code == 403


# ── Unit: tolerant parsing ───────────────────────────────────────────────────


def test_parse_loot_parcel_output_handles_malformed_reply():
    # Missing qty, blank strings for optional fields, and a bare-string item.
    result = _parse_loot_parcel_output(
        '{"items": [{"name": "Gold coins"}, "Old boots", '
        '{"name": "Dagger", "qty": "not-a-number", "est_value": "", '
        '"currency": null, "notes": "rusted"}]}'
    )
    assert result["items"] == [
        {
            "name": "Gold coins",
            "qty": 1,
            "est_value": None,
            "currency": None,
            "notes": None,
        },
        {
            "name": "Old boots",
            "qty": 1,
            "est_value": None,
            "currency": None,
            "notes": None,
        },
        {
            "name": "Dagger",
            "qty": 1,
            "est_value": None,
            "currency": None,
            "notes": "rusted",
        },
    ]
    assert result["flavor"] is None

    # Wholly unstructured reply never raises.
    result = _parse_loot_parcel_output("not json at all")
    assert result == {"items": [], "flavor": None}

    result = _parse_loot_parcel_output("")
    assert result == {"items": [], "flavor": None}
