"""Tests for system-aware LLM prompt context (#137).

``game_system_service.resolve_system_prompt_context`` is the single place
that decides what game-system text gets interpolated into LLM prompts: the
linked registry system's ``prompt_hint`` when a campaign is linked to the
registry, or the untouched free-text ``campaign.game_system`` column when it
is not. Free-form (unlinked) campaigns must keep byte-identical prompts —
that's the regression this suite guards.

Covers the helper directly, then a call site it feeds:
``lore_service.generate_session_lore_proposals``.

``audio_service.summarise`` was a third, reached through the canonical-name
route until that route stopped summarising (#401). Its remaining call site —
``process_audio`` — is covered separately in
``test_process_audio_system_context.py``, which drives the whole task through
a provider-stubbed seam and asserts on what `summarise` is actually called
with.
"""

import json
from unittest.mock import AsyncMock, patch

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import (
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.user import User
from app.services import audio_service, game_system_service, lore_service
from app.providers.llm import LLMConfig

_FAKE_LLM_CFG = LLMConfig(
    endpoint_url="http://llm.local",
    api_key="",
    model="model",
    context_tokens=128_000,
    provider="",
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


# ── summarise() call site ─────────────────────────────────────────────────────
#
# Two tests used to live here, driving the summarise call site through
# POST /sessions/{id}/canonical-names. That endpoint no longer summarises —
# doing so silently destroyed GM-edited summaries (#401) — so their vehicle is
# gone and they were removed rather than rewritten to assert nothing.
#
# The behaviour they checked is still covered: the linked-vs-free-form
# distinction is unit-tested directly above, and threading into a call site is
# covered below (lore proposals), plus
# `summarise`'s own remaining call site (process_audio) in
# test_process_audio_system_context.py.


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
