"""Names and warm Instant NPC draws leave a run (lane 6 PR 2, #732, #693).

Until now two tools could put something in front of a GM without a
``generation_results`` row: a names set served from the cache, and an NPC
drawn from a warm pool. Without a run nothing can be inserted into a sheet,
pinned, or found in History (IS-343). Each now records one, spending no
tokens (``token_usage`` stays empty), and says which in ``result_id``.

Every name here is invented for this file.
"""

import json
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.generation_result import GenerationResult
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User
from app.providers.llm import LLMConfig

_LLM_CFG = LLMConfig(
    endpoint_url="https://api.openai.com/v1/chat/completions",
    api_key="test-key",
    model="gpt-4o-mini",
    context_tokens=128_000,
    provider="",
)
_NPC = {
    "name": "Halvard Crane",
    "pronouns": "he/him",
    "occupation": "factor",
    "want": "The warrant back.",
    "secret": "He forged it.",
    "voice_cue": "Counts under his breath.",
}


class _Cached:
    async def get(self, key):
        return json.dumps([{"name": "Blackwake", "description": "A cove."}])

    async def set(self, key, value, ex=None):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


async def _session(db: AsyncSession, campaign: Campaign, gm_user: User) -> Session:
    session = Session(
        campaign_id=campaign.id,
        title="Sallow Reach",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=7),
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()
    return session


async def _runs(db: AsyncSession, campaign: Campaign) -> list[GenerationResult]:
    rows = await db.scalars(
        select(GenerationResult).where(GenerationResult.campaign_id == campaign.id)
    )
    return list(rows.all())


async def test_cached_names_leave_a_run_for_the_session(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    session = await _session(db, campaign, gm_user)
    with patch("redis.asyncio.from_url", return_value=_Cached()):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/planning/names/settlement",
            params={"session_id": str(session.id)},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["cached"] is True
    (run,) = await _runs(db, campaign)
    assert body["result_id"] == str(run.id)
    assert run.tool_id == "names"
    assert run.status == "ready"
    assert run.session_id == session.id
    assert run.params["category"] == "settlement"
    assert run.output == {"options": [{"name": "Blackwake", "description": "A cove."}]}
    assert run.token_usage is None


async def test_a_session_of_another_campaign_is_refused(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    other = Campaign(name="Hollow & Ash", game_system="D&D 5e", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    elsewhere = await _session(db, other, gm_user)
    with patch("redis.asyncio.from_url", return_value=_Cached()):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/planning/names/settlement",
            params={"session_id": str(elsewhere.id)},
        )
    assert resp.status_code == 404


@patch("app.tasks.planning_tasks.prefetch_workbench_pool.delay")
@patch("app.services.workbench_pool_service.pool_size", new_callable=AsyncMock)
@patch("app.services.workbench_pool_service.draw_from_pool", new_callable=AsyncMock)
async def test_a_warm_draw_leaves_a_one_npc_run(
    mock_draw,
    mock_size,
    mock_delay,
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    mock_draw.return_value = _NPC
    mock_size.return_value = 6
    session = await _session(db, campaign, gm_user)

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/instant_npc/draw",
        params={"session_id": str(session.id)},
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["cached"] is True
    (run,) = await _runs(db, campaign)
    assert body["result_id"] == str(run.id)
    assert run.tool_id == "instant_npc"
    assert run.output == {"npcs": [_NPC]}
    assert run.session_id == session.id
    assert run.token_usage is None


@patch("app.tasks.planning_tasks.prefetch_workbench_pool.delay")
@patch("app.services.workbench_pool_service.fill_pool", new_callable=AsyncMock)
@patch("app.services.workbench_pool_service.draw_from_pool", new_callable=AsyncMock)
async def test_a_cold_draw_leaves_the_batch_and_the_one_it_served(
    mock_draw,
    mock_fill,
    mock_delay,
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
):
    mock_draw.return_value = None
    second = {**_NPC, "name": "Odile Marsh"}
    with (
        patch(
            "app.services.settings_service.get_llm_config",
            new=AsyncMock(return_value=_LLM_CFG),
        ),
        patch(
            "app.services.generation_service.generate_structured_text",
            new=AsyncMock(return_value=json.dumps({"npcs": [_NPC, second]})),
        ),
    ):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/workbench/instant_npc/draw"
        )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    runs = {r.id: r for r in await _runs(db, campaign)}
    served = runs[uuid.UUID(body["result_id"])]
    assert served.output["npcs"] == [body["item"]]
    assert len(runs) == 2  # the batch (with its tokens), and the one served


async def test_the_names_get_is_a_pure_read(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    """#1178: a GET shows the cached set and leaves no run behind."""
    with patch("redis.asyncio.from_url", return_value=_Cached()):
        resp = await gm_client.get(
            f"/api/campaigns/{campaign.id}/planning/names/settlement"
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["cached"] is True
    assert body["result_id"] is None
    assert body["options"][0]["name"] == "Blackwake"
    assert await _runs(db, campaign) == []
