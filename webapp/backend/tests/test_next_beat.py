"""Suggest the next beat (lane 6 PR 2, #732, P5(a)).

One small AI tool, ``next_beat``, run inline through the Workbench's generic
endpoint. It reads what the GM wants from the session, the beats so far, the
end of the last recap, and the open arcs and quests, and proposes **one**
beat with a reason. Nothing is written into Beats: the page adds it only when
the GM presses Add (a sheet save like any other).

Every name here is invented for this file.
"""

import json
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.campaign_arc import ArcStatus, CampaignArc
from app.models.generation_result import GenerationResult
from app.models.lore_entry import LoreEntry, LoreType
from app.models.plot_thread import QuestStatus
from app.models.prep_sheet import PrepSheet
from app.models.quest import QuestDetails
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User
from app.providers.llm import LLMConfig
from app.services.generation_service import GENERATOR_TOOLS

_LLM_CFG = LLMConfig(
    endpoint_url="https://api.openai.com/v1/chat/completions",
    api_key="test-key",
    model="gpt-4o-mini",
    context_tokens=128_000,
    provider="",
)
_ANSWER = {
    "beat": "Pike refuses the crossing until someone pays his old debt.",
    "why": "It turns the ferry into the Duchess's leverage.",
}


@pytest.fixture
def llm():
    with (
        patch(
            "app.services.settings_service.get_llm_config",
            new=AsyncMock(return_value=_LLM_CFG),
        ),
        patch(
            "app.services.generation_service.generate_structured_text",
            new=AsyncMock(return_value=json.dumps(_ANSWER)),
        ) as generate,
    ):
        yield generate


async def _setting(db: AsyncSession, campaign: Campaign, gm_user: User) -> Session:
    now = datetime.now(timezone.utc)
    played = Session(
        campaign_id=campaign.id,
        title="The coast road",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        confirmed_time=now - timedelta(days=7),
        created_by=gm_user.id,
        summary="They left Amberwake at dawn.\n\nAt the ferry, Pike doubled the fare.",
    )
    upcoming = Session(
        campaign_id=campaign.id,
        title="Sallow Reach",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=now + timedelta(days=7),
        created_by=gm_user.id,
        beat_notes="1. The ferry is late.\n2. The Duchess's barge.",
    )
    db.add_all([played, upcoming])
    await db.flush()
    db.add_all(
        [
            PrepSheet(
                campaign_id=campaign.id,
                session_id=upcoming.id,
                want="They finally meet the Duchess.",
                version=1,
            ),
            CampaignArc(
                campaign_id=campaign.id,
                title="The forged warrant",
                status=ArcStatus.active,
            ),
        ]
    )
    quest = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.quest,
        title="Who cut the bridge chain",
        body="",
        audience_kind="gm",
    )
    db.add(quest)
    await db.flush()
    db.add(QuestDetails(lore_entry_id=quest.id, status=QuestStatus.active))
    await db.flush()
    return upcoming


def _url(campaign: Campaign, session: Session) -> str:
    return (
        f"/api/campaigns/{campaign.id}/workbench/next_beat/generate"
        f"?session_id={session.id}"
    )


async def test_it_proposes_one_beat_from_the_sheet(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
    llm,
):
    session = await _setting(db, campaign, gm_user)

    resp = await gm_client.post(
        _url(campaign, session), json={"session_id": str(session.id)}
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ready"
    assert body["output"] == _ANSWER
    assert body["session_id"] == str(session.id)
    prompt = llm.call_args.args[0]
    for read in (
        "They finally meet the Duchess.",
        "The Duchess's barge.",
        "Pike doubled the fare.",
        "The forged warrant",
        "Who cut the bridge chain",
    ):
        assert read in prompt, read
    assert (
        llm.call_args.kwargs["json_schema"]
        == GENERATOR_TOOLS["next_beat"].output_schema
    )
    # Nothing goes into Beats without Add.
    await db.refresh(session)
    assert session.beat_notes == "1. The ferry is late.\n2. The Duchess's barge."


async def test_it_needs_the_session(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User, llm
):
    session = await _setting(db, campaign, gm_user)
    resp = await gm_client.post(_url(campaign, session), json={})
    assert resp.status_code == 422


async def test_a_run_is_left_like_any_tools(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User, llm
):
    session = await _setting(db, campaign, gm_user)
    body = (
        await gm_client.post(
            _url(campaign, session), json={"session_id": str(session.id)}
        )
    ).json()
    run = await db.get(GenerationResult, uuid.UUID(body["id"]))
    assert run.tool_id == "next_beat"


def test_only_one_beat_is_ever_proposed():
    parse = GENERATOR_TOOLS["next_beat"].parse_output
    assert parse(json.dumps(_ANSWER)) == _ANSWER
    # A model that lists several gives the first.
    listed = parse(
        json.dumps({"beats": [{"beat": "First.", "why": "A."}, {"beat": "Second."}]})
    )
    assert listed == {"beat": "First.", "why": "A."}
    assert parse("no json here") == {"beat": "", "why": ""}
