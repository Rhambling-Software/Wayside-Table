"""Tests for the GM Workbench story-arc suggester generator (#236).

An async (``sync_allowed=False``) Workbench tool that reads the campaign's
recent session summaries, existing named arcs, open quests, and wiki, then
proposes candidate story arcs. Covers:

* the async generation core (``run_workbench_generation_core``) turning a
  ``pending`` row into a ``ready`` list of arcs, and that the seeded arc and
  quest are folded into the prompt (campaign grounding);
* the endpoint enqueuing the Celery task and returning a ``pending`` row;
* GM-only + the 422 guard when ``count`` is out of range;
* tolerant parsing of a malformed model reply.

The LLM is mocked at the ``generation_service.generate_structured_text`` seam
(the transport the generic async path calls).
"""

import json
from unittest.mock import AsyncMock, patch

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.campaign_arc import ArcStatus, CampaignArc
from app.models.lore_entry import LoreEntry, LoreType
from app.models.plot_thread import QuestStatus
from app.models.quest import QuestDetails
from app.models.session import SchedulingMode, Session, SessionStatus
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

_ARCS = json.dumps(
    {
        "arcs": [
            {
                "title": "The Salt Griffin's Ledger",
                "premise": "The smugglers' true backers are exposed.",
                "hooks": ["A ledger surfaces naming a city councilor."],
                "related_threads": ["The stolen tide-charts"],
            },
        ]
    }
)


async def _make_session(
    db: AsyncSession, campaign: Campaign, gm_id, **overrides
) -> Session:
    session = Session(
        campaign_id=campaign.id,
        title="Into the Harbour District",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        created_by=gm_id,
        summary="The party uncovered a smuggling ring at the docks.",
    )
    for key, value in overrides.items():
        setattr(session, key, value)
    db.add(session)
    await db.flush()
    return session


async def _make_arc(db: AsyncSession, campaign: Campaign, **overrides) -> CampaignArc:
    arc = CampaignArc(
        campaign_id=campaign.id,
        title="The Hollow Crown",
        status=ArcStatus.active,
        notes="A usurper schemes to seize the throne.",
    )
    for key, value in overrides.items():
        setattr(arc, key, value)
    db.add(arc)
    await db.flush()
    return arc


async def _make_thread(db: AsyncSession, campaign: Campaign, **overrides) -> LoreEntry:
    """A quest page (lane 8 PR 4) — the old ``PlotThread`` scenery this
    test used before quests became pages."""
    quest = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.quest,
        title="The stolen tide-charts",
        body=":::gm\nStill unaccounted for after the harbour raid.\n:::",
        audience_kind="gm",
    )
    for key, value in overrides.items():
        setattr(quest, key, value)
    db.add(quest)
    await db.flush()
    db.add(QuestDetails(lore_entry_id=quest.id, status=QuestStatus.active))
    await db.flush()
    return quest


# ── Async core: pending → ready + context grounding ────────────────────────────


@patch(
    "app.services.generation_service.generate_structured_text", new_callable=AsyncMock
)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_arc_suggester_core_ready_and_grounds_in_campaign_state(
    mock_llm_config,
    mock_generate,
    db: AsyncSession,
    campaign: Campaign,
    gm_user,
):
    from app.tasks.reminder_tasks import run_workbench_generation_core

    mock_llm_config.return_value = _LLM_CFG
    mock_generate.return_value = _ARCS

    await _make_session(db, campaign, gm_user.id)
    await _make_arc(db, campaign)
    await _make_thread(db, campaign)

    row = await results_svc.create_result(
        db,
        campaign_id=campaign.id,
        tool_id="arc_suggester",
        params={"count": 3},
    )
    assert row.status == "pending"

    await run_workbench_generation_core(db, row.id)

    refreshed = await results_svc.get_result(db, row.id)
    assert refreshed.status == "ready"
    out = refreshed.output
    assert out["arcs"]
    assert out["arcs"][0]["title"] == "The Salt Griffin's Ledger"
    assert out["arcs"][0]["hooks"]
    assert out["arcs"][0]["related_threads"]

    # The existing arc and open thread must be folded into the user prompt.
    user_prompt = mock_generate.call_args.args[0]
    assert "The Hollow Crown" in user_prompt
    assert "The stolen tide-charts" in user_prompt
    assert "smuggling ring" in user_prompt


# ── Endpoint: async dispatch returns pending + enqueues the task ────────────────


@patch("app.tasks.reminder_tasks.run_workbench_generation.delay")
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_arc_suggester_endpoint_returns_pending_and_enqueues(
    mock_llm_config,
    mock_delay,
    gm_client: AsyncClient,
    campaign: Campaign,
):
    mock_llm_config.return_value = _LLM_CFG

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/arc_suggester/generate",
        json={"count": 3},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "pending"
    assert body["tool_id"] == "arc_suggester"
    mock_delay.assert_called_once_with(body["id"])


async def test_arc_suggester_rejects_bad_count(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/arc_suggester/generate",
        json={"count": 0},
    )
    assert resp.status_code == 422


async def test_arc_suggester_is_gm_only(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
):
    # player_client only — requesting gm_client alongside would collide on the
    # shared get_current_user override and give a false pass.
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/workbench/arc_suggester/generate",
        json={"count": 3},
    )
    assert resp.status_code == 403


# ── Parser tolerance ───────────────────────────────────────────────────────────


def test_parse_arc_suggester_output_is_tolerant():
    # Garbage in never raises; degrades to an empty list.
    out = gen_svc._parse_arc_suggester_output("this is not json at all")
    assert out == {"arcs": []}

    partial = json.dumps(
        {
            "arcs": [
                {"title": "Bare Title"},
                {"title": "Full Arc", "premise": "A premise.", "hooks": ["one"]},
                {"premise": "No title, dropped."},
                "not a dict",
            ]
        }
    )
    out2 = gen_svc._parse_arc_suggester_output(partial)
    assert out2["arcs"] == [
        {"title": "Bare Title", "premise": "", "hooks": [], "related_threads": []},
        {
            "title": "Full Arc",
            "premise": "A premise.",
            "hooks": ["one"],
            "related_threads": [],
        },
    ]
