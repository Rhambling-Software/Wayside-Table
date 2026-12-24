"""Pinning again puts back what unpinning took off the later shelves (#1597).

Unpin used to delete the cards the pin had put on later sessions' shelves, with
the notes, scenes and creature hit points on them, while the page offered an
undo that only made empty ones. The cards are kept off the shelf now
(``shelf_cards.off_with_pin``) and come back with the pin. A card the GM took
off themselves still stays off, however often the pin comes and goes.
"""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.generation_result import GENERATION_STATUS_READY
from app.models.shelf_card import ShelfCard
from app.models.user import User
from app.services import generation_result_service as results_svc
from app.services import shelf_service
from tests.test_shelf_removal import (
    _add_lore,
    _entry,
    _shelf,
    _shelf_url,
    _three_sessions,
)


async def _card(client, db, campaign, gm_user, session, kind: str) -> dict:
    if kind == "lore":
        entry = await _entry(db, campaign, gm_user, "Old Maribel")
        return await _add_lore(client, session, entry)
    if kind == "note":
        body = {"card_kind": "note", "title": "The tide", "text": "It turns at nine."}
    else:
        run = await results_svc.create_result(
            db,
            campaign_id=campaign.id,
            tool_id="names",
            params={},
            created_by=gm_user.id,
            status=GENERATION_STATUS_READY,
            output={"title": "Ferry names", "options": []},
        )
        body = {"card_kind": "generation", "generation_result_id": str(run.id)}
    resp = await client.post(_shelf_url(session), json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _toggle(client: AsyncClient, session, card_id: str, how: str) -> None:
    resp = await client.post(f"{_shelf_url(session)}/{card_id}/{how}")
    assert resp.status_code == 200, resp.text


@pytest.mark.parametrize("kind", ["lore", "note", "generation"])
async def test_pinning_again_brings_the_later_cards_back_as_they_were(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    kind: str,
):
    a, b, c = await _three_sessions(db, campaign, gm_user)
    card = await _card(gm_client, db, campaign, gm_user, a, kind)
    await _toggle(gm_client, a, card["id"], "pin")
    (on_b,) = await _shelf(gm_client, b)
    (on_c,) = await _shelf(gm_client, c)
    noted = await gm_client.patch(
        f"{_shelf_url(b)}/{on_b}", json={"tonight_notes": "She lies about the key."}
    )
    assert noted.status_code == 200

    await _toggle(gm_client, a, card["id"], "unpin")
    assert await _shelf(gm_client, b) == {}
    assert await _shelf(gm_client, c) == {}

    await _toggle(gm_client, a, card["id"], "pin")
    back = await _shelf(gm_client, b)
    assert list(back) == [on_b]
    assert back[on_b]["tonight_notes"] == "She lies about the key."
    assert back[on_b]["pinned"] is True
    assert list(await _shelf(gm_client, c)) == [on_c]


async def test_a_card_the_gm_took_off_stays_off_when_the_pin_comes_back(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    a, b, c = await _three_sessions(db, campaign, gm_user)
    card = await _card(gm_client, db, campaign, gm_user, a, "note")
    await _toggle(gm_client, a, card["id"], "pin")
    (on_b,) = await _shelf(gm_client, b)
    await gm_client.delete(f"{_shelf_url(b)}/{on_b}")

    for _ in range(2):
        await _toggle(gm_client, a, card["id"], "unpin")
        await _toggle(gm_client, a, card["id"], "pin")

    assert await _shelf(gm_client, b) == {}
    assert len(await _shelf(gm_client, c)) == 1


async def test_a_pages_notes_are_copied_to_it_once(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Unpin copies them to the page's GM notes. Later ones still get there."""
    a, b, _c = await _three_sessions(db, campaign, gm_user)
    entry = await _entry(db, campaign, gm_user, "Old Maribel")
    card = await _add_lore(gm_client, a, entry)
    await _toggle(gm_client, a, card["id"], "pin")
    (on_b,) = await _shelf(gm_client, b)
    url = f"{_shelf_url(b)}/{on_b}"
    await gm_client.patch(url, json={"tonight_notes": "She lies."})

    for _ in range(2):
        await _toggle(gm_client, a, card["id"], "unpin")
        await _toggle(gm_client, a, card["id"], "pin")
        await _shelf(gm_client, b)
    await db.refresh(entry)
    assert entry.body.count("She lies.") == 1

    await gm_client.patch(url, json={"tonight_notes": "She owns the boat."})
    await shelf_service.harvest_notes_on_complete(db, b)
    await db.flush()
    await db.refresh(entry)
    assert entry.body.count("She owns the boat.") == 1
    assert entry.body.count("She lies.") == 1


async def test_adding_the_page_by_hand_makes_the_card_the_gms_own(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    a, b, _c = await _three_sessions(db, campaign, gm_user)
    entry = await _entry(db, campaign, gm_user, "Old Maribel")
    card = await _add_lore(gm_client, a, entry)
    await _toggle(gm_client, a, card["id"], "pin")
    (on_b,) = await _shelf(gm_client, b)
    await _toggle(gm_client, a, card["id"], "unpin")

    added = await _add_lore(gm_client, b, entry)

    assert added["id"] == on_b
    shown = await _shelf(gm_client, b)
    assert shown[on_b]["pinned"] is False


async def test_copying_a_shelf_brings_back_a_card_its_pin_took_off(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    a, b, _c = await _three_sessions(db, campaign, gm_user)
    entry = await _entry(db, campaign, gm_user, "Old Maribel")
    card = await _add_lore(gm_client, a, entry)
    await _toggle(gm_client, a, card["id"], "pin")
    (on_b,) = await _shelf(gm_client, b)
    await _toggle(gm_client, a, card["id"], "unpin")

    resp = await gm_client.post(f"{_shelf_url(b)}/copy-from/{a.id}")

    assert [x["id"] for x in resp.json()] == [on_b]


async def test_planning_counts_the_cards_that_will_come_back(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    a, b, c = await _three_sessions(db, campaign, gm_user)
    card = await _card(gm_client, db, campaign, gm_user, a, "note")
    await _toggle(gm_client, a, card["id"], "pin")
    await _shelf(gm_client, b)
    await _toggle(gm_client, a, card["id"], "unpin")
    counts = await shelf_service.shelf_counts(db, campaign.id, [b.id, c.id])
    assert [counts[b.id], counts[c.id]] == [0, 0]

    # Before anyone opens b's shelf again, which is what puts the card back.
    await _toggle(gm_client, a, card["id"], "pin")
    counts = await shelf_service.shelf_counts(db, campaign.id, [b.id, c.id])
    assert [counts[b.id], counts[c.id]] == [1, 1]


async def test_pinning_again_from_the_prep_sheet_brings_them_back(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    a, b, _c = await _three_sessions(db, campaign, gm_user)
    entry = await _entry(db, campaign, gm_user, "Old Maribel")
    card = await _add_lore(gm_client, a, entry)
    await _toggle(gm_client, a, card["id"], "pin")
    (on_b,) = await _shelf(gm_client, b)
    await gm_client.patch(f"{_shelf_url(b)}/{on_b}", json={"tonight_notes": "Lies."})
    pin_id = (await db.get(ShelfCard, uuid.UUID(card["id"]))).pin_id
    pins = f"/api/sessions/{a.id}/prep/pins/{pin_id}"

    assert (await gm_client.post(f"{pins}/unpin")).status_code == 200
    assert await _shelf(gm_client, b) == {}
    assert (await gm_client.post(f"{pins}/pin-again")).status_code == 200

    back = await _shelf(gm_client, b)
    assert back[on_b]["tonight_notes"] == "Lies."
    rows = await db.scalar(
        select(func.count()).select_from(ShelfCard).where(ShelfCard.session_id == b.id)
    )
    assert rows == 1
