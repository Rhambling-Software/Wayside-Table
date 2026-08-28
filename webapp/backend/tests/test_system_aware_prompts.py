"""Tests for system-aware LLM prompt context (#137).

``game_system_service.resolve_system_prompt_context`` is the single place
that decides what game-system text gets interpolated into LLM prompts: the
linked registry system's ``prompt_hint`` when a campaign is linked to the
registry, or the untouched free-text ``campaign.game_system`` column when it
is not. Free-form (unlinked) campaigns must keep byte-identical prompts —
that's the regression this suite guards.

Covers the helper directly, then each of the three call sites it feeds:
``audio_service.summarise`` (via the session canonical-name refresh route),
``audio_service.generate_name_options`` (including the per-system category
hint override), and ``lore_service.generate_session_lore_proposals``.
"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.user import User
from app.services import audio_service, game_system_service, lore_service

_FAKE_LLM_CFG = SimpleNamespace(
    endpoint_url="http://llm.local", api_key="", model="model", context_tokens=128_000
)


def _fake_llm_config():
    return AsyncMock(return_value=_FAKE_LLM_CFG)


# ── resolve_system_prompt_context (unit) ────────────────────────────────────


async def test_free_form_campaign_returns_raw_game_system_unchanged(
    db: AsyncSession, campaign: Campaign
):
    """Unlinked campaign: EXACTLY today's behaviour — the raw free-text column."""
    campaign.game_system = "Homebrew Steampunk System"
    campaign.game_system_id = None
    await db.flush()

    result = await game_system_service.resolve_system_prompt_context(db, campaign)
    assert result == "Homebrew Steampunk System"


async def test_free_form_campaign_with_no_game_system_returns_none(
    db: AsyncSession, campaign: Campaign
):
    campaign.game_system = None
    campaign.game_system_id = None
    await db.flush()

    result = await game_system_service.resolve_system_prompt_context(db, campaign)
    assert result is None


async def test_linked_dnd5e_campaign_returns_registry_prompt_hint(
    db: AsyncSession, dnd5e_campaign: Campaign
):
    result = await game_system_service.resolve_system_prompt_context(db, dnd5e_campaign)
    assert result == game_system_service.BUILTIN_SYSTEMS["dnd5e"]["prompt_hint"]
    assert "D&D 5th Edition characters" in result


async def test_linked_system_with_no_prompt_hint_falls_back_to_short_name(
    db: AsyncSession, campaign: Campaign, game_systems: dict
):
    """The built-in "generic" system has no prompt_hint — falls back to short_name."""
    campaign.game_system_id = game_systems["generic"].id
    await db.flush()

    result = await game_system_service.resolve_system_prompt_context(db, campaign)
    assert result == "Generic"


async def test_never_crashes_on_unloaded_game_system_ref(
    db: AsyncSession, dnd5e_campaign: Campaign
):
    """A campaign fetched without eager-loading `game_system_ref` (e.g. the plain
    `db.get(Campaign, ...)` Celery task callers use) must resolve via a DB
    fetch rather than raising `MissingGreenlet` on the unloaded relationship.
    """
    fresh = await db.get(Campaign, dnd5e_campaign.id)
    result = await game_system_service.resolve_system_prompt_context(db, fresh)
    assert result == game_system_service.BUILTIN_SYSTEMS["dnd5e"]["prompt_hint"]


# ── summarise() call site: POST /sessions/{id}/canonical-names ─────────────


