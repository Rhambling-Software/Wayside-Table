"""Tests for schema-targeted stat-block generation (#142).

Upgrade of #130's free-form ``generate_statblock`` draft flow. When a campaign
is linked to a game system whose active schema covers the entry's LoreType, the
draft targets that schema: the worker asks the LLM for a schema-validated
``values`` object, stages a normalized ``stats`` envelope in
``LoreEntryDraft.current_stats``, derives the infobox rows / markdown from those
same values, and — on approve — writes the envelope to ``LoreEntry.stats``.

Campaigns with no linked system / no schema / generic, or a schema that fails
validation after one retry, fall back to EXACTLY #130's free-form behaviour
(``current_stats`` stays NULL, no regression).

The LLM is mocked at ``audio_service.generate_structured_text``.
"""

import json
from unittest.mock import AsyncMock, patch

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.lore_entry import LoreEntry, LoreType
from app.models.lore_entry_draft import LoreDraftMode, LoreDraftStatus, LoreEntryDraft
from app.models.user import User
from app.services import game_system_service
from app.providers.llm import LLMConfig

_FAKE_LLM_CFG = LLMConfig(
    endpoint_url="http://fake",
    api_key="",
    model="",
    context_tokens=128_000,
    provider="",
)

# A dnd5e npc `values` object that conforms to the seeded v1 schema.
_VALID_VALUES = {
    "armor_class": 15,
    "hit_points": 22,
    "speed": "30 ft.",
    "challenge_rating": "1/2",
    "strength": 12,
    "size": "Small",
    "creature_type": "Humanoid",
}
_VALID_LLM_JSON = json.dumps({"values": _VALID_VALUES})
# Fails validation: armor_class must be an int, not a string.
_INVALID_LLM_JSON = json.dumps({"values": {"armor_class": "very high"}})
# #130 free-form shape (markdown + label/value rows, no `values` key).
_FREEFORM_LLM_JSON = json.dumps(
    {
        "markdown": "## Stat Block\n**AC** 14  **HP** 9",
        "sidebar_fields": [
            {"label": "AC", "value": "14"},
            {"label": "HP", "value": "9"},
        ],
    }
)


async def _make_npc(
    db: AsyncSession,
    campaign: Campaign,
    *,
    title: str = "Grix the Sly",
    body: str = "A sneaky goblin.",
    entry_type: LoreType = LoreType.npc,
) -> LoreEntry:
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=entry_type,
        title=title,
        body=body,
        sidebar_fields=[],
    )
    db.add(entry)
    await db.flush()
    return entry


def _patch_llm(llm_mock: AsyncMock):
    """Patch the LLM config + the raw ``generate_structured_text`` primitive."""
    return (
        patch(
            "app.services.settings_service.get_llm_config",
            new=AsyncMock(return_value=_FAKE_LLM_CFG),
        ),
        patch(
            "app.services.audio_service.generate_structured_text",
            new=llm_mock,
        ),
    )


async def _run_statblock_draft(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    llm_mock: AsyncMock,
    *,
    directives: str | None = None,
    entry: LoreEntry | None = None,
) -> LoreEntryDraft:
    """Create + run a generate_statblock draft with the LLM primitive mocked."""
    from app.services import draft_service
    from app.tasks.reminder_tasks import run_lore_entry_draft_generation

    if entry is None:
        entry = await _make_npc(db, campaign)
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_generate_statblock_draft(
            db, entry, directives=directives, requested_by=gm_user.id
        )
    assert draft.mode == LoreDraftMode.generate_statblock

    cfg_patch, gen_patch = _patch_llm(llm_mock)
    with cfg_patch, gen_patch:
        await run_lore_entry_draft_generation(db, draft.id)
    await db.refresh(draft)
    return draft


# ── Prompt regression guard ─────────────────────────────────────────────────


def test_schema_statblock_prompt_requests_values_json():
    from app.services.audio_service import _STATBLOCK_SCHEMA_SYSTEM_PROMPT

    assert "JSON ONLY" in _STATBLOCK_SCHEMA_SYSTEM_PROMPT
    assert '"values"' in _STATBLOCK_SCHEMA_SYSTEM_PROMPT
    # Must instruct the model to use only the provided keys / enum choices.
    assert "field keys" in _STATBLOCK_SCHEMA_SYSTEM_PROMPT
    assert "enum" in _STATBLOCK_SCHEMA_SYSTEM_PROMPT


