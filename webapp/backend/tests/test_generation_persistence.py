"""Every inline Workbench tool run is recorded (#288).

`generation_service` is the well-factored part of the LLM layer — one registry,
one executor, one persistence layer the Workbench polls. But two endpoints
called `run_tool` directly and never persisted anything: the campaign name-cache
and the legacy session-scoped name generator. Both spent real tokens and kept
the output only in Redis (or not at all), so those generations were invisible to
Workbench history and their token usage went uncounted.

The property under test is "an inline tool run always leaves a row" — history
and token accounting are only trustworthy if there is no way to run a tool
without recording it.
"""

import json
from unittest.mock import AsyncMock, patch

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.generation_result import (
    GENERATION_STATUS_FAILED,
    GENERATION_STATUS_READY,
    GenerationResult,
)
from app.models.session import Session
from app.providers.llm import LLMConfig

_LLM_CFG = LLMConfig(
    endpoint_url="https://api.openai.com/v1/chat/completions",
    api_key="test-key",
    model="gpt-4o-mini",
    context_tokens=128_000,
    provider="",
)


async def _rows(db: AsyncSession, campaign: Campaign) -> list[GenerationResult]:
    result = await db.execute(
        select(GenerationResult).where(GenerationResult.campaign_id == campaign.id)
    )
    return list(result.scalars().all())


# ── names runs (#1257): drawn, not generated ─────────────────────────────────


async def test_session_name_options_records_a_run(
    gm_client: AsyncClient,
    campaign: Campaign,
    vote_session: Session,
    db: AsyncSession,
):
    with patch(
        "app.services.settings_service.get_llm_config",
        new=AsyncMock(return_value=None),
    ):
        resp = await gm_client.post(
            f"/api/sessions/{vote_session.id}/name-options/generate",
            json={"kind": "settlement", "style": "village", "count": 6},
        )

    assert resp.status_code == 200
    assert len(resp.json()["options"]) == 6

    rows = await _rows(db, campaign)
    assert len(rows) == 1
    assert rows[0].tool_id == "names"
    assert rows[0].status == GENERATION_STATUS_READY
    assert rows[0].token_usage is None, "no model, so no tokens"
    assert rows[0].session_id == vote_session.id, "attributed to the session"
    assert rows[0].created_by is not None


async def test_the_ready_made_names_routes_are_gone(
    gm_client: AsyncClient, campaign: Campaign
):
    for method, path in (
        ("post", f"/api/campaigns/{campaign.id}/planning/names/settlement"),
        ("get", f"/api/campaigns/{campaign.id}/planning/names/settlement"),
        ("post", f"/api/campaigns/{campaign.id}/planning/prefetch-names"),
    ):
        resp = await getattr(gm_client, method)(path)
        assert resp.status_code in (404, 405), path


# ── no remaining bypasses ────────────────────────────────────────────────────


def test_no_endpoint_calls_run_tool_without_recording():
    """A future endpoint that calls run_tool directly would silently reopen the
    hole this closed, so the routers are checked for direct calls."""
    import pathlib

    routers = pathlib.Path(__file__).resolve().parents[1] / "app" / "routers"
    offenders = []
    for path in routers.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "generation_service.run_tool(" in text:
            offenders.append(path.name)

    assert offenders == [], (
        f"{offenders} call run_tool directly; use "
        "generation_result_service.run_and_record so the run is recorded"
    )
