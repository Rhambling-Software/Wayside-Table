"""Tests for sheet-targeted stat-block generation (#142; lane 11 PR 7).

Upgrade of #130's free-form ``generate_statblock`` draft flow. When a campaign
is linked to a game system whose creature sheet definition names
``draft_fields``, the draft targets those: the worker asks the LLM for a
``values`` object keyed by their paths, checks it by the sheet's rules, stages
it in ``LoreEntryDraft.current_stats`` (``kind: sheet_draft``), leaves the
page's text alone, and — on approve — writes the page's **sheet** (whose
projection becomes ``LoreEntry.stats``).

Campaigns with no linked system / no schema / generic, or a schema that fails
validation after one retry, fall back to EXACTLY #130's free-form behaviour
(``current_stats`` stays NULL, no regression).

The LLM is mocked at ``audio_service.generate_structured_text``.
"""

import json
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.lore_entry import LoreEntry, LoreType
from app.models.lore_entry_draft import LoreDraftMode, LoreDraftStatus, LoreEntryDraft
from app.models.sheet import CharacterSheet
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

# A dnd5e creature `values` object over the 5e creature definition's
# draft fields (paths, not the old schema's keys).
_VALID_VALUES = {
    "ac": 15,
    "hp.max": 22,
    "speed": "30 ft.",
    "cr": "1/2",
    "abilities.str.score": 12,
    "size": "Small",
    "creature_type": "Humanoid",
}
_VALID_LLM_JSON = json.dumps({"values": _VALID_VALUES})
# Fails validation: ac must be a whole number, not a string.
_INVALID_LLM_JSON = json.dumps({"values": {"ac": "very high"}})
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

    # The values staged for the page's sheet, stamped from the definition.
    staged = draft.current_stats
    assert staged["kind"] == "sheet_draft"
    assert staged["system"] == "dnd5e"
    assert staged["values"] == _VALID_VALUES
    assert staged["visibility"] == "gm"
    assert staged["labels"]["ac"] == "Armor Class"
    assert staged["labels"]["abilities.str.score"] == "Strength"

    # The block lives on the sheet: no loose rows, and the text is unchanged.
    assert draft.current_sidebar_fields is None
    assert draft.current_body == "A sneaky goblin."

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

    # The page's sheet holds the values; its projection is the page's stats.
    sheet = await db.scalar(
        select(CharacterSheet).where(CharacterSheet.lore_entry_id == entry_id)
    )
    assert sheet is not None and sheet.entity_kind == "creature"
    assert {k: sheet.data[k] for k in _VALID_VALUES} == _VALID_VALUES
    assert sheet.field_visibility == {"*": {"kind": "gm"}}
    assert updated.stats["kind"] == "sheet"
    assert updated.stats["values"]["ac"] == 15
    assert updated.stats["values"]["hp.max"] == 22
    # The old editor's copy, until PR 13.
    assert updated.stats["legacy"]["values"]["armor_class"] == 15
    assert updated.stats["legacy"]["visibility"] == "gm"
    # The text and the facts are left alone: the block is on the sheet.
    assert updated.body == "A sneaky goblin."
    assert not updated.sidebar_fields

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


async def _sheet_of(db, entry_id):
    return await db.scalar(
        select(CharacterSheet).where(CharacterSheet.lore_entry_id == entry_id)
    )


async def test_a_block_that_no_longer_fits_is_refused_and_kept(
    db: AsyncSession, dnd5e_campaign: Campaign, gm_user: User
):
    """If the campaign is unlinked between generation and approval, the staged
    values no longer fit its (generic) sheet. The draft is nothing but the
    block, so it is refused with its values named, and is still there (#1710)."""
    from app.services import draft_service

    llm = AsyncMock(return_value=_VALID_LLM_JSON)
    draft = await _run_statblock_draft(db, dnd5e_campaign, gm_user, llm)
    assert draft.current_stats is not None
    entry_id, draft_id = draft.lore_entry_id, draft.id

    # Simulate the schema going away: unlink the campaign's game system.
    dnd5e_campaign.game_system_id = None
    await db.flush()

    with pytest.raises(draft_service.StatsDontFitError, match="Armor Class"):
        await draft_service.approve_draft(db, draft, editor_id=gm_user.id)
    assert await db.get(LoreEntryDraft, draft_id) is not None
    assert await _sheet_of(db, entry_id) is None