# ── Schema-targeted staging (linked dnd5e) ──────────────────────────────────


async def test_linked_dnd5e_npc_stages_valid_stats_envelope(
    db: AsyncSession, dnd5e_campaign: Campaign, gm_user: User
):
    llm = AsyncMock(return_value=_VALID_LLM_JSON)
    draft = await _run_statblock_draft(
        db, dnd5e_campaign, gm_user, llm, directives="level 1 scout"
    )

    assert draft.status == LoreDraftStatus.ready
    assert draft.last_error is None

    # Structured stats envelope staged, server-stamped system + schema_version.
    assert draft.current_stats == {
        "system": "dnd5e",
        "schema_version": 1,
        "values": _VALID_VALUES,
        "visibility": "gm",
    }

    # Infobox rows derived from the SAME values, in schema (declared) order,
    # using the schema's labels — each stamped gm visibility.
    assert draft.current_sidebar_fields == [
        {"label": "Armor Class", "value": "15", "visibility": "gm"},
        {"label": "Hit Points", "value": "22", "visibility": "gm"},
        {"label": "Speed", "value": "30 ft.", "visibility": "gm"},
        {"label": "Challenge Rating", "value": "1/2", "visibility": "gm"},
        {"label": "Strength", "value": "12", "visibility": "gm"},
        {"label": "Size", "value": "Small", "visibility": "gm"},
        {"label": "Creature Type", "value": "Humanoid", "visibility": "gm"},
    ]

    # A markdown stat block, derived from the same values, appended to the body.
    assert draft.current_body.startswith("A sneaky goblin.\n\n## Stat Block")
    assert "### Core" in draft.current_body
    assert "- **Armor Class:** 15" in draft.current_body
    assert "### Ability Scores" in draft.current_body
    assert "- **Strength:** 12" in draft.current_body
    assert "### Traits" in draft.current_body
    assert "- **Size:** Small" in draft.current_body

    # Exactly one LLM call — no retry needed for valid output.
    assert llm.await_count == 1


