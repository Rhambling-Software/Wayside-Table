"""Tests for the GM Workbench session prep sheet generator (#158).

The first async (``sync_allowed=False``) Workbench tool. Covers:

* the async generation core (``run_workbench_generation_core``) turning a
  ``pending`` row into a ``ready`` structured prep sheet, and that the target
  session's beat notes are folded into the prompt (campaign grounding);
* the endpoint enqueuing the Celery task and returning a ``pending`` row;
* GM-only + the 422 guard when ``session_id`` is missing;
* the single-result polling endpoint (200 + 404);
* tolerant parsing of a malformed model reply.

The LLM is mocked at the ``generation_service.generate_structured_text`` seam
(the transport the generic async path calls).
"""

import json
import uuid
from unittest.mock import AsyncMock, patch

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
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

_PREP = json.dumps(
    {
        "strong_start": "The harbour bell tolls thirteen times as you dock.",
        "scenes": [
            "A press-gang blocks the pier.",
            "The harbourmaster is missing.",
            "A drowned sailor washes up clutching a sealed letter.",
        ],
        "secrets_and_clues": ["The letter bears the Salt Griffin's seal."],
        "npcs": [
            {"name": "Old Marta", "note": "Knows who cut the harbour chain."},
        ],
        "loose_ends": ["The stolen tide-charts are still unaccounted for."],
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
        beat_notes="The party plans to confront the smugglers at the docks.",
    )
    for key, value in overrides.items():
        setattr(session, key, value)
    db.add(session)
    await db.flush()
    return session


# ── Async core: pending → ready + context grounding ────────────────────────────


@patch(
    "app.services.generation_service.generate_structured_text", new_callable=AsyncMock
)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_session_prep_core_ready_and_grounds_in_beat_notes(
    mock_llm_config,
    mock_generate,
    db: AsyncSession,
    campaign: Campaign,
    gm_user,
):
    from app.tasks.reminder_tasks import run_workbench_generation_core

    mock_llm_config.return_value = _LLM_CFG
    mock_generate.return_value = _PREP

    session = await _make_session(db, campaign, gm_user.id)
    row = await results_svc.create_result(
        db,
        campaign_id=campaign.id,
        tool_id="session_prep",
        params={"session_id": str(session.id)},
    )
    assert row.status == "pending"

    await run_workbench_generation_core(db, row.id)

    refreshed = await results_svc.get_result(db, row.id)
    assert refreshed.status == "ready"
    out = refreshed.output
    assert out["strong_start"].startswith("The harbour bell")
    assert len(out["scenes"]) == 3
    assert out["npcs"][0]["name"] == "Old Marta"
    assert out["loose_ends"]

    # The upcoming session's beat notes must be folded into the user prompt.
    user_prompt = mock_generate.call_args.args[0]
    assert "confront the smugglers at the docks" in user_prompt


# ── The prompt itself (#305) ───────────────────────────────────────────────────
#
# A mocked `generate_structured_text` returns whatever it is told to, so it can
# never catch a prompt that asks for the wrong thing — and asking for the wrong
# thing was the entire bug: with beat notes almost always empty (#302/#303),
# recent session summaries were the only real content in this prompt and the
# sheet came back as a recap of them. The prompt text is therefore what these
# tests assert on.


@patch(
    "app.services.generation_service.generate_structured_text", new_callable=AsyncMock
)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_the_prompt_says_what_the_recent_summaries_are_for(
    mock_llm_config,
    mock_generate,
    db: AsyncSession,
    campaign: Campaign,
    gm_user,
):
    from app.tasks.reminder_tasks import run_workbench_generation_core

    mock_llm_config.return_value = _LLM_CFG
    mock_generate.return_value = _PREP

    session = await _make_session(db, campaign, gm_user.id)
    row = await results_svc.create_result(
        db,
        campaign_id=campaign.id,
        tool_id="session_prep",
        params={"session_id": str(session.id)},
    )
    await run_workbench_generation_core(db, row.id)

    system_prompt = mock_generate.call_args.kwargs["system_prompt"]
    assert gen_svc.SESSION_PREP_FRAMING in system_prompt
    # The three sections that must look forwards, and the one that may not.
    assert "new situations, not recaps" in system_prompt
    assert "have NOT already" in system_prompt
    assert "the one backward-looking" in system_prompt

    user_prompt = mock_generate.call_args.args[0]
    assert "not a recap of what already happened" in user_prompt


@patch(
    "app.services.generation_service.generate_structured_text", new_callable=AsyncMock
)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_the_gms_steer_reaches_the_prompt_as_its_own_block(
    mock_llm_config,
    mock_generate,
    db: AsyncSession,
    campaign: Campaign,
    gm_user,
):
    from app.tasks.reminder_tasks import run_workbench_generation_core

    mock_llm_config.return_value = _LLM_CFG
    mock_generate.return_value = _PREP

    session = await _make_session(db, campaign, gm_user.id)
    row = await results_svc.create_result(
        db,
        campaign_id=campaign.id,
        tool_id="session_prep",
        params={
            "session_id": str(session.id),
            "direction": "I want them to finally meet the Duchess.",
        },
    )
    await run_workbench_generation_core(db, row.id)

    user_prompt = mock_generate.call_args.args[0]
    assert "What the GM wants from this session" in user_prompt
    assert "finally meet the Duchess" in user_prompt
    # Last block before the closing instruction: a steer buried behind the wiki
    # dump is a steer the model has already forgotten by the time it answers.
    assert user_prompt.index("finally meet the Duchess") > user_prompt.index(
        "confront the smugglers at the docks"
    )


@patch(
    "app.services.generation_service.generate_structured_text", new_callable=AsyncMock
)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_no_steer_means_no_empty_block(
    mock_llm_config,
    mock_generate,
    db: AsyncSession,
    campaign: Campaign,
    gm_user,
):
    from app.tasks.reminder_tasks import run_workbench_generation_core

    mock_llm_config.return_value = _LLM_CFG
    mock_generate.return_value = _PREP

    session = await _make_session(db, campaign, gm_user.id)
    row = await results_svc.create_result(
        db,
        campaign_id=campaign.id,
        tool_id="session_prep",
        params={"session_id": str(session.id), "direction": None},
    )
    await run_workbench_generation_core(db, row.id)

    assert "What the GM wants from this session" not in mock_generate.call_args.args[0]


async def test_the_steer_is_accepted_and_normalised_by_the_endpoint(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user
):
    """Whitespace-only is not a steer, and must not become an empty block."""
    with (
        patch("app.tasks.reminder_tasks.run_workbench_generation.delay"),
        patch(
            "app.services.settings_service.get_llm_config", new_callable=AsyncMock
        ) as cfg,
    ):
        cfg.return_value = _LLM_CFG
        session = await _make_session(db, campaign, gm_user.id)

        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/workbench/session_prep/generate",
            json={"session_id": str(session.id), "direction": "   "},
        )

    assert resp.status_code == 200, resp.text
    assert resp.json()["params"]["direction"] is None


