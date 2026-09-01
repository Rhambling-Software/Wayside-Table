"""Tests for the generalized GM Workbench generation endpoint + registry (#136).

Covers the campaign-scoped, GM-only ``POST …/workbench/{tool_id}/generate``
endpoint: the migrated sync ``names`` tool (identical output, a persisted
``ready`` GenerationResult visible via history), the GM-only boundary, and the
404 / 422 guards. The async dispatch is exercised through
``reminder_tasks.run_workbench_generation_core`` against a stub async tool
(``pending → ready`` and ``pending → failed``). A final check confirms the
legacy session-scoped name endpoint still works via the registry and that the
new campaign-scoped endpoint needs no session for a custom prompt.

The LLM is mocked at the ``audio_service.generate_name_options`` seam for the
names tool (its runner delegates there to stay byte-identical to the
pre-Workbench generator) and via a stub tool's runner for the generic path.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.services import generation_result_service as results_svc
from app.services import generation_service as gen_svc

_LLM_CFG = SimpleNamespace(
    endpoint_url="https://api.openai.com/v1/chat/completions",
    api_key="test-key",
    model="gpt-4o-mini",
    context_tokens=128_000,
    provider="",
)

_NAMES = [
    {"name": "Blackwake", "description": "A drowned smuggler's cove."},
    {"name": "Saltreach", "description": ""},
    {"name": "Harrow Bay", "description": ""},
]


# ── Sync names tool: happy path + persistence ──────────────────────────────────


@patch("app.services.audio_service.generate_name_options", new_callable=AsyncMock)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_names_sync_returns_ready_result_and_writes_history(
    mock_llm_config,
    mock_generate,
    gm_client: AsyncClient,
    campaign: Campaign,
):
    mock_llm_config.return_value = _LLM_CFG
    mock_generate.return_value = _NAMES

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/names/generate",
        json={"category": "settlement", "prompt": "smuggler cove", "count": 3},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["tool_id"] == "names"
    assert body["status"] == "ready"
    assert body["error"] is None
    assert body["output"] == {"options": _NAMES}
    assert body["params"] == {
        "category": "settlement",
        "prompt": "smuggler cove",
        "count": 3,
    }

    # The run is persisted and visible through the history surface (#138).
    history = (
        await gm_client.get(f"/api/campaigns/{campaign.id}/workbench/history")
    ).json()
    assert len(history) == 1
    assert history[0]["id"] == body["id"]
    assert history[0]["status"] == "ready"
    assert history[0]["output"] == {"options": _NAMES}


@patch("app.services.audio_service.generate_name_options", new_callable=AsyncMock)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_names_custom_prompt_needs_no_session(
    mock_llm_config,
    mock_generate,
    gm_client: AsyncClient,
    campaign: Campaign,
):
    """The new campaign-scoped endpoint accepts a custom prompt with no session
    link — the pre-Workbench custom-prompt path required a session."""
    mock_llm_config.return_value = _LLM_CFG
    mock_generate.return_value = _NAMES

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/names/generate",
        json={"category": "npc", "prompt": "a grizzled dwarven smith", "count": 3},
    )
    assert resp.status_code == 200
    assert resp.json()["session_id"] is None
    assert resp.json()["status"] == "ready"


@patch("app.services.audio_service.generate_name_options", new_callable=AsyncMock)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_names_sync_records_failed_result_on_error(
    mock_llm_config,
    mock_generate,
    gm_client: AsyncClient,
    campaign: Campaign,
):
    """A sync tool that raises is recorded as a ``failed`` result, not a 5xx."""
    mock_llm_config.return_value = _LLM_CFG
    mock_generate.side_effect = RuntimeError(
        "LLM returned too few usable name options."
    )

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/names/generate",
        json={"category": "npc", "count": 3},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "failed"
    assert "too few" in body["error"]
    assert body["output"] is None


# ── Access boundary + guards ───────────────────────────────────────────────────


async def test_generate_is_gm_only(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    """A player member (not GM) is forbidden from the generate endpoint."""
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/workbench/names/generate",
        json={"category": "npc", "count": 3},
    )
    assert resp.status_code == 403


async def test_unknown_tool_is_404(gm_client: AsyncClient, campaign: Campaign):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/does-not-exist/generate",
        json={"category": "npc"},
    )
    assert resp.status_code == 404


async def test_invalid_params_is_422(gm_client: AsyncClient, campaign: Campaign):
    # count below the allowed floor (ge=3) fails the tool's input_model.
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/names/generate",
        json={"category": "npc", "count": 1},
    )
    assert resp.status_code == 422

    # Missing the required `category` is likewise a 422.
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/names/generate",
        json={},
    )
    assert resp.status_code == 422


# ── Async dispatch via a stub tool (generic path) ──────────────────────────────


@pytest_asyncio.fixture
def stub_async_tools():
    """Register two async (sync_allowed=False) stub tools for the run test.

    One resolves to a fixed output; the other raises. Removed on teardown so the
    global registry is not polluted across tests.
    """
    from pydantic import BaseModel

    class _StubParams(BaseModel):
        pass

    async def _ready_runner(db, campaign, params, llm_cfg):
        return gen_svc.ToolResult(output={"stub": "ok"}, token_usage={"total": 7})

    async def _fail_runner(db, campaign, params, llm_cfg):
        raise RuntimeError("stub boom")

    gen_svc.GENERATOR_TOOLS["stub_ready"] = gen_svc.ToolDef(
        tool_id="stub_ready",
        input_model=_StubParams,
        system_prompt="stub",
        runner=_ready_runner,
        sync_allowed=False,
    )
    gen_svc.GENERATOR_TOOLS["stub_fail"] = gen_svc.ToolDef(
        tool_id="stub_fail",
        input_model=_StubParams,
        system_prompt="stub",
        runner=_fail_runner,
        sync_allowed=False,
    )
    try:
        yield
    finally:
        gen_svc.GENERATOR_TOOLS.pop("stub_ready", None)
        gen_svc.GENERATOR_TOOLS.pop("stub_fail", None)


@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_async_core_pending_to_ready(
    mock_llm_config,
    db: AsyncSession,
    campaign: Campaign,
    stub_async_tools,
):
    from app.tasks.reminder_tasks import run_workbench_generation_core

    mock_llm_config.return_value = _LLM_CFG
    row = await results_svc.create_result(
        db, campaign_id=campaign.id, tool_id="stub_ready", params={}
    )
    assert row.status == "pending"

    await run_workbench_generation_core(db, row.id)

    refreshed = await results_svc.get_result(db, row.id)
    assert refreshed.status == "ready"
    assert refreshed.output == {"stub": "ok"}
    assert refreshed.token_usage == {"total": 7}
    assert refreshed.error is None


@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_async_core_pending_to_failed(
    mock_llm_config,
    db: AsyncSession,
    campaign: Campaign,
    stub_async_tools,
):
    from app.tasks.reminder_tasks import run_workbench_generation_core

    mock_llm_config.return_value = _LLM_CFG
    row = await results_svc.create_result(
        db, campaign_id=campaign.id, tool_id="stub_fail", params={}
    )

    await run_workbench_generation_core(db, row.id)

    refreshed = await results_svc.get_result(db, row.id)
    assert refreshed.status == "failed"
    assert "stub boom" in refreshed.error
    assert refreshed.output is None


async def test_async_core_unknown_tool_marks_failed(
    db: AsyncSession, campaign: Campaign
):
    """A row whose tool_id is no longer registered fails cleanly, not crashes."""
    from app.tasks.reminder_tasks import run_workbench_generation_core

    row = await results_svc.create_result(
        db, campaign_id=campaign.id, tool_id="ghost_tool", params={}
    )
    await run_workbench_generation_core(db, row.id)

    refreshed = await results_svc.get_result(db, row.id)
    assert refreshed.status == "failed"
    assert "Unknown workbench tool" in refreshed.error


# ── Legacy session-scoped endpoint still works via the registry ────────────────


@patch("app.services.audio_service.generate_name_options", new_callable=AsyncMock)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_legacy_session_name_endpoint_routes_through_registry(
    mock_llm_config,
    mock_generate,
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user,
):
    from datetime import datetime, timedelta, timezone

    from app.models.session import SchedulingMode, Session, SessionStatus

    mock_llm_config.return_value = _LLM_CFG
    mock_generate.return_value = _NAMES

    session = Session(
        campaign_id=campaign.id,
        title="Legacy Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=1),
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()

    resp = await gm_client.post(
        f"/api/sessions/{session.id}/name-options/generate",
        json={"category": "npc", "prompt": "smuggler cove", "count": 3},
    )
    assert resp.status_code == 200
    names = [opt["name"] for opt in resp.json()["options"]]
    assert names == [opt["name"] for opt in _NAMES]
    # The legacy endpoint does not write a workbench history row.
    assert mock_generate.await_count == 1