async def test_approve_writes_stats_envelope_and_sidebar_and_body(
    db: AsyncSession, dnd5e_campaign: Campaign, gm_user: User
):
    from app.services import draft_service
    from app.models.lore_entry_version import LoreEntryVersion

    llm = AsyncMock(return_value=_VALID_LLM_JSON)
    draft = await _run_statblock_draft(db, dnd5e_campaign, gm_user, llm)
    entry_id = draft.lore_entry_id

    updated = await draft_service.approve_draft(db, draft, editor_id=gm_user.id)

    # Structured stats written to the entry (#139 envelope shape).
    assert updated.stats == {
        "system": "dnd5e",
        "schema_version": 1,
        "values": _VALID_VALUES,
        "visibility": "gm",
    }
    # Sidebar rows applied (all gm), body carries the markdown (per #130).
    labels = {r["label"] for r in updated.sidebar_fields}
    assert {"Armor Class", "Hit Points", "Strength", "Size"} <= labels
    assert all(r["visibility"] == "gm" for r in updated.sidebar_fields)
    assert "## Stat Block" in updated.body

    # Draft row consumed.
    gone = await db.scalar(select(LoreEntryDraft).where(LoreEntryDraft.id == draft.id))
    assert gone is None

    # The version snapshot exists (body/sidebar/stats changed).
    versions = (
        (
            await db.execute(
                select(LoreEntryVersion).where(
                    LoreEntryVersion.lore_entry_id == entry_id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(versions) >= 1


async def test_approve_skips_stats_when_schema_no_longer_validates(
    db: AsyncSession, dnd5e_campaign: Campaign, gm_user: User
):
    """If the campaign is unlinked between generation and approval, the staged
    stats no longer validate — approve skips the stats write but still applies
    the sidebar rows / body exactly as #130 does (no crash)."""
    from app.services import draft_service

    llm = AsyncMock(return_value=_VALID_LLM_JSON)
    draft = await _run_statblock_draft(db, dnd5e_campaign, gm_user, llm)
    assert draft.current_stats is not None

    # Simulate the schema going away: unlink the campaign's game system.
    dnd5e_campaign.game_system_id = None
    await db.flush()

    updated = await draft_service.approve_draft(db, draft, editor_id=gm_user.id)

    # Stats write skipped (envelope no longer validates), but body/sidebar kept.
    assert updated.stats is None
    assert "## Stat Block" in updated.body
    assert any(r["label"] == "Armor Class" for r in updated.sidebar_fields)


# ── Validation-fail-then-retry ──────────────────────────────────────────────


async def test_validation_failure_retries_once_then_succeeds(
    db: AsyncSession, dnd5e_campaign: Campaign, gm_user: User
):
    # First response fails schema validation; the retry (with the error appended
    # as guidance) returns a conforming object.
    llm = AsyncMock(side_effect=[_INVALID_LLM_JSON, _VALID_LLM_JSON])
    draft = await _run_statblock_draft(db, dnd5e_campaign, gm_user, llm)

    assert draft.status == LoreDraftStatus.ready
    assert draft.current_stats is not None
    assert draft.current_stats["values"] == _VALID_VALUES
    # One retry: exactly two LLM calls, no free-form fallback.
    assert llm.await_count == 2


async def test_validation_failure_twice_falls_back_to_free_form(
    db: AsyncSession, dnd5e_campaign: Campaign, gm_user: User
):
    # Two schema-validation failures exhaust the single retry, then the flow
    # falls back to #130's free-form generator (a third LLM call).
    llm = AsyncMock(
        side_effect=[_INVALID_LLM_JSON, _INVALID_LLM_JSON, _FREEFORM_LLM_JSON]
    )
    draft = await _run_statblock_draft(db, dnd5e_campaign, gm_user, llm)

    assert draft.status == LoreDraftStatus.ready
    # Free-form fallback: NO structured stats staged.
    assert draft.current_stats is None
    # Free-form markdown + rows applied instead.
    assert "## Stat Block" in draft.current_body
    assert draft.current_sidebar_fields == [
        {"label": "AC", "value": "14", "visibility": "gm"},
        {"label": "HP", "value": "9", "visibility": "gm"},
    ]
    # Two targeted attempts + one free-form call.
    assert llm.await_count == 3


# ── Fallback: no linked system / generic system ─────────────────────────────


async def test_unlinked_campaign_uses_free_form_no_stats(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    """The `campaign` fixture has no linked game_system_id — #130 unchanged."""
    llm = AsyncMock(return_value=_FREEFORM_LLM_JSON)
    draft = await _run_statblock_draft(db, campaign, gm_user, llm)

    assert draft.status == LoreDraftStatus.ready
    # No schema → no structured stats; free-form rows staged (gm), body appended.
    assert draft.current_stats is None
    assert draft.current_sidebar_fields == [
        {"label": "AC", "value": "14", "visibility": "gm"},
        {"label": "HP", "value": "9", "visibility": "gm"},
    ]
    assert draft.current_body.startswith("A sneaky goblin.\n\n## Stat Block")
    # Straight to free-form: exactly one LLM call, no schema-targeted attempt.
    assert llm.await_count == 1


async def test_generic_system_campaign_uses_free_form_no_stats(
    db: AsyncSession, gm_user: User
):
    """A campaign linked to the built-in generic system (which ships no schema)
    falls back to #130's free-form behaviour with current_stats NULL."""
    await game_system_service.ensure_builtin_systems(db)
    c = Campaign(
        name="Generic Campaign",
        owner_id=gm_user.id,
        game_system_id=game_system_service.GENERIC_SYSTEM_ID,
    )
    db.add(c)
    await db.flush()
    db.add(CampaignMember(campaign_id=c.id, user_id=gm_user.id, role=MemberRole.gm))
    await db.flush()

    llm = AsyncMock(return_value=_FREEFORM_LLM_JSON)
    draft = await _run_statblock_draft(db, c, gm_user, llm)

    assert draft.status == LoreDraftStatus.ready
    assert draft.current_stats is None
    assert draft.current_sidebar_fields == [
        {"label": "AC", "value": "14", "visibility": "gm"},
        {"label": "HP", "value": "9", "visibility": "gm"},
    ]
    assert llm.await_count == 1


async def test_linked_creature_entry_also_targets_schema(
    db: AsyncSession, dnd5e_campaign: Campaign, gm_user: User
):
    """The v1 dnd5e schema also covers `creature`, so creature entries target it."""
    entry = await _make_npc(
        db,
        dnd5e_campaign,
        title="Dire Wolf",
        body="A big wolf.",
        entry_type=LoreType.creature,
    )
    llm = AsyncMock(return_value=_VALID_LLM_JSON)
    draft = await _run_statblock_draft(db, dnd5e_campaign, gm_user, llm, entry=entry)

    assert draft.current_stats == {
        "system": "dnd5e",
        "schema_version": 1,
        "values": _VALID_VALUES,
        "visibility": "gm",
    }
    assert llm.await_count == 1


# ── Inline stat-value editing during review (#213) ──────────────────────────


async def test_patch_draft_edits_staged_stat_value(
    db: AsyncSession,
    gm_client: AsyncClient,
    dnd5e_campaign: Campaign,
    gm_user: User,
):
    """The GM can correct a staged stat value (and its visibility) before
    approving; the server re-validates and re-stamps the envelope (#213)."""
    llm = AsyncMock(return_value=_VALID_LLM_JSON)
    draft = await _run_statblock_draft(db, dnd5e_campaign, gm_user, llm)
    assert draft.current_stats["values"]["armor_class"] == 15

    edited = dict(_VALID_VALUES)
    edited["armor_class"] = 18
    resp = await gm_client.patch(
        f"/api/campaigns/{dnd5e_campaign.id}/lore/{draft.lore_entry_id}"
        f"/drafts/{draft.id}",
        json={"current_stats": {"values": edited, "visibility": "public"}},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["current_stats"]["values"]["armor_class"] == 18
    # system / schema_version are server-stamped, not taken from the client.
    assert body["current_stats"]["system"] == "dnd5e"
    assert body["current_stats"]["schema_version"] == 1
    assert body["current_stats"]["visibility"] == "public"

    await db.refresh(draft)
    assert draft.current_stats["values"]["armor_class"] == 18
    assert draft.current_stats["visibility"] == "public"


async def test_patch_draft_rejects_invalid_stat_value(
    db: AsyncSession,
    gm_client: AsyncClient,
    dnd5e_campaign: Campaign,
    gm_user: User,
):
    """A GM edit that no longer validates against the schema is a 400, and the
    previously staged envelope is left unchanged (#213)."""
    llm = AsyncMock(return_value=_VALID_LLM_JSON)
    draft = await _run_statblock_draft(db, dnd5e_campaign, gm_user, llm)

    resp = await gm_client.patch(
        f"/api/campaigns/{dnd5e_campaign.id}/lore/{draft.lore_entry_id}"
        f"/drafts/{draft.id}",
        json={"current_stats": {"values": {"armor_class": "very high"}}},
    )
    assert resp.status_code == 400

    await db.refresh(draft)
    assert draft.current_stats["values"]["armor_class"] == 15


async def test_patch_draft_ignores_stats_on_prose_draft(
    db: AsyncSession,
    gm_client: AsyncClient,
    dnd5e_campaign: Campaign,
    gm_user: User,
):
    """A current_stats patch on a prose-only draft (rephrase) is ignored, not a
    400 — those drafts never carry a stats envelope (#213)."""
    from app.services import draft_service

    entry = await _make_npc(db, dnd5e_campaign)
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_rephrase_draft(
            db, entry, directives=None, requested_by=gm_user.id
        )

    resp = await gm_client.patch(
        f"/api/campaigns/{dnd5e_campaign.id}/lore/{entry.id}/drafts/{draft.id}",
        json={"current_stats": {"values": {"armor_class": 12}, "visibility": "gm"}},
    )
    assert resp.status_code == 200
    assert resp.json()["current_stats"] is None

    await db.refresh(draft)
    assert draft.current_stats is None
