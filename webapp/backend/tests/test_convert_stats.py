"""Tests for the opt-in stat conversion wizard (#145).

A ``convert_stats`` draft MAPS an NPC/creature entry's EXISTING free-form data
(body + loose ``sidebar_fields``) into the campaign's creature sheet
definition's draft fields (lane 11 PR 7), staged in
``LoreEntryDraft.current_stats`` for GM review with per-field
confidence/source in ``current_stats_notes``. It never rewrites the prose or the
loose sidebar rows: on approve it writes ONLY the page's sheet (append-only),
reusing #142's approval path.

The LLM is mocked at ``audio_service.generate_structured_text`` (same seam the
#142 statblock tests use).
"""

import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry, LoreType
from app.models.lore_entry_draft import LoreDraftMode, LoreDraftStatus, LoreEntryDraft
from app.models.sheet import CharacterSheet, CharacterSheetVersion
from app.models.user import User
from app.providers.llm import LLMConfig

_FAKE_LLM_CFG = LLMConfig(
    endpoint_url="http://fake",
    api_key="",
    model="",
    context_tokens=128_000,
    provider="",
)

# What the LLM "maps" out of the source material — a few of the 5e creature
# definition's draft fields. Notes carry per-field provenance for review only.
_MAPPED_VALUES = {"ac": 15, "hp.max": 22, "size": "Small"}
_MAPPED_NOTES = [
    {"key": "ac", "confidence": "high", "source": "sidebar: AC 15"},
    {"key": "hp.max", "confidence": "high", "source": "sidebar: HP 22"},
    {"key": "size", "confidence": "medium", "source": "described as a small goblin"},
]
_MAP_LLM_JSON = json.dumps({"values": _MAPPED_VALUES, "notes": _MAPPED_NOTES})
# Well-formed but empty mapping — the source had nothing to convert.
_EMPTY_LLM_JSON = json.dumps({"values": {}, "notes": []})
# Fails validation (ac must be a whole number).
_INVALID_LLM_JSON = json.dumps({"values": {"ac": "very high"}})

_LOOSE_SIDEBAR = [
    {"label": "AC", "value": "15", "visibility": "gm"},
    {"label": "HP", "value": "22", "visibility": "player_private"},
]
_BODY = "A sneaky small goblin scout who guards the tunnels."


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


async def _make_npc(
    db: AsyncSession,
    campaign: Campaign,
    *,
    title: str = "Grix the Sly",
    body: str = _BODY,
    entry_type: LoreType = LoreType.npc,
    sidebar_fields: list[dict] | None = None,
    stats: dict | None = None,
    proposed_by_bot: bool = False,
    deleted_at: datetime | None = None,
) -> LoreEntry:
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=entry_type,
        title=title,
        body=body,
        sidebar_fields=list(sidebar_fields) if sidebar_fields is not None else [],
        stats=stats,
        proposed_by_bot=proposed_by_bot,
        deleted_at=deleted_at,
    )
    db.add(entry)
    await db.flush()
    return entry


async def _run_convert_draft(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    llm_mock: AsyncMock,
    *,
    entry: LoreEntry,
) -> LoreEntryDraft:
    """Create + run a convert_stats draft with the LLM primitive mocked."""
    from app.services import draft_service
    from app.tasks.reminder_tasks import run_lore_entry_draft_generation

    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_convert_stats_draft(
            db, entry, requested_by=gm_user.id
        )
    assert draft.mode == LoreDraftMode.convert_stats
    # Seeded unchanged; this mode never proposes loose sidebar rows.
    assert draft.current_body == (entry.body or "")
    assert draft.current_sidebar_fields is None

    cfg_patch, gen_patch = _patch_llm(llm_mock)
    with cfg_patch, gen_patch:
        await run_lore_entry_draft_generation(db, draft.id)
    await db.refresh(draft)
    return draft


# ── Prompt regression guard ─────────────────────────────────────────────────


