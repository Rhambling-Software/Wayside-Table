"""Tests for promoting a shelf card to a wiki entry via an AI-cleaned draft (#247).

The promote rail is entirely per-entry: a brand-new subject gets a stub entry
created immediately from the card's derived content, then a ``promote`` draft
cleans it; an existing subject is drafted into in place (merging the card's
material). These tests cover the three promote decisions (stub / match / lore
card), the worker filling ``current_body`` (LLM mocked) + approval persisting it,
and the endpoint boundaries (GM-only, unknown card, entry with an open draft).
"""

import uuid
from unittest.mock import AsyncMock, patch

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.generation_result import GENERATION_STATUS_READY
from app.models.lore_entry import LoreEntry, LoreType
from app.models.lore_entry_draft import (
    LoreDraftMode,
    LoreDraftStatus,
    LoreEntryDraft,
)
from app.models.session import Session
from app.models.shelf_card import SHELF_CARD_KIND_LORE, ShelfCard
from app.models.user import User
from app.services import draft_service, shelf_service
from app.services import generation_result_service as results_svc
from app.tasks.reminder_tasks import run_lore_entry_draft_generation
from app.providers.llm import LLMConfig

_FAKE_LLM = LLMConfig(
    endpoint_url="http://fake",
    api_key="",
    model="",
    context_tokens=128_000,
    provider="",
)


async def _campaign_entry_count(db: AsyncSession, campaign: Campaign) -> int:
    return (
        await db.scalar(
            select(func.count())
            .select_from(LoreEntry)
            .where(LoreEntry.campaign_id == campaign.id)
        )
    ) or 0


# ── Generation card, no match → creates a stub entry + promote draft ───────────


async def test_promote_generation_card_no_match_creates_stub_and_draft(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    gen = await results_svc.create_result(
        db,
        campaign_id=campaign.id,
        tool_id="instant_npc",
        params={},
        status=GENERATION_STATUS_READY,
        output={
            "name": "Gerta Ironhand",
            "occupation": "Blacksmith",
            "want": "a rare ore",
            "voice_cue": "gravelly",
        },
    )
    add = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf",
        json={"card_kind": "generation", "generation_result_id": str(gen.id)},
    )
    card_id = add.json()["id"]

    before = await _campaign_entry_count(db, campaign)

    with patch("app.services.draft_service._enqueue_llm_task"):
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/shelf/{card_id}/promote"
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    entry_id = uuid.UUID(body["entry_id"])
    draft_id = uuid.UUID(body["draft_id"])

    # A brand-new stub entry now exists, seeded from the card's derived text.
    assert await _campaign_entry_count(db, campaign) == before + 1
    entry = await db.get(LoreEntry, entry_id)
    assert entry is not None
    assert entry.entry_type == LoreType.npc  # instant_npc → npc
    assert entry.title == "Gerta Ironhand"
    assert entry.linked_session_id == confirmed_session.id
    assert "Blacksmith" in entry.body  # derived prose landed in the stub body
    # D166 (lane 8): a page saved from a GM's tool starts at GMs only.
    assert entry.audience_kind == "gm"

    # A promote draft was created (no new material → last_directive is None).
    draft = await db.get(LoreEntryDraft, draft_id)
    assert draft is not None
    assert draft.mode == LoreDraftMode.promote
    assert draft.lore_entry_id == entry_id
    assert draft.status == LoreDraftStatus.generating
    assert draft.last_directive is None

    # Running the worker (LLM mocked) fills current_body.
    with patch(
        "app.services.settings_service.get_llm_config",
        new=AsyncMock(return_value=_FAKE_LLM),
    ), patch(
        "app.services.audio_service.promote_lore_entry_body",
        new=AsyncMock(return_value="Polished NPC wiki body."),
    ):
        await run_lore_entry_draft_generation(db, draft_id)

    await db.refresh(draft)
    assert draft.status == LoreDraftStatus.ready
    assert draft.current_body == "Polished NPC wiki body."
    assert draft.last_error is None

    # Approving persists the cleaned body onto the entry.
    approved = await draft_service.approve_draft(db, draft, editor_id=gm_user.id)
    assert approved.body == "Polished NPC wiki body."
    assert await db.get(LoreEntryDraft, draft_id) is None


