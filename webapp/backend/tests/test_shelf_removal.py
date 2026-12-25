"""Taking a card off the shelf, and the undo (D12, TB-033, TB-060; lane 5 PR 2).

A carried card taken off a shelf used to come back within 20 seconds:
``DELETE`` hard-deleted it, and the next ``GET /shelf`` found an active pin
covering the session with no card on it, so ``reconcile_pins`` made the card
again. The sweep's "Let it go" is the same ``DELETE``, so it had the same bug.

Removal is now a soft delete (``shelf_cards.removed_at``). A removed card is
off the shelf everywhere the shelf is read, still counts as the pin's card on
that session (so the pin never brings it back), and ``POST …/restore`` puts it
back exactly as it was, which is D12's undo.
"""

import uuid
from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.generation_result import GENERATION_STATUS_READY
from app.models.lore_entry import LoreEntry, LoreType
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.shelf_card import ShelfCard
from app.models.user import User
from app.services import generation_result_service as results_svc
from app.services import shelf_service

BASE = datetime.now(timezone.utc)


def _session(campaign: Campaign, gm_user: User, *, days: int, title: str) -> Session:
    return Session(
        campaign_id=campaign.id,
        title=title,
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=BASE + timedelta(days=days),
        created_by=gm_user.id,
    )


async def _three_sessions(
    db: AsyncSession, campaign: Campaign, gm_user: User
) -> tuple[Session, Session, Session]:
    a = _session(campaign, gm_user, days=1, title="The ferry")
    b = _session(campaign, gm_user, days=8, title="Low tide")
    c = _session(campaign, gm_user, days=15, title="The split key")
    db.add_all([a, b, c])
    await db.flush()
    return a, b, c


async def _entry(db: AsyncSession, campaign: Campaign, gm_user: User, title: str):
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title=title,
        body=f"{title} keeps the ferry-house.",
        summary=f"{title}, who keeps the ferry-house.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()
    return entry


def _shelf_url(session: Session) -> str:
    return f"/api/sessions/{session.id}/shelf"


async def _shelf(client: AsyncClient, session: Session) -> dict[str, dict]:
    resp = await client.get(_shelf_url(session))
    assert resp.status_code == 200
    return {c["id"]: c for c in resp.json()}


async def _add_lore(client: AsyncClient, session: Session, entry: LoreEntry) -> dict:
    resp = await client.post(
        _shelf_url(session),
        json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
    )
    assert resp.status_code == 201
    return resp.json()


async def _carried(
    client: AsyncClient, origin: Session, later: Session, entry: LoreEntry
) -> str:
    """Pin *entry*'s card on *origin*; return the card it becomes on *later*."""
    card = await _add_lore(client, origin, entry)
    assert (
        await client.post(f"{_shelf_url(origin)}/{card['id']}/pin")
    ).status_code == 200
    later_cards = await _shelf(client, later)
    (carried,) = [
        c for c in later_cards.values() if c["lore_entry_id"] == str(entry.id)
    ]
    assert carried["pinned"] is True
    return carried["id"]


# ── The bug ───────────────────────────────────────────────────────────────────