def test_convert_prompt_enforces_map_not_invent_and_confidence():
    from app.services.audio_service import _CONVERT_STATS_SYSTEM_PROMPT

    assert "MAP, DO NOT INVENT" in _CONVERT_STATS_SYSTEM_PROMPT
    # Must ask for per-field provenance for the review UI.
    assert "confidence" in _CONVERT_STATS_SYSTEM_PROMPT
    assert "source" in _CONVERT_STATS_SYSTEM_PROMPT
    assert "JSON ONLY" in _CONVERT_STATS_SYSTEM_PROMPT


# ── Mapping (service + worker) ──────────────────────────────────────────────


async def test_convert_maps_loose_sidebar_into_schema_stats(
    db: AsyncSession, dnd5e_campaign: Campaign, gm_user: User
):
    entry = await _make_npc(db, dnd5e_campaign, sidebar_fields=_LOOSE_SIDEBAR)
    llm = AsyncMock(return_value=_MAP_LLM_JSON)
    draft = await _run_convert_draft(db, dnd5e_campaign, gm_user, llm, entry=entry)

    assert draft.status == LoreDraftStatus.ready
    assert draft.last_error is None

    # Values staged for the page's sheet, stamped from the definition.
    assert draft.current_stats["kind"] == "sheet_draft"
    assert draft.current_stats["system"] == "dnd5e"
    assert draft.current_stats["values"] == _MAPPED_VALUES
    assert draft.current_stats["visibility"] == "gm"
    # Per-field confidence/source surfaced for review.
    assert draft.current_stats_notes == _MAPPED_NOTES

    # Prose + loose sidebar rows are NOT touched by this mode.
    assert draft.current_body == _BODY
    assert draft.current_sidebar_fields is None

    # Exactly one LLM call for a clean mapping.
    assert llm.await_count == 1


async def test_convert_notes_cleaned_of_invented_or_bad_keys(
    db: AsyncSession, dnd5e_campaign: Campaign, gm_user: User
):
    """Notes for keys not in the validated values, or with a bad confidence, are
    dropped/normalised — the review structure can never reference an invented
    field."""
    entry = await _make_npc(db, dnd5e_campaign, sidebar_fields=_LOOSE_SIDEBAR)
    noisy = json.dumps(
        {
            "values": {"ac": 15},
            "notes": [
                {"key": "ac", "confidence": "wat", "source": "  AC line  "},
                {"key": "hp.max", "confidence": "high", "source": "not mapped"},
                "garbage",
            ],
        }
    )
    llm = AsyncMock(return_value=noisy)
    draft = await _run_convert_draft(db, dnd5e_campaign, gm_user, llm, entry=entry)

    assert draft.status == LoreDraftStatus.ready
    # Only the ac note survives; confidence clamped to None, source trimmed.
    assert draft.current_stats_notes == [
        {"key": "ac", "confidence": None, "source": "AC line"}
    ]


# ── Approval is append-only ─────────────────────────────────────────────────