# ── Generation card whose title matches an existing entry → drafts into it ─────


async def test_promote_generation_card_matches_existing_entry(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    existing = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Gerta Ironhand",
        body="A blacksmith of few words.",
        created_by=gm_user.id,
    )
    db.add(existing)
    await db.flush()
    existing_id = existing.id

    gen = await results_svc.create_result(
        db,
        campaign_id=campaign.id,
        tool_id="instant_npc",
        params={},
        status=GENERATION_STATUS_READY,
        output={
            "name": "Gerta Ironhand",
            "occupation": "Blacksmith",
            "secret": "forged a cursed blade",
        },
    )
    add = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf",
        json={"card_kind": "generation", "generation_result_id": str(gen.id)},
    )
    card_id = add.json()["id"]

    before = await _campaign_entry_count(db, campaign)

    with patch("app.services.draft_service._enqueue_llm_task"):
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/shelf/{card_id}/promote"
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # Drafted into the existing entry — no new entry created.
    assert uuid.UUID(body["entry_id"]) == existing_id
    assert await _campaign_entry_count(db, campaign) == before

    draft = await db.get(LoreEntryDraft, uuid.UUID(body["draft_id"]))
    assert draft.mode == LoreDraftMode.promote
    assert draft.lore_entry_id == existing_id
    # New material captured this session rides in last_directive for the merge.
    assert draft.last_directive is not None
    assert "forged a cursed blade" in draft.last_directive

    # Worker merges the new material into the existing body (LLM mocked).
    merge_mock = AsyncMock(return_value="Merged body with the cursed-blade secret.")
    with patch(
        "app.services.settings_service.get_llm_config",
        new=AsyncMock(return_value=_FAKE_LLM),
    ), patch(
        "app.services.audio_service.promote_lore_entry_body",
        new=merge_mock,
    ):
        await run_lore_entry_draft_generation(db, draft.id)

    call = merge_mock.await_args
    assert call is not None
    existing_body_arg, new_material_arg = call.args[0], call.args[1]
    assert existing_body_arg == "A blacksmith of few words."
    assert "forged a cursed blade" in new_material_arg

    await db.refresh(draft)
    assert draft.status == LoreDraftStatus.ready
    assert draft.current_body == "Merged body with the cursed-blade secret."


# ── Lore card → drafts into its own entry ──────────────────────────────────────


async def test_promote_lore_card_drafts_into_its_entry(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Old Maribel",
        body="A retired sailor who runs the harbourside tavern.",
        summary="Retired sailor turned tavernkeeper.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()
    entry_id = entry.id

    add = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry_id)},
    )
    card_id = add.json()["id"]

    before = await _campaign_entry_count(db, campaign)

    with patch("app.services.draft_service._enqueue_llm_task"):
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/shelf/{card_id}/promote"
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert uuid.UUID(body["entry_id"]) == entry_id
    assert await _campaign_entry_count(db, campaign) == before  # no new entry

    draft = await db.get(LoreEntryDraft, uuid.UUID(body["draft_id"]))
    assert draft.mode == LoreDraftMode.promote
    assert draft.lore_entry_id == entry_id
    # Lore card is a pure clean-up pass — no new material.
    assert draft.last_directive is None

    with patch(
        "app.services.settings_service.get_llm_config",
        new=AsyncMock(return_value=_FAKE_LLM),
    ), patch(
        "app.services.audio_service.promote_lore_entry_body",
        new=AsyncMock(return_value="Cleaned-up tavernkeeper entry."),
    ):
        await run_lore_entry_draft_generation(db, draft.id)

    await db.refresh(draft)
    assert draft.status == LoreDraftStatus.ready
    assert draft.current_body == "Cleaned-up tavernkeeper entry."


