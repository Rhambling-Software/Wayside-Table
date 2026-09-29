"""Rules' "Make it ours" (lane 8 PR 5, #734, §3.8, §3.10, IS-068, IS-123).

A new campaign page that starts from a rules-pack entry and keeps a link
back, so the page can say "Based on Marsh viper".
"""

from __future__ import annotations

import uuid

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.lore_entry import LoreEntry
from tests.test_reference_search import make_entry, make_pack

ROUTE = "/api/reference/{entry_id}/make-ours"


async def test_a_gm_can_make_a_rules_entry_ours(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    pack = await make_pack(db, key="emberhollow-bestiary")
    entry = await make_entry(
        db, pack, slug="marsh-viper", name="Marsh viper", summary="A pit viper."
    )
    await db.commit()

    response = await gm_client.post(
        ROUTE.format(entry_id=entry.id),
        json={"campaign_id": str(campaign.id), "title": "Marsh viper"},
    )
    assert response.status_code == 201, response.text
    lore_entry_id = uuid.UUID(response.json()["lore_entry_id"])

    made = (
        await db.execute(select(LoreEntry).where(LoreEntry.id == lore_entry_id))
    ).scalar_one()
    assert made.title == "Marsh viper"
    assert made.source_reference_entry_id == entry.id
    # D166: a page from a Prep-adjacent tool starts GMs-only.
    assert made.audience_kind == "gm"
    assert made.campaign_id == campaign.id

    # IS-123: the page says which rules entry it came from (#916).
    page = await gm_client.get(f"/api/campaigns/{campaign.id}/lore/{lore_entry_id}")
    assert page.status_code == 200, page.text
    assert page.json()["entry"]["source_reference_entry_id"] == str(entry.id)


async def test_a_player_cannot_make_it_ours(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
):
    pack = await make_pack(db, key="emberhollow-bestiary")
    entry = await make_entry(db, pack, slug="marsh-viper", name="Marsh viper")
    await db.commit()

    response = await player_client.post(
        ROUTE.format(entry_id=entry.id),
        json={"campaign_id": str(campaign_with_player.id), "title": "Marsh viper"},
    )
    assert response.status_code == 403


async def test_an_unknown_entry_is_404(gm_client: AsyncClient, campaign: Campaign):
    response = await gm_client.post(
        ROUTE.format(entry_id=uuid.uuid4()),
        json={"campaign_id": str(campaign.id), "title": "Nothing"},
    )
    assert response.status_code == 404