async def test_approve_writes_stats_and_leaves_body_and_sidebar_untouched(
    db: AsyncSession, dnd5e_campaign: Campaign, gm_user: User
):
    from app.services import draft_service
    from app.models.lore_entry_version import LoreEntryVersion

    entry = await _make_npc(db, dnd5e_campaign, sidebar_fields=_LOOSE_SIDEBAR)
    original_body = entry.body
    original_sidebar = [dict(r) for r in entry.sidebar_fields]
    entry_id = entry.id

    llm = AsyncMock(return_value=_MAP_LLM_JSON)
    draft = await _run_convert_draft(db, dnd5e_campaign, gm_user, llm, entry=entry)

    updated = await draft_service.approve_draft(db, draft, editor_id=gm_user.id)

    # ONLY the page's sheet is written; its projection is the page's stats.
    sheet = await db.scalar(
        select(CharacterSheet).where(CharacterSheet.lore_entry_id == entry_id)
    )
    assert {k: sheet.data[k] for k in _MAPPED_VALUES} == _MAPPED_VALUES
    assert updated.stats["kind"] == "sheet"
    assert updated.stats["values"]["ac"] == 15
    # Original free-form prose + loose sidebar rows are byte-for-byte unchanged.
    assert updated.body == original_body
    assert updated.sidebar_fields == original_sidebar

    # Draft (and its review notes) consumed.
    gone = await db.scalar(select(LoreEntryDraft).where(LoreEntryDraft.id == draft.id))
    assert gone is None

    # The sheet's own history starts with its creation.
    versions = (
        (
            await db.execute(
                select(CharacterSheetVersion).where(
                    CharacterSheetVersion.sheet_id == sheet.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert [v.kind for v in versions] == ["creation"]
    assert not await db.scalar(
        select(LoreEntryVersion.id).where(
            LoreEntryVersion.lore_entry_id == entry_id,
            LoreEntryVersion.stats.is_not(None),
        )
    )


# ── Failure modes ───────────────────────────────────────────────────────────


async def test_convert_fails_when_source_maps_to_nothing(
    db: AsyncSession, dnd5e_campaign: Campaign, gm_user: User
):
    entry = await _make_npc(db, dnd5e_campaign, sidebar_fields=[])
    llm = AsyncMock(return_value=_EMPTY_LLM_JSON)
    draft = await _run_convert_draft(db, dnd5e_campaign, gm_user, llm, entry=entry)

    assert draft.status == LoreDraftStatus.failed
    assert draft.current_stats is None
    assert "map" in (draft.last_error or "").lower()
    # Empty mapping is terminal — no retry (retrying would invite invention).
    assert llm.await_count == 1


async def test_convert_retries_once_on_validation_failure_then_succeeds(
    db: AsyncSession, dnd5e_campaign: Campaign, gm_user: User
):
    entry = await _make_npc(db, dnd5e_campaign, sidebar_fields=_LOOSE_SIDEBAR)
    llm = AsyncMock(side_effect=[_INVALID_LLM_JSON, _MAP_LLM_JSON])
    draft = await _run_convert_draft(db, dnd5e_campaign, gm_user, llm, entry=entry)

    assert draft.status == LoreDraftStatus.ready
    assert draft.current_stats["values"] == _MAPPED_VALUES
    assert llm.await_count == 2


async def test_convert_fails_draft_when_schema_removed_before_worker_runs(
    db: AsyncSession, dnd5e_campaign: Campaign, gm_user: User
):
    """If the campaign is unlinked between start and the worker running, the mode
    has no schema to map into — the draft fails with a clear error rather than
    inventing anything."""
    from app.services import draft_service
    from app.tasks.reminder_tasks import run_lore_entry_draft_generation

    entry = await _make_npc(db, dnd5e_campaign, sidebar_fields=_LOOSE_SIDEBAR)
    with patch("app.services.draft_service._enqueue_llm_task"):
        draft = await draft_service.start_convert_stats_draft(
            db, entry, requested_by=gm_user.id
        )

    dnd5e_campaign.game_system_id = None
    await db.flush()

    llm = AsyncMock(return_value=_MAP_LLM_JSON)
    cfg_patch, gen_patch = _patch_llm(llm)
    with cfg_patch, gen_patch:
        await run_lore_entry_draft_generation(db, draft.id)
    await db.refresh(draft)

    assert draft.status == LoreDraftStatus.failed
    assert draft.current_stats is None
    # No LLM call at all — the schema gate fails before any generation.
    assert llm.await_count == 0


# ── Router: create gate ─────────────────────────────────────────────────────


async def test_router_convert_stats_created_for_linked_npc(
    gm_client: AsyncClient, dnd5e_campaign: Campaign, db: AsyncSession
):
    entry = await _make_npc(db, dnd5e_campaign, sidebar_fields=_LOOSE_SIDEBAR)
    with patch("app.services.draft_service._enqueue_llm_task"):
        resp = await gm_client.post(
            f"/api/campaigns/{dnd5e_campaign.id}/lore/{entry.id}/drafts",
            json={"mode": "convert_stats"},
        )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["mode"] == "convert_stats"
    assert body["status"] == "generating"
    # Response model carries the review-notes field (null until the worker runs).
    assert "current_stats_notes" in body


async def test_router_convert_stats_rejected_without_schema(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    """The `campaign` fixture is not linked to a game system — convert has no
    schema to map into, so the create endpoint rejects it with a 400."""
    entry = await _make_npc(db, campaign, sidebar_fields=_LOOSE_SIDEBAR)
    with patch("app.services.draft_service._enqueue_llm_task"):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/lore/{entry.id}/drafts",
            json={"mode": "convert_stats"},
        )
    assert resp.status_code == 400
    assert "linked to a game system" in resp.json()["detail"]


async def test_router_convert_stats_rejected_for_non_npc_type(
    gm_client: AsyncClient, dnd5e_campaign: Campaign, db: AsyncSession
):
    entry = await _make_npc(
        db, dnd5e_campaign, title="Riverton", entry_type=LoreType.settlement
    )
    with patch("app.services.draft_service._enqueue_llm_task"):
        resp = await gm_client.post(
            f"/api/campaigns/{dnd5e_campaign.id}/lore/{entry.id}/drafts",
            json={"mode": "convert_stats"},
        )
    assert resp.status_code == 400
    assert "npc" in resp.json()["detail"].lower()


async def test_convert_notes_surfaced_on_draft_api_response(
    gm_client: AsyncClient, dnd5e_campaign: Campaign, gm_user: User, db: AsyncSession
):
    entry = await _make_npc(db, dnd5e_campaign, sidebar_fields=_LOOSE_SIDEBAR)
    llm = AsyncMock(return_value=_MAP_LLM_JSON)
    await _run_convert_draft(db, dnd5e_campaign, gm_user, llm, entry=entry)

    resp = await gm_client.get(
        f"/api/campaigns/{dnd5e_campaign.id}/lore/{entry.id}/draft"
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["mode"] == "convert_stats"
    assert body["current_stats_notes"] == _MAPPED_NOTES
    assert body["current_stats"]["values"] == _MAPPED_VALUES


# ── Router: review-all queue ────────────────────────────────────────────────


async def test_convert_stats_queue_lists_only_eligible_unconverted(
    gm_client: AsyncClient, dnd5e_campaign: Campaign, db: AsyncSession
):
    # Eligible: npc + creature with no stats yet.
    await _make_npc(db, dnd5e_campaign, title="Aaron", entry_type=LoreType.npc)
    await _make_npc(db, dnd5e_campaign, title="Beast", entry_type=LoreType.creature)
    # Not eligible: already converted (stats set).
    await _make_npc(
        db,
        dnd5e_campaign,
        title="Zara",
        stats={
            "system": "dnd5e",
            "schema_version": 1,
            "values": {"armor_class": 10},
            "visibility": "gm",
        },
    )
    # Not eligible: schema does not cover 'settlement'.
    await _make_npc(db, dnd5e_campaign, title="Town", entry_type=LoreType.settlement)
    # Not eligible: pending bot proposal.
    await _make_npc(db, dnd5e_campaign, title="Proposal", proposed_by_bot=True)
    # Not eligible: in the bin, where it can't be converted (#1633).
    await _make_npc(
        db, dnd5e_campaign, title="Binned", deleted_at=datetime.now(timezone.utc)
    )

    resp = await gm_client.get(
        f"/api/campaigns/{dnd5e_campaign.id}/wiki/convert-stats/queue"
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()
    assert [i["title"] for i in items] == ["Aaron", "Beast"]
    assert {i["entry_type"] for i in items} == {"npc", "creature"}
    assert all(set(i.keys()) == {"id", "title", "entry_type"} for i in items)


async def test_convert_stats_queue_empty_for_unlinked_campaign(
    gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    await _make_npc(db, campaign, title="Nobody")
    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/wiki/convert-stats/queue")
    assert resp.status_code == 200
    assert resp.json() == []
