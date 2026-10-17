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
# The `names` tool has a custom runner that delegates to
# audio_service.generate_name_options, so that — not generate_structured_text —
# is the seam to mock. It returns the option list directly.
_NAME_OPTIONS = [{"name": "Blackwake", "description": "A smuggler's cove."}]
_NAMES_SEAM = "app.services.audio_service.generate_name_options"


class _NoRedis:
    """No cached value, and record what gets cached afterwards."""

    def __init__(self):
        self.sets = []

    async def get(self, key):
        return None

    async def set(self, key, value, ex=None):
        self.sets.append((key, value, ex))

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


async def _rows(db: AsyncSession, campaign: Campaign) -> list[GenerationResult]:
    result = await db.execute(
        select(GenerationResult).where(GenerationResult.campaign_id == campaign.id)
    )
    return list(result.scalars().all())


# ── campaign name cache ──────────────────────────────────────────────────────


async def test_name_cache_miss_records_a_generation(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    redis = _NoRedis()
    with (
        patch("redis.asyncio.from_url", return_value=redis),
        patch(
            "app.services.settings_service.get_llm_config",
            new=AsyncMock(return_value=_LLM_CFG),
        ),
        patch(_NAMES_SEAM, new=AsyncMock(return_value=_NAME_OPTIONS)),
    ):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/planning/names/settlement"
        )

    assert resp.status_code == 200
    assert resp.json()["cached"] is False
    assert resp.json()["options"][0]["name"] == "Blackwake"

    rows = await _rows(db, campaign)
    assert len(rows) == 1, "a cache miss must leave a generation_results row"
    assert rows[0].tool_id == "names"
    assert rows[0].status == GENERATION_STATUS_READY
    assert rows[0].output["options"][0]["name"] == "Blackwake"
    assert rows[0].created_by is not None, "attributed to the GM who triggered it"

    assert redis.sets, "the Redis cache is still populated"


async def test_name_cache_hit_runs_no_tool_but_leaves_a_run(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    """The cache still short-circuits — a hit runs no tool and spends nothing.

    It used to record nothing, either. Since lane 6 (#693) it leaves a ready
    ``names`` row holding the set it served, with no token usage, so the set
    can be inserted into a sheet, pinned, and found in History."""

    class _Cached(_NoRedis):
        async def get(self, key):
            return json.dumps([{"name": "Cached Name", "description": ""}])

    with patch("redis.asyncio.from_url", return_value=_Cached()):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/planning/names/settlement"
        )

    assert resp.status_code == 200
    assert resp.json()["cached"] is True
    (row,) = await _rows(db, campaign)
    assert row.tool_id == "names"
    assert row.status == GENERATION_STATUS_READY
    assert row.output["options"][0]["name"] == "Cached Name"
    assert row.token_usage is None


async def test_name_cache_failure_records_a_failed_row(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    """A failed generation is still history — and still spent tokens trying."""
    with (
        patch("redis.asyncio.from_url", return_value=_NoRedis()),
        patch(
            "app.services.settings_service.get_llm_config",
            new=AsyncMock(return_value=_LLM_CFG),
        ),
        patch(
            _NAMES_SEAM, new=AsyncMock(side_effect=RuntimeError("endpoint exploded"))
        ),
    ):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/planning/names/settlement"
        )

    assert resp.status_code == 503
    rows = await _rows(db, campaign)
    assert len(rows) == 1
    assert rows[0].status == GENERATION_STATUS_FAILED
    assert rows[0].error


# ── legacy session-scoped name generator ─────────────────────────────────────


async def test_session_name_options_records_a_generation(
    gm_client: AsyncClient,
    campaign: Campaign,
    vote_session: Session,
    db: AsyncSession,
):
    with (
        patch(
            "app.services.settings_service.get_llm_config",
            new=AsyncMock(return_value=_LLM_CFG),
        ),
        patch(_NAMES_SEAM, new=AsyncMock(return_value=_NAME_OPTIONS)),
    ):
        resp = await gm_client.post(
            f"/api/sessions/{vote_session.id}/name-options/generate",
            json={"category": "settlement", "prompt": "a smuggler cove", "count": 6},
        )

    assert resp.status_code == 200
    assert resp.json()["options"][0]["name"] == "Blackwake"

    rows = await _rows(db, campaign)
    assert len(rows) == 1
    assert rows[0].tool_id == "names"
    assert rows[0].status == GENERATION_STATUS_READY
    assert rows[0].session_id == vote_session.id, "attributed to the session"


async def test_session_name_options_failure_records_a_failed_row(
    gm_client: AsyncClient,
    campaign: Campaign,
    vote_session: Session,
    db: AsyncSession,
):
    with (
        patch(
            "app.services.settings_service.get_llm_config",
            new=AsyncMock(return_value=_LLM_CFG),
        ),
        patch(
            _NAMES_SEAM, new=AsyncMock(side_effect=RuntimeError("endpoint exploded"))
        ),
    ):
        resp = await gm_client.post(
            f"/api/sessions/{vote_session.id}/name-options/generate",
            json={"category": "settlement", "prompt": None, "count": 6},
        )

    assert resp.status_code == 503
    rows = await _rows(db, campaign)
    assert len(rows) == 1
    assert rows[0].status == GENERATION_STATUS_FAILED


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
