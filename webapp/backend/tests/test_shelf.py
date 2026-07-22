"""Tests for the Session Reference Shelf endpoints (#239).

Covers adding generation/lore cards (with their captured snapshot), updating
position/tonight-notes/scene, deleting, the GM-only boundary, 404s for an
unknown session or card, and the 422 validation guards (missing source id on
create, and a source belonging to a different campaign than the session).
"""

import uuid

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.generation_result import GENERATION_STATUS_READY
from app.models.lore_entry import LoreEntry, LoreType
from app.models.session import Session
from app.models.user import User
from app.services import generation_result_service as results_svc

_NAMES = [
    {"name": "Blackwake", "description": "A drowned smuggler's cove."},
    {"name": "Saltreach", "description": ""},
]


# ── Add a generation card ───────────────────────────────────────────────────────


async def test_add_generation_card_and_list(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
):
    gen = await results_svc.create_result(
        db,
        campaign_id=campaign.id,
        tool_id="names",
        params={"category": "settlement"},
        status=GENERATION_STATUS_READY,
        output={"title": "Blackwake Cove", "options": _NAMES},
    )

    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf",
        json={"card_kind": "generation", "generation_result_id": str(gen.id)},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["snapshot"]["kind"] == "generation"
    assert body["snapshot"]["title"]
    assert body["generation_result_id"] == str(gen.id)

    list_resp = await gm_client.get(f"/api/sessions/{confirmed_session.id}/shelf")
    assert list_resp.status_code == 200
    cards = list_resp.json()
    assert len(cards) == 1
    assert cards[0]["id"] == body["id"]


# ── Add a lore card ─────────────────────────────────────────────────────────────


async def test_add_lore_card(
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
        body="A retired sailor who now runs the harbourside tavern.",
        summary="Retired sailor turned tavernkeeper.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["snapshot"]["kind"] == "lore"
    assert body["snapshot"]["title"] == entry.title
    assert "summary" in body["snapshot"]


# ── Update ───────────────────────────────────────────────────────────────────────


async def test_update_card(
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
        body="A retired sailor who now runs the harbourside tavern.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    create_resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
    )
    card_id = create_resp.json()["id"]

    resp = await gm_client.patch(
        f"/api/sessions/{confirmed_session.id}/shelf/{card_id}",
        json={
            "position": {"x": 3, "y": 4},
            "tonight_notes": "agreed to guide the party",
            "scene": "Ambush",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["position"] == {"x": 3, "y": 4}
    assert body["tonight_notes"] == "agreed to guide the party"
    assert body["scene"] == "Ambush"


# ── Delete ───────────────────────────────────────────────────────────────────────


async def test_delete_card(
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
        body="A retired sailor who now runs the harbourside tavern.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    create_resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
    )
    card_id = create_resp.json()["id"]

    del_resp = await gm_client.delete(
        f"/api/sessions/{confirmed_session.id}/shelf/{card_id}"
    )
    assert del_resp.status_code == 204

    list_resp = await gm_client.get(f"/api/sessions/{confirmed_session.id}/shelf")
    assert list_resp.json() == []


# ── GM-only boundary ─────────────────────────────────────────────────────────────


async def test_shelf_is_gm_only(
    player_client: AsyncClient,
    confirmed_session: Session,
    campaign_with_player: Campaign,
):
    get_resp = await player_client.get(f"/api/sessions/{confirmed_session.id}/shelf")
    assert get_resp.status_code == 403

    post_resp = await player_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf",
        json={"card_kind": "note"},
    )
    assert post_resp.status_code == 403


# ── 404s ─────────────────────────────────────────────────────────────────────────


async def test_shelf_404s(gm_client: AsyncClient, confirmed_session: Session):
    unknown_session_id = uuid.uuid4()
    resp = await gm_client.get(f"/api/sessions/{unknown_session_id}/shelf")
    assert resp.status_code == 404

    unknown_card_id = uuid.uuid4()
    patch_resp = await gm_client.patch(
        f"/api/sessions/{confirmed_session.id}/shelf/{unknown_card_id}",
        json={"scene": "Ambush"},
    )
    assert patch_resp.status_code == 404

    delete_resp = await gm_client.delete(
        f"/api/sessions/{confirmed_session.id}/shelf/{unknown_card_id}"
    )
    assert delete_resp.status_code == 404


# ── 422 validation ───────────────────────────────────────────────────────────────


async def test_add_generation_card_missing_id_is_422(
    gm_client: AsyncClient, confirmed_session: Session
):
    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf",
        json={"card_kind": "generation"},
    )
    assert resp.status_code == 422


async def test_add_card_cross_campaign_generation_is_422(
    gm_client: AsyncClient,
    confirmed_session: Session,
    db: AsyncSession,
):
    other_campaign = Campaign(name="Other Campaign", game_system="D&D 5e")
    db.add(other_campaign)
    await db.flush()

    gen = await results_svc.create_result(
        db,
        campaign_id=other_campaign.id,
        tool_id="names",
        params={},
        status=GENERATION_STATUS_READY,
        output={"options": _NAMES},
    )

    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf",
        json={"card_kind": "generation", "generation_result_id": str(gen.id)},
    )
    assert resp.status_code == 422
