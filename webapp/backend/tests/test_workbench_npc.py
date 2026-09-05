"""Tests for the improv NPC Workbench tools (#155): instant_npc + npc_voice.

Covers:

* the ``instant_npc`` draw pool endpoint — a warm-pool draw (no LLM), the
  low-pool refill trigger, and the cold-pool inline fallback;
* the prefetch trigger endpoint + the not-prefetchable / GM-only guards;
* the ``npc_voice`` cue generator (sync) end to end + its 422 guard;
* tolerant parsing for both tools.

The Redis pool is patched at the ``workbench_pool_service`` seam (not the raw
client) and the LLM at ``generation_service.generate_structured_text``.
"""

import json
from unittest.mock import AsyncMock, patch

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreType
from app.services import generation_result_service as results_svc
from app.services import generation_service as gen_svc
from app.providers.llm import LLMConfig

_LLM_CFG = LLMConfig(
    endpoint_url="https://api.openai.com/v1/chat/completions",
    api_key="test-key",
    model="gpt-4o-mini",
    context_tokens=128_000,
    provider="",
)

_NPC = {
    "name": "Old Marta",
    "pronouns": "she/her",
    "occupation": "Harbour fishmonger",
    "want": "To find her missing son",
    "secret": "She fences smuggled goods",
    "voice_cue": "Gravelly, never finishes a sentence",
}

_NPC_BATCH = json.dumps(
    {
        "npcs": [
            _NPC,
            {**_NPC, "name": "Brannoc"},
            {**_NPC, "name": "Sister Vey"},
        ]
    }
)

_CUES = json.dumps(
    {"cues": ["Speaks in clipped sentences.", "Taps the table twice when lying."]}
)


# ── instant_npc: draw pool ─────────────────────────────────────────────────────


@patch("app.tasks.planning_tasks.prefetch_workbench_pool.delay")
@patch("app.services.workbench_pool_service.pool_size", new_callable=AsyncMock)
@patch("app.services.workbench_pool_service.draw_from_pool", new_callable=AsyncMock)
async def test_draw_from_warm_pool_no_llm(
    mock_draw,
    mock_size,
    mock_delay,
    gm_client: AsyncClient,
    campaign: Campaign,
):
    mock_draw.return_value = _NPC
    mock_size.return_value = 6  # well above the refill threshold

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/instant_npc/draw"
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["cached"] is True
    assert body["item"]["name"] == "Old Marta"
    mock_delay.assert_not_called()


@patch("app.tasks.planning_tasks.prefetch_workbench_pool.delay")
@patch("app.services.workbench_pool_service.pool_size", new_callable=AsyncMock)
@patch("app.services.workbench_pool_service.draw_from_pool", new_callable=AsyncMock)
async def test_draw_low_pool_triggers_refill(
    mock_draw,
    mock_size,
    mock_delay,
    gm_client: AsyncClient,
    campaign: Campaign,
):
    mock_draw.return_value = _NPC
    mock_size.return_value = 1  # at/below threshold → background refill

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/instant_npc/draw"
    )
    assert resp.status_code == 200
    mock_delay.assert_called_once_with(str(campaign.id), "instant_npc")


@patch("app.tasks.planning_tasks.prefetch_workbench_pool.delay")
@patch("app.services.workbench_pool_service.fill_pool", new_callable=AsyncMock)
@patch("app.services.workbench_pool_service.draw_from_pool", new_callable=AsyncMock)
@patch(
    "app.services.generation_service.generate_structured_text", new_callable=AsyncMock
)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_draw_cold_pool_generates_inline(
    mock_llm_config,
    mock_generate,
    mock_draw,
    mock_fill,
    mock_delay,
    gm_client: AsyncClient,
    campaign: Campaign,
):
    mock_draw.return_value = None  # cold pool
    mock_llm_config.return_value = _LLM_CFG
    mock_generate.return_value = _NPC_BATCH

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/instant_npc/draw"
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["cached"] is False
    assert body["item"]["name"] == "Old Marta"
    # The other two NPCs were buffered, and a refill was queued.
    assert mock_fill.await_count == 1
    buffered = mock_fill.call_args.args[2]
    assert [n["name"] for n in buffered] == ["Brannoc", "Sister Vey"]
    mock_delay.assert_called_once_with(str(campaign.id), "instant_npc")


async def test_draw_non_prefetchable_tool_is_404(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/description/draw"
    )
    assert resp.status_code == 404


async def test_draw_is_gm_only(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/workbench/instant_npc/draw"
    )
    assert resp.status_code == 403


# ── instant_npc: prefetch trigger ──────────────────────────────────────────────


@patch("app.tasks.planning_tasks.prefetch_workbench_pool.delay")
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_prefetch_trigger_queues_task(
    mock_llm_config,
    mock_delay,
    gm_client: AsyncClient,
    campaign: Campaign,
):
    mock_llm_config.return_value = _LLM_CFG
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/instant_npc/prefetch"
    )
    assert resp.status_code == 202
    mock_delay.assert_called_once_with(str(campaign.id), "instant_npc")


async def test_prefetch_non_prefetchable_tool_is_404(
    gm_client: AsyncClient, campaign: Campaign
):
    # npc_voice is a normal (non-prefetchable) tool — no pool to warm.
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/npc_voice/prefetch"
    )
    assert resp.status_code == 404


# ── npc_voice: cue generation ──────────────────────────────────────────────────


async def _make_npc(db: AsyncSession, campaign: Campaign) -> LoreEntry:
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Old Marta",
        body="A gruff harbour fishmonger who knows everyone's business.",
        pronouns="she/her",
    )
    db.add(entry)
    await db.flush()
    return entry


@patch(
    "app.services.generation_service.generate_structured_text", new_callable=AsyncMock
)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_npc_voice_returns_cues_and_persists(
    mock_llm_config,
    mock_generate,
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
):
    mock_llm_config.return_value = _LLM_CFG
    mock_generate.return_value = _CUES
    entry = await _make_npc(db, campaign)

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/npc_voice/generate",
        json={"entry_id": str(entry.id)},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ready"
    assert body["output"]["cues"] == [
        "Speaks in clipped sentences.",
        "Taps the table twice when lying.",
    ]

    rows = await results_svc.list_results(db, campaign.id, tool_id="npc_voice")
    assert len(rows) == 1


async def test_npc_voice_requires_entry_id(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/npc_voice/generate",
        json={},
    )
    assert resp.status_code == 422


# ── Parser tolerance ───────────────────────────────────────────────────────────


def test_parse_instant_npc_output_is_tolerant():
    assert gen_svc._parse_instant_npc_output("garbage") == {"npcs": []}
    partial = json.dumps({"npcs": [{"name": "Vey"}, {"pronouns": "they/them"}, "x"]})
    out = gen_svc._parse_instant_npc_output(partial)
    # The nameless entries and the bare string are dropped; the named one is
    # normalised to all six fields.
    assert len(out["npcs"]) == 1
    assert out["npcs"][0]["name"] == "Vey"
    assert set(out["npcs"][0]) == {
        "name",
        "pronouns",
        "occupation",
        "want",
        "secret",
        "voice_cue",
    }


def test_parse_npc_voice_output_is_tolerant():
    assert gen_svc._parse_npc_voice_output("not json") == {"cues": []}
    out = gen_svc._parse_npc_voice_output(
        json.dumps({"cues": ["a", "", {"text": "b"}]})
    )
    assert out == {"cues": ["a", "b"]}