@patch("app.services.audio_service.summarise", new_callable=AsyncMock)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_canonical_name_summarise_gets_prompt_hint_for_linked_campaign(
    mock_llm_config,
    mock_summarise,
    gm_client: AsyncClient,
    dnd5e_campaign: Campaign,
    gm_user: User,
    db: AsyncSession,
):
    mock_llm_config.return_value = SimpleNamespace(
        endpoint_url="https://api.openai.com/v1/chat/completions",
        api_key="test-key",
        model="gpt-4o-mini",
        context_tokens=128_000,
    )
    mock_summarise.return_value = "Refreshed summary."

    s = Session(
        campaign_id=dnd5e_campaign.id,
        title="Linked Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        audio_file_path="/tmp/questboard-audio-test/dnd.mp3",
        audio_processing_status=AudioProcessingStatus.ready,
        summary="AI-generated summary.",
        transcript="Full transcript text.",
    )
    db.add(s)
    await db.flush()

    resp = await gm_client.post(
        f"/api/sessions/{s.id}/canonical-names",
        json={
            "category": "place",
            "prompt": "smuggler cove",
            "selected_name": "Blackwake",
            "options": [{"name": "Blackwake", "description": ""}],
        },
    )
    assert resp.status_code == 200

    game_system_arg = mock_summarise.call_args.args[2]
    assert "D&D 5th Edition characters" in game_system_arg


@patch("app.services.audio_service.summarise", new_callable=AsyncMock)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_canonical_name_summarise_unchanged_for_free_form_campaign(
    mock_llm_config,
    mock_summarise,
    gm_client: AsyncClient,
    ready_audio_session: Session,
):
    mock_llm_config.return_value = SimpleNamespace(
        endpoint_url="https://api.openai.com/v1/chat/completions",
        api_key="test-key",
        model="gpt-4o-mini",
        context_tokens=128_000,
    )
    mock_summarise.return_value = "Refreshed summary."

    resp = await gm_client.post(
        f"/api/sessions/{ready_audio_session.id}/canonical-names",
        json={
            "category": "place",
            "prompt": "smuggler cove",
            "selected_name": "Blackwake",
            "options": [{"name": "Blackwake", "description": ""}],
        },
    )
    assert resp.status_code == 200

    game_system_arg = mock_summarise.call_args.args[2]
    # `campaign` fixture (backing `ready_audio_session`) is unlinked — the raw
    # free-text column ("D&D 5e") must pass through unchanged, not the (much
    # longer) registry prompt_hint.
    assert game_system_arg == "D&D 5e"


# ── generate_name_options() call site: POST /sessions/{id}/name-options ────


@patch("app.services.audio_service.generate_name_options", new_callable=AsyncMock)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_generate_name_options_gets_hint_and_system_key_for_linked_campaign(
    mock_llm_config,
    mock_generate,
    gm_client: AsyncClient,
    dnd5e_campaign: Campaign,
    gm_user: User,
    db: AsyncSession,
):
    from datetime import datetime, timedelta, timezone

    mock_llm_config.return_value = SimpleNamespace(
        endpoint_url="https://api.openai.com/v1/chat/completions",
        api_key="test-key",
        model="gpt-4o-mini",
        context_tokens=128_000,
    )
    mock_generate.return_value = [
        {"name": "A", "description": ""},
        {"name": "B", "description": ""},
        {"name": "C", "description": ""},
    ]

    s = Session(
        campaign_id=dnd5e_campaign.id,
        title="Linked Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=1),
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()

    resp = await gm_client.post(
        f"/api/sessions/{s.id}/name-options/generate",
        json={"category": "npc", "prompt": None, "count": 3},
    )
    assert resp.status_code == 200

    kwargs = mock_generate.call_args.kwargs
    assert "D&D 5th Edition characters" in kwargs["game_system"]
    assert kwargs["system_key"] == "dnd5e"


@patch("app.services.audio_service.generate_name_options", new_callable=AsyncMock)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_generate_name_options_unchanged_for_free_form_campaign(
    mock_llm_config,
    mock_generate,
    gm_client: AsyncClient,
    confirmed_session: Session,
):
    mock_llm_config.return_value = SimpleNamespace(
        endpoint_url="https://api.openai.com/v1/chat/completions",
        api_key="test-key",
        model="gpt-4o-mini",
        context_tokens=128_000,
    )
    mock_generate.return_value = [
        {"name": "A", "description": ""},
        {"name": "B", "description": ""},
        {"name": "C", "description": ""},
    ]

    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/name-options/generate",
        json={"category": "npc", "prompt": None, "count": 3},
    )
    assert resp.status_code == 200

    kwargs = mock_generate.call_args.kwargs
    assert kwargs["game_system"] == "D&D 5e"
    assert kwargs["system_key"] is None