# ── Endpoint boundaries ────────────────────────────────────────────────────────


async def test_promote_is_gm_only(
    player_client: AsyncClient,
    confirmed_session: Session,
    campaign_with_player: Campaign,
):
    # 403 is enforced by get_session_for_gm before promote_card runs, so an
    # unknown card id is fine here.
    resp = await player_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/{uuid.uuid4()}/promote"
    )
    assert resp.status_code == 403


async def test_promote_unknown_card_is_404(
    gm_client: AsyncClient, confirmed_session: Session
):
    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/{uuid.uuid4()}/promote"
    )
    assert resp.status_code == 404


async def test_promote_entry_with_open_draft_is_422(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Busy NPC",
        body="Body text.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    # An open draft already exists for this entry.
    db.add(
        LoreEntryDraft(
            lore_entry_id=entry.id,
            status=LoreDraftStatus.generating,
            mode=LoreDraftMode.rephrase,
            current_title=entry.title,
            current_body=entry.body,
        )
    )
    await db.flush()

    # A lore card pointing at that entry.
    card = ShelfCard(
        session_id=confirmed_session.id,
        card_kind=SHELF_CARD_KIND_LORE,
        lore_entry_id=entry.id,
        snapshot={"kind": "lore", "title": entry.title, "entry_type": "npc"},
        created_by=gm_user.id,
    )
    db.add(card)
    await db.flush()

    with patch("app.services.draft_service._enqueue_llm_task"):
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/shelf/{card.id}/promote"
        )
    assert resp.status_code == 422
    assert "open draft" in resp.json()["detail"]
    # The entry whose draft is in the way rides along, so the sweep can offer
    # to open it (lane 5, #731).
    assert resp.json()["entry_id"] == str(entry.id)


async def test_promote_lore_card_whose_entry_has_gone_points_at_nothing(
    confirmed_session: Session,
    db: AsyncSession,
    gm_user: User,
):
    """A wiki card whose entry has gone is refused, with no entry to open.

    Reached only in a race (the FK nulls the link when an entry is deleted),
    so the card here is a transient one pointing at an id that was never an
    entry, handed to the service as if it were on the shelf.
    """
    card = ShelfCard(
        id=uuid.uuid4(),
        session_id=confirmed_session.id,
        card_kind=SHELF_CARD_KIND_LORE,
        lore_entry_id=uuid.uuid4(),
        snapshot={"kind": "lore", "title": "Gone", "entry_type": "npc"},
        created_by=gm_user.id,
    )
    with patch(
        "app.services.shelf_service._card_on_shelf",
        AsyncMock(return_value=card),
    ):
        try:
            await shelf_service.promote_card(db, confirmed_session, card.id, gm_user.id)
        except shelf_service.PromoteBlocked as exc:
            assert str(exc) == "This wiki card's entry no longer exists."
            assert exc.entry_id is None
        else:
            raise AssertionError("expected PromoteBlocked")


async def test_promote_folds_tonight_notes_into_entry(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """A card's tonight-notes are folded into the promoted entry (#247)."""
    gen = await results_svc.create_result(
        db,
        campaign_id=campaign.id,
        tool_id="instant_npc",
        params={},
        status=GENERATION_STATUS_READY,
        output={"name": "Vex", "occupation": "fence"},
    )
    add = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf",
        json={"card_kind": "generation", "generation_result_id": str(gen.id)},
    )
    card_id = add.json()["id"]
    note = "Betrayed the party in the sewers."
    await gm_client.patch(
        f"/api/sessions/{confirmed_session.id}/shelf/{card_id}",
        json={"tonight_notes": note},
    )

    with patch("app.services.draft_service._enqueue_llm_task"):
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/shelf/{card_id}/promote"
        )
    assert resp.status_code == 200, resp.text
    entry = await db.get(LoreEntry, uuid.UUID(resp.json()["entry_id"]))
    # The stub carries the tonight-notes so the wiki gets the GM's session notes,
    # not just the card content — and they survive a discarded draft.
    assert note in (entry.body or "")