# ── Endpoint: async dispatch returns pending + enqueues the task ────────────────


@patch("app.tasks.reminder_tasks.run_workbench_generation.delay")
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_session_prep_endpoint_returns_pending_and_enqueues(
    mock_llm_config,
    mock_delay,
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user,
):
    mock_llm_config.return_value = _LLM_CFG
    session = await _make_session(db, campaign, gm_user.id)

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/session_prep/generate",
        json={"session_id": str(session.id)},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "pending"
    assert body["tool_id"] == "session_prep"
    mock_delay.assert_called_once_with(body["id"])


async def test_session_prep_requires_session_id(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/session_prep/generate",
        json={},
    )
    assert resp.status_code == 422


async def test_session_prep_is_gm_only(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    db: AsyncSession,
):
    # player_client only — requesting gm_client alongside would collide on the
    # shared get_current_user override and give a false pass.
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/workbench/session_prep/generate",
        json={"session_id": str(uuid.uuid4())},
    )
    assert resp.status_code == 403


# ── Single-result polling endpoint ─────────────────────────────────────────────


async def test_get_workbench_result_missing_is_404(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.get(
        f"/api/campaigns/{campaign.id}/workbench/history/{uuid.uuid4()}"
    )
    assert resp.status_code == 404


async def test_get_workbench_result_ok(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    row = await results_svc.create_result(
        db,
        campaign_id=campaign.id,
        tool_id="session_prep",
        params={"session_id": str(uuid.uuid4())},
    )
    resp = await gm_client.get(
        f"/api/campaigns/{campaign.id}/workbench/history/{row.id}"
    )
    assert resp.status_code == 200
    assert resp.json()["id"] == str(row.id)
    assert resp.json()["status"] == "pending"


# ── Parser tolerance ───────────────────────────────────────────────────────────


def test_parse_session_prep_output_is_tolerant():
    # Garbage in never raises; every section is present and well-typed.
    out = gen_svc._parse_session_prep_output("this is not json at all")
    assert out == {
        "strong_start": "",
        "scenes": [],
        "secrets_and_clues": [],
        "npcs": [],
        "loose_ends": [],
    }

    partial = json.dumps(
        {
            "strong_start": "A cold open.",
            "scenes": ["one", {"description": "two"}, ""],
            "npcs": ["Bare Name", {"name": "Marta", "role": "informant"}],
        }
    )
    out2 = gen_svc._parse_session_prep_output(partial)
    assert out2["strong_start"] == "A cold open."
    assert out2["scenes"] == ["one", "two"]
    assert out2["npcs"] == [
        {"name": "Bare Name", "note": ""},
        {"name": "Marta", "note": "informant"},
    ]
    assert out2["secrets_and_clues"] == []
