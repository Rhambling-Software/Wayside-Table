"""Tests for the recurring-series title generator (#191): series_titles.

Covers the ``series_titles`` workbench tool: grounding suggestions in the
previous summarised occurrence of the same series, the graceful
no-previous-summary path, the 422 / GM-only guards, and tolerant parsing.

The LLM is mocked at the ``generation_service.generate_structured_text`` seam.
"""

import json
import uuid
from datetime import date, time
from unittest.mock import AsyncMock, patch

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_series import SeriesCadence, SessionSeries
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

_SUGGESTIONS = json.dumps(
    {
        "suggestions": [
            {
                "title": "The Drowned Bell",
                "description": "The party follows the tolling into the flooded undercroft.",
            },
            {"title": "Salt & Secrets", "description": "Marta's debt comes due."},
        ]
    }
)


async def _make_series(db: AsyncSession, campaign: Campaign) -> SessionSeries:
    series = SessionSeries(
        campaign_id=campaign.id,
        cadence=SeriesCadence.weekly,
        weekday=2,
        time_of_day=time(19, 0),
        start_date=date(2026, 1, 1),
        default_duration_minutes=180,
        title_template="Weekly Game",
    )
    db.add(series)
    await db.flush()
    return series


async def _make_occurrence(
    db: AsyncSession, campaign, series, occ_date, created_by, *, summary=None
) -> Session:
    s = Session(
        campaign_id=campaign.id,
        series_id=series.id,
        series_occurrence_date=occ_date,
        title="Weekly Game",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        created_by=created_by,
        summary=summary,
    )
    db.add(s)
    await db.flush()
    return s


@patch(
    "app.services.generation_service.generate_structured_text", new_callable=AsyncMock
)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_series_titles_grounds_in_previous_summary(
    mock_cfg,
    mock_gen,
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user,
):
    mock_cfg.return_value = _LLM_CFG
    mock_gen.return_value = _SUGGESTIONS
    series = await _make_series(db, campaign)
    await _make_occurrence(
        db,
        campaign,
        series,
        date(2026, 1, 7),
        gm_user.id,
        summary="The party fled the burning docks, the harbour bell still tolling.",
    )
    upcoming = await _make_occurrence(
        db, campaign, series, date(2026, 1, 14), gm_user.id
    )

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/series_titles/generate",
        json={"session_id": str(upcoming.id)},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ready"
    titles = [s["title"] for s in body["output"]["suggestions"]]
    assert "The Drowned Bell" in titles
    # The previous occurrence's summary must be folded into the prompt.
    assert "harbour bell still tolling" in mock_gen.call_args.args[0]

    rows = await results_svc.list_results(db, campaign.id, tool_id="series_titles")
    assert len(rows) == 1


@patch(
    "app.services.generation_service.generate_structured_text", new_callable=AsyncMock
)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_series_titles_no_previous_summary_still_ok(
    mock_cfg,
    mock_gen,
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user,
):
    mock_cfg.return_value = _LLM_CFG
    mock_gen.return_value = _SUGGESTIONS
    series = await _make_series(db, campaign)
    upcoming = await _make_occurrence(
        db, campaign, series, date(2026, 1, 14), gm_user.id
    )

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/series_titles/generate",
        json={"session_id": str(upcoming.id)},
    )
    # No prior summarised occurrence — still returns suggestions, no error, and
    # the prompt carries no "Previous session" block.
    assert resp.status_code == 200
    assert resp.json()["status"] == "ready"
    assert "Previous session" not in mock_gen.call_args.args[0]


async def test_series_titles_requires_session_id(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/workbench/series_titles/generate",
        json={},
    )
    assert resp.status_code == 422


async def test_series_titles_is_gm_only(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/workbench/series_titles/generate",
        json={"session_id": str(uuid.uuid4())},
    )
    assert resp.status_code == 403


def test_parse_series_titles_output_is_tolerant():
    assert gen_svc._parse_series_titles_output("nope") == {"suggestions": []}
    out = gen_svc._parse_series_titles_output(
        json.dumps(
            {
                "suggestions": [
                    {"title": "A", "description": "d"},
                    {"description": "no title — dropped"},
                    "Bare",
                ]
            }
        )
    )
    assert out == {
        "suggestions": [
            {"title": "A", "description": "d"},
            {"title": "Bare", "description": ""},
        ]
    }