# ── pf2e per-category hint override (direct unit test) ─────────────────────


async def _run_generate_name_options(**kwargs):
    captured: dict = {}

    async def _fake_generate_structured_text(prompt, *args, **_kw):
        captured["prompt"] = prompt
        return json.dumps(
            {
                "options": [
                    {"name": "A", "description": ""},
                    {"name": "B", "description": ""},
                ]
            }
        )

    orig = audio_service.generate_structured_text
    audio_service.generate_structured_text = _fake_generate_structured_text
    try:
        await audio_service.generate_name_options(**kwargs)
    finally:
        audio_service.generate_structured_text = orig
    return captured["prompt"]


async def test_pf2e_system_key_overrides_player_character_hint():
    prompt = await _run_generate_name_options(
        category="player_character",
        prompt=None,
        campaign_name="Test Campaign",
        game_system="Pathfinder Second Edition",
        endpoint_url="http://llm.local",
        api_key="",
        model="model",
        system_key="pf2e",
    )
    assert "ancestry and heritage" in prompt
    # Generic hint text must not also be present — the override replaces it.
    assert "backstory hint" in prompt  # shared tail wording, sanity check
    assert "class or role" not in prompt


async def test_free_form_campaign_uses_generic_hint_not_pf2e_override():
    """No `system_key` (free-form/unlinked campaign) — generic hint, unchanged."""
    prompt = await _run_generate_name_options(
        category="player_character",
        prompt=None,
        campaign_name="Test Campaign",
        game_system=None,
        endpoint_url="http://llm.local",
        api_key="",
        model="model",
    )
    assert "class or role" in prompt
    assert "ancestry and heritage" not in prompt


async def test_dnd5e_system_key_has_no_override_falls_back_to_generic():
    """dnd5e has no player_character override configured — generic hint used."""
    prompt = await _run_generate_name_options(
        category="player_character",
        prompt=None,
        campaign_name="Test Campaign",
        game_system="D&D 5e",
        endpoint_url="http://llm.local",
        api_key="",
        model="model",
        system_key="dnd5e",
    )
    assert "class or role" in prompt
    assert "ancestry and heritage" not in prompt


# ── lore extraction prompt call site ────────────────────────────────────────


async def test_lore_proposals_prompt_contains_registry_hint_for_linked_campaign(
    db: AsyncSession, dnd5e_campaign: Campaign, gm_user: User
):
    session = Session(
        campaign_id=dnd5e_campaign.id,
        title="Linked Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        summary="They fought a dragon in the ruins.",
    )
    db.add(session)
    await db.flush()

    captured: dict = {}

    async def _fake_generate_structured_text(prompt, *args, **_kw):
        captured["prompt"] = prompt
        return json.dumps({"proposals": []})

    with (
        patch(
            "app.services.settings_service.get_llm_config",
            new=_fake_llm_config(),
        ),
        patch(
            "app.services.audio_service.generate_structured_text",
            new=_fake_generate_structured_text,
        ),
    ):
        await lore_service.generate_session_lore_proposals(db, session)

    assert "D&D 5th Edition characters" in captured["prompt"]


async def test_lore_proposals_prompt_unchanged_for_free_form_campaign(
    db: AsyncSession, ready_audio_session: Session
):
    captured: dict = {}

    async def _fake_generate_structured_text(prompt, *args, **_kw):
        captured["prompt"] = prompt
        return json.dumps({"proposals": []})

    with (
        patch(
            "app.services.settings_service.get_llm_config",
            new=_fake_llm_config(),
        ),
        patch(
            "app.services.audio_service.generate_structured_text",
            new=_fake_generate_structured_text,
        ),
    ):
        await lore_service.generate_session_lore_proposals(db, ready_audio_session)

    # `campaign` fixture (backing `ready_audio_session`) is unlinked — legacy,
    # byte-identical "Game system: <raw text>" line.
    assert "Game system: D&D 5e" in captured["prompt"]
