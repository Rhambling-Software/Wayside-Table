"""Planning's story arcs (lane 6 PR 3, #732, IS-351, PR-019, PR-053).

* **Delete** is undone from a banner, not confirmed first (PR-019), so it is a
  soft delete, and ``POST …/arcs/{id}/restore`` is the Undo. A deleted arc is
  in no list and no prompt.
* **Reorder** (PR-053) moves an arc either way: ``PUT …/arcs/order`` takes the
  ids in their new order, which the keyboard's Move up and Move down send too.

Every name here is invented for this file.
"""

import uuid

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.campaign_arc import ArcStatus, CampaignArc


def _arcs(campaign: Campaign) -> str:
    return f"/api/campaigns/{campaign.id}/planning/arcs"


async def _three(db: AsyncSession, campaign: Campaign) -> list[CampaignArc]:
    arcs = [
        CampaignArc(
            campaign_id=campaign.id,
            title=title,
            status=ArcStatus.planned,
            sort_order=i,
            notes=f"Notes on {title.lower()}.",
        )
        for i, title in enumerate(
            ("The counted boats", "The half-drowned bell", "The weir-stones"), start=1
        )
    ]
    db.add_all(arcs)
    await db.flush()
    return arcs


async def _titles(client: AsyncClient, campaign: Campaign) -> list[str]:
    resp = await client.get(_arcs(campaign))
    assert resp.status_code == 200
    return [a["title"] for a in resp.json()]


# ── Delete, with an undo ─────────────────────────────────────────────────────


async def test_delete_leaves_the_arc_out_of_every_list(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    boats, bell, stones = await _three(db, campaign)

    resp = await gm_client.delete(f"{_arcs(campaign)}/{bell.id}")

    assert resp.status_code == 204
    assert await _titles(gm_client, campaign) == [
        "The counted boats",
        "The weir-stones",
    ]
    listed = await gm_client.get(_arcs(campaign))
    assert listed.headers["X-Total-Count"] == "2"
    planning = (await gm_client.get(f"/api/campaigns/{campaign.id}/planning")).json()
    assert [a["title"] for a in planning["arcs"]] == [
        "The counted boats",
        "The weir-stones",
    ]
    # Kept, for the Undo.
    await db.refresh(bell)
    assert bell.deleted_at is not None


async def test_undo_puts_it_back_where_it_was_with_its_notes(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    boats, bell, stones = await _three(db, campaign)
    await gm_client.delete(f"{_arcs(campaign)}/{bell.id}")

    resp = await gm_client.post(f"{_arcs(campaign)}/{bell.id}/restore")

    assert resp.status_code == 200, resp.text
    assert resp.json()["notes"] == "Notes on the half-drowned bell."
    assert resp.json()["deleted_at"] is None
    assert await _titles(gm_client, campaign) == [
        "The counted boats",
        "The half-drowned bell",
        "The weir-stones",
    ]


async def test_restoring_a_live_arc_changes_nothing(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    boats, *_ = await _three(db, campaign)
    resp = await gm_client.post(f"{_arcs(campaign)}/{boats.id}/restore")
    assert resp.status_code == 200
    assert resp.json()["title"] == "The counted boats"


async def test_a_deleted_arc_is_not_edited_and_deleting_again_is_harmless(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    _, bell, _ = await _three(db, campaign)
    await gm_client.delete(f"{_arcs(campaign)}/{bell.id}")

    edit = await gm_client.patch(
        f"{_arcs(campaign)}/{bell.id}", json={"title": "Rung again"}
    )
    assert edit.status_code == 404
    assert (await gm_client.delete(f"{_arcs(campaign)}/{bell.id}")).status_code == 204


async def test_a_missing_or_another_campaigns_arc_is_not_found(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user
):
    other = Campaign(name="Hollowmere", game_system="D&D 5e", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    (foreign, *_) = await _three(db, other)

    for arc_id in (foreign.id, uuid.uuid4()):
        assert (
            await gm_client.post(f"{_arcs(campaign)}/{arc_id}/restore")
        ).status_code == 404
        assert (
            await gm_client.delete(f"{_arcs(campaign)}/{arc_id}")
        ).status_code == 404


async def test_the_arc_suggester_is_not_told_about_a_deleted_arc(
    db: AsyncSession, campaign: Campaign
):
    from app.services.generation_service import arcs_context

    _, bell, _ = await _three(db, campaign)
    bell.deleted_at = bell.created_at
    await db.flush()

    context = await arcs_context(db, campaign.id)

    assert "The counted boats" in context
    assert "half-drowned bell" not in context


async def test_a_new_arc_goes_after_every_arc_deleted_or_not(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    """So an Undo never lands a restored arc on top of a newer one."""
    _, _, stones = await _three(db, campaign)
    await gm_client.delete(f"{_arcs(campaign)}/{stones.id}")

    made = await gm_client.post(_arcs(campaign), json={"title": "The toll-book"})

    assert made.status_code == 201
    assert made.json()["sort_order"] > stones.sort_order


# ── Reorder ──────────────────────────────────────────────────────────────────


async def test_reorder_moves_an_arc_either_way(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    boats, bell, stones = await _three(db, campaign)

    down = await gm_client.put(
        f"{_arcs(campaign)}/order",
        json={"ids": [str(bell.id), str(stones.id), str(boats.id)]},
    )
    assert down.status_code == 200, down.text
    assert [a["title"] for a in down.json()] == [
        "The half-drowned bell",
        "The weir-stones",
        "The counted boats",
    ]

    up = await gm_client.put(
        f"{_arcs(campaign)}/order",
        json={"ids": [str(boats.id), str(bell.id), str(stones.id)]},
    )
    assert [a["title"] for a in up.json()] == [
        "The counted boats",
        "The half-drowned bell",
        "The weir-stones",
    ]
    assert await _titles(gm_client, campaign) == [a["title"] for a in up.json()]


async def test_reorder_keeps_an_arc_it_was_not_told_about(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    """Another window added one, or deleted one, since this page loaded: the
    arcs named move, the new one keeps its place after them, and a deleted one
    stays deleted."""
    boats, bell, stones = await _three(db, campaign)
    await gm_client.delete(f"{_arcs(campaign)}/{boats.id}")

    resp = await gm_client.put(
        f"{_arcs(campaign)}/order", json={"ids": [str(stones.id), str(boats.id)]}
    )

    assert resp.status_code == 200
    assert [a["title"] for a in resp.json()] == [
        "The weir-stones",
        "The half-drowned bell",
    ]


async def test_reorder_refuses_what_is_not_this_campaigns(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user
):
    boats, bell, stones = await _three(db, campaign)
    other = Campaign(name="Hollowmere", game_system="D&D 5e", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    (foreign, *_) = await _three(db, other)

    for ids in (
        [str(boats.id), str(foreign.id)],
        [str(boats.id), str(uuid.uuid4())],
        [str(boats.id), str(boats.id), str(bell.id)],
    ):
        resp = await gm_client.put(f"{_arcs(campaign)}/order", json={"ids": ids})
        assert resp.status_code == 422, ids
    assert await _titles(gm_client, campaign) == [
        "The counted boats",
        "The half-drowned bell",
        "The weir-stones",
    ]


async def test_the_arcs_are_the_gms(
    player_client: AsyncClient, db: AsyncSession, campaign_with_player: Campaign
):
    (boats, *_) = await _three(db, campaign_with_player)
    base = _arcs(campaign_with_player)
    assert (
        await player_client.put(f"{base}/order", json={"ids": [str(boats.id)]})
    ).status_code == 403
    assert (await player_client.post(f"{base}/{boats.id}/restore")).status_code == 403