async def test_one_value_that_no_longer_fits_refuses_a_block_and_writes_nothing(
    db: AsyncSession, dnd5e_campaign: Campaign, gm_user: User
):
    from app.services import draft_service

    llm = AsyncMock(return_value=_VALID_LLM_JSON)
    draft = await _run_statblock_draft(db, dnd5e_campaign, gm_user, llm)
    staged = draft.current_stats
    draft.current_stats = {**staged, "values": {**staged["values"], "gone": 3}}
    await db.flush()
    with pytest.raises(draft_service.StatsDontFitError, match="sheet: gone. The"):
        await draft_service.approve_draft(db, draft, editor_id=gm_user.id)
    assert await _sheet_of(db, draft.lore_entry_id) is None


@pytest.mark.parametrize("sheet_there", [False, True])
async def test_a_draft_with_text_too_saves_what_fits_and_names_the_rest(
    db: AsyncSession, dnd5e_campaign: Campaign, gm_user: User, sheet_there: bool
):
    from app.services import draft_service

    if sheet_there:
        llm = AsyncMock(return_value=_VALID_LLM_JSON)
        first = await _run_statblock_draft(db, dnd5e_campaign, gm_user, llm)
        entry = await draft_service.approve_draft(db, first, editor_id=gm_user.id)
        draft = await _run_statblock_draft(
            db, dnd5e_campaign, gm_user, llm, entry=entry
        )
    else:
        llm = AsyncMock(return_value=_VALID_LLM_JSON)
        draft = await _run_statblock_draft(db, dnd5e_campaign, gm_user, llm)
    staged = draft.current_stats
    draft.current_stats = {
        **staged,
        "values": {**staged["values"], "ac": 19, "gone": 3},
    }
    draft.current_body = "A sneakier goblin."
    await db.flush()
    left: list[str] = []
    page = await draft_service.approve_draft(
        db, draft, editor_id=gm_user.id, left_out=left
    )
    assert left == ["gone"]
    assert page.body == "A sneakier goblin."
    sheet = await _sheet_of(db, page.id)
    assert sheet.data["ac"] == 19 and "gone" not in sheet.data


async def test_the_route_answers_422_for_a_block_and_names_what_a_page_left_out(
    gm_client, db: AsyncSession, dnd5e_campaign: Campaign, gm_user: User
):
    llm = AsyncMock(return_value=_VALID_LLM_JSON)
    draft = await _run_statblock_draft(db, dnd5e_campaign, gm_user, llm)
    staged = draft.current_stats
    draft.current_stats = {**staged, "values": {**staged["values"], "gone": 3}}
    await db.flush()
    url = (
        f"/api/campaigns/{dnd5e_campaign.id}/lore/{draft.lore_entry_id}"
        f"/drafts/{draft.id}/approve"
    )
    r = await gm_client.post(url)
    assert r.status_code == 422 and "The draft is still here." in r.json()["detail"]
    draft.current_body = "A sneakier goblin."
    await db.flush()
    r = await gm_client.post(url)
    assert r.status_code == 200, r.text
    assert r.json()["stats_left_out"] == ["gone"]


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
    """Creature pages target the same creature definition."""
    entry = await _make_npc(
        db,
        dnd5e_campaign,
        title="Dire Wolf",
        body="A big wolf.",
        entry_type=LoreType.creature,
    )
    llm = AsyncMock(return_value=_VALID_LLM_JSON)
    draft = await _run_statblock_draft(db, dnd5e_campaign, gm_user, llm, entry=entry)

    assert draft.current_stats["kind"] == "sheet_draft"
    assert draft.current_stats["values"] == _VALID_VALUES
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
    assert draft.current_stats["values"]["ac"] == 15

    edited = dict(_VALID_VALUES)
    edited["ac"] = 18
    resp = await gm_client.patch(
        f"/api/campaigns/{dnd5e_campaign.id}/lore/{draft.lore_entry_id}"
        f"/drafts/{draft.id}",
        json={"current_stats": {"values": edited, "visibility": "public"}},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["current_stats"]["values"]["ac"] == 18
    # system / definition are server-stamped, not taken from the client.
    assert body["current_stats"]["system"] == "dnd5e"
    assert body["current_stats"]["kind"] == "sheet_draft"
    assert body["current_stats"]["visibility"] == "public"

    await db.refresh(draft)
    assert draft.current_stats["values"]["ac"] == 18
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
        json={"current_stats": {"values": {"ac": "very high"}}},
    )
    assert resp.status_code == 400

    await db.refresh(draft)
    assert draft.current_stats["values"]["ac"] == 15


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
    draft.status = LoreDraftStatus.ready
    await db.flush()

    resp = await gm_client.patch(
        f"/api/campaigns/{dnd5e_campaign.id}/lore/{entry.id}/drafts/{draft.id}",
        json={"current_stats": {"values": {"armor_class": 12}, "visibility": "gm"}},
    )
    assert resp.status_code == 200
    assert resp.json()["current_stats"] is None

    await db.refresh(draft)
    assert draft.current_stats is None