async def test_a_carried_card_taken_off_the_shelf_stays_gone(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """The regression: remove a carried card, reconcile, and it stays gone."""
    a, b, c = await _three_sessions(db, campaign, gm_user)
    entry = await _entry(db, campaign, gm_user, "Old Maribel")
    carried_id = await _carried(gm_client, a, b, entry)

    resp = await gm_client.delete(f"{_shelf_url(b)}/{carried_id}")
    assert resp.status_code == 204

    # The page polls every 20 seconds; each poll reconciles the pins. The bug
    # made a *new* card for the entry, so look for the entry, not the id.
    for _ in range(3):
        assert await _shelf(gm_client, b) == {}
    session_b = await db.get(Session, b.id)
    await shelf_service.reconcile_pins(db, session_b)
    assert await _shelf(gm_client, b) == {}

    # Only this shelf lost it: the pin still carries it to later sessions.
    assert [x["lore_entry_id"] for x in (await _shelf(gm_client, c)).values()] == [
        str(entry.id)
    ]
    assert len(await _shelf(gm_client, a)) == 1


async def test_a_carried_generated_card_let_go_in_the_sweep_stays_gone(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """The sweep's "Let it go" is the same removal, for any kind of card."""
    a, b, _c = await _three_sessions(db, campaign, gm_user)
    gen = await results_svc.create_result(
        db,
        campaign_id=campaign.id,
        tool_id="names",
        params={},
        status=GENERATION_STATUS_READY,
        output={"title": "Ferry names", "options": []},
    )
    added = await gm_client.post(
        _shelf_url(a),
        json={"card_kind": "generation", "generation_result_id": str(gen.id)},
    )
    card_id = added.json()["id"]
    await gm_client.post(f"{_shelf_url(a)}/{card_id}/pin")
    (carried_id,) = (await _shelf(gm_client, b)).keys()

    assert (await gm_client.delete(f"{_shelf_url(b)}/{carried_id}")).status_code == 204
    assert await _shelf(gm_client, b) == {}
    assert await _shelf(gm_client, b) == {}


# ── The undo ──────────────────────────────────────────────────────────────────


async def test_restore_puts_the_card_back_as_it_was(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    a, b, _c = await _three_sessions(db, campaign, gm_user)
    entry = await _entry(db, campaign, gm_user, "Old Maribel")
    carried_id = await _carried(gm_client, a, b, entry)
    scene = await gm_client.post(
        f"/api/campaigns/{campaign.id}/scenes", json={"name": "The ferry-house"}
    )
    await gm_client.patch(
        f"{_shelf_url(b)}/{carried_id}",
        json={
            "position": {"x": 120, "y": 40, "w": 240, "h": 160},
            "tonight_notes": "She lies about the tide.",
            "scene_id": scene.json()["id"],
            "player_text": "An old woman with a lantern.",
        },
    )
    before = (await _shelf(gm_client, b))[carried_id]

    await gm_client.delete(f"{_shelf_url(b)}/{carried_id}")
    resp = await gm_client.post(f"{_shelf_url(b)}/{carried_id}/restore")
    assert resp.status_code == 200
    restored = resp.json()

    for key in (
        "id",
        "card_kind",
        "lore_entry_id",
        "position",
        "tonight_notes",
        "scene_id",
        "scene",
        "player_text",
        "pinned",
        "pin_origin_session_id",
    ):
        assert restored[key] == before[key], key
    shelf = await _shelf(gm_client, b)
    assert list(shelf) == [carried_id]


async def test_restoring_a_card_on_the_shelf_changes_nothing(
    gm_client: AsyncClient, confirmed_session: Session
):
    added = await gm_client.post(
        _shelf_url(confirmed_session), json={"card_kind": "note", "title": "Tide"}
    )
    card_id = added.json()["id"]

    resp = await gm_client.post(f"{_shelf_url(confirmed_session)}/{card_id}/restore")
    assert resp.status_code == 200
    assert resp.json()["id"] == card_id
    assert list(await _shelf(gm_client, confirmed_session)) == [card_id]


async def test_removing_twice_is_fine_and_an_unknown_card_is_a_404(
    gm_client: AsyncClient, confirmed_session: Session
):
    added = await gm_client.post(
        _shelf_url(confirmed_session), json={"card_kind": "note"}
    )
    url = f"{_shelf_url(confirmed_session)}/{added.json()['id']}"
    assert (await gm_client.delete(url)).status_code == 204
    assert (await gm_client.delete(url)).status_code == 204

    unknown = f"{_shelf_url(confirmed_session)}/{uuid.uuid4()}"
    assert (await gm_client.delete(unknown)).status_code == 404
    assert (await gm_client.post(f"{unknown}/restore")).status_code == 404


async def test_a_card_is_restored_only_on_its_own_session(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    a, b, _c = await _three_sessions(db, campaign, gm_user)
    added = await gm_client.post(_shelf_url(a), json={"card_kind": "note"})
    card_id = added.json()["id"]
    await gm_client.delete(f"{_shelf_url(a)}/{card_id}")

    resp = await gm_client.post(f"{_shelf_url(b)}/{card_id}/restore")
    assert resp.status_code == 404
    assert resp.json() == {
        "detail": "Wayside Table can't find that shelf card. Check the link and try again."
    }


async def test_removing_and_restoring_are_the_gms(
    player_client: AsyncClient,
    db: AsyncSession,
    confirmed_session: Session,
    campaign_with_player: Campaign,
):
    # One signed-in client per test: the auth override is app-wide.
    on_shelf = ShelfCard(
        session_id=confirmed_session.id, card_kind="note", snapshot={}, position={}
    )
    removed = ShelfCard(
        session_id=confirmed_session.id,
        card_kind="note",
        snapshot={},
        position={},
        removed_at=BASE,
    )
    db.add_all([on_shelf, removed])
    await db.flush()
    base = _shelf_url(confirmed_session)

    assert (await player_client.delete(f"{base}/{on_shelf.id}")).status_code == 403
    assert (await player_client.post(f"{base}/{removed.id}/restore")).status_code == 403


# ── A removed card is off the shelf everywhere ────────────────────────────────


async def test_a_removed_card_cant_be_changed_until_it_is_restored(
    gm_client: AsyncClient, confirmed_session: Session
):
    added = await gm_client.post(
        _shelf_url(confirmed_session), json={"card_kind": "note", "title": "Tide"}
    )
    url = f"{_shelf_url(confirmed_session)}/{added.json()['id']}"
    await gm_client.delete(url)

    assert (await gm_client.patch(url, json={"tonight_notes": "x"})).status_code == 404
    assert (await gm_client.post(f"{url}/pin")).status_code == 404
    assert (await gm_client.post(f"{url}/unpin")).status_code == 404
    assert (
        await gm_client.post(f"{url}/reveal", json={"player_text": "Hello."})
    ).status_code == 404
    assert (await gm_client.post(f"{url}/promote")).status_code == 404

    await gm_client.post(f"{url}/restore")
    assert (await gm_client.patch(url, json={"tonight_notes": "x"})).status_code == 200


async def test_adding_a_removed_wiki_entry_again_brings_the_same_card_back(
    gm_client: AsyncClient,
    db: AsyncSession,
    confirmed_session: Session,
    campaign: Campaign,
    gm_user: User,
):
    """One wiki card per session: the removed card is still that one card."""
    entry = await _entry(db, campaign, gm_user, "Old Maribel")
    first = await _add_lore(gm_client, confirmed_session, entry)
    await gm_client.patch(
        f"{_shelf_url(confirmed_session)}/{first['id']}",
        json={"tonight_notes": "She lies about the tide."},
    )
    await gm_client.delete(f"{_shelf_url(confirmed_session)}/{first['id']}")

    again = await _add_lore(gm_client, confirmed_session, entry)
    assert again["id"] == first["id"]
    assert again["tonight_notes"] == "She lies about the tide."
    assert list(await _shelf(gm_client, confirmed_session)) == [first["id"]]


async def test_a_removed_card_is_not_counted(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """Tonight's scene counts, This week's prep count and the cold open's
    carried count all read the shelf as it is."""
    a, b, _c = await _three_sessions(db, campaign, gm_user)
    entry = await _entry(db, campaign, gm_user, "Old Maribel")
    carried_id = await _carried(gm_client, a, b, entry)
    scene = (
        await gm_client.post(
            f"/api/campaigns/{campaign.id}/scenes", json={"name": "The ferry-house"}
        )
    ).json()
    await gm_client.patch(
        f"{_shelf_url(b)}/{carried_id}", json={"scene_id": scene["id"]}
    )
    cold = await gm_client.get(f"{_shelf_url(b)}/cold-open")
    assert cold.json()["carried_count"] == 1

    await gm_client.delete(f"{_shelf_url(b)}/{carried_id}")

    scenes = await gm_client.get(
        f"/api/campaigns/{campaign.id}/scenes", params={"session_id": str(b.id)}
    )
    assert scenes.json()[0]["card_count"] == 0
    cold = await gm_client.get(f"{_shelf_url(b)}/cold-open")
    assert cold.json()["carried_count"] == 0

    # This week counts the next session's cards: a's.
    (only,) = (await _shelf(gm_client, a)).keys()
    await gm_client.delete(f"{_shelf_url(a)}/{only}")
    week = await gm_client.get(f"/api/campaigns/{campaign.id}/this-week")
    assert week.json()["gm"]["prep"]["shelf_cards"] == 0


async def test_a_removed_card_is_not_copied_nor_copied_over(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    a, b, _c = await _three_sessions(db, campaign, gm_user)
    kept = await _entry(db, campaign, gm_user, "Old Maribel")
    dropped = await _entry(db, campaign, gm_user, "The ferryman")
    removed_here = await _entry(db, campaign, gm_user, "Quill")
    await _add_lore(gm_client, a, kept)
    dropped_card = await _add_lore(gm_client, a, dropped)
    await gm_client.delete(f"{_shelf_url(a)}/{dropped_card['id']}")
    await _add_lore(gm_client, a, removed_here)
    on_b = await _add_lore(gm_client, b, removed_here)
    await gm_client.delete(f"{_shelf_url(b)}/{on_b['id']}")

    resp = await gm_client.post(f"{_shelf_url(b)}/copy-from/{a.id}")
    assert resp.status_code == 200
    # A card the GM took off *this* shelf is not put back by a bulk copy.
    assert [c["lore_entry_id"] for c in resp.json()] == [str(kept.id)]


async def test_a_reveal_outlives_the_removal_of_its_card(
    gm_client: AsyncClient, confirmed_session: Session
):
    """What the table was shown stays shown (``/revealed`` is every member's,
    the GM's included) until the GM takes the reveal down."""
    added = await gm_client.post(
        _shelf_url(confirmed_session), json={"card_kind": "note", "title": "Tide"}
    )
    url = f"{_shelf_url(confirmed_session)}/{added.json()['id']}"
    shown = await gm_client.post(
        f"{url}/reveal", json={"player_text": "The water is rising."}
    )
    assert shown.status_code == 201

    await gm_client.delete(url)

    revealed = await gm_client.get(f"/api/sessions/{confirmed_session.id}/revealed")
    assert [r["player_text"] for r in revealed.json()] == ["The water is rising."]
    assert revealed.json()[0]["shelf_card_id"] == added.json()["id"]

    restored = await gm_client.post(f"{url}/restore")
    assert restored.json()["revealed"] is True


async def test_completing_a_session_does_not_harvest_a_removed_cards_notes(
    gm_client: AsyncClient,
    db: AsyncSession,
    confirmed_session: Session,
    campaign: Campaign,
    gm_user: User,
):
    entry = await _entry(db, campaign, gm_user, "Old Maribel")
    card = await _add_lore(gm_client, confirmed_session, entry)
    url = f"{_shelf_url(confirmed_session)}/{card['id']}"
    await gm_client.patch(url, json={"tonight_notes": "Not canon after all."})
    await gm_client.delete(url)

    session = await db.get(Session, confirmed_session.id)
    await shelf_service.harvest_notes_on_complete(db, session)

    await db.refresh(entry)
    assert "Not canon after all." not in entry.body


async def test_removal_keeps_the_row(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session: Session
):
    added = await gm_client.post(
        _shelf_url(confirmed_session), json={"card_kind": "note"}
    )
    card_id = uuid.UUID(added.json()["id"])
    await gm_client.delete(f"{_shelf_url(confirmed_session)}/{card_id}")

    card = await db.scalar(
        select(ShelfCard)
        .where(ShelfCard.id == card_id)
        .execution_options(populate_existing=True)
    )
    assert card is not None
    assert card.removed_at is not None


async def test_the_shelf_does_not_read_every_sessions_transcript(
    db: AsyncSession, campaign: Campaign, gm_user: User
):
    await _three_sessions(db, campaign, gm_user)

    _, by_id = await shelf_service.timeline(db, campaign.id)

    assert len(by_id) == 3
    assert not any(hasattr(s, "transcript") for s in by_id.values())
