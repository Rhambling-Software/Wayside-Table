"""Printing a handout (#1554): only what the players were shown, GM-only."""

from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.session import Session
from app.models.shelf_card import ShelfCard
from app.models.shelf_reveal import ShelfReveal

NOW = datetime.now(timezone.utc)


def url(session: Session) -> str:
    return f"/api/sessions/{session.id}/handouts/print"


async def _reveals(db: AsyncSession, session: Session) -> list[ShelfReveal]:
    rows = [
        ShelfReveal(
            session_id=session.id,
            title="Odile's letter",
            player_text="Come alone.",
            targets=["players"],
            revealed_at=NOW - timedelta(minutes=5),
        ),
        ShelfReveal(
            session_id=session.id,
            title="Surveyor's Warrant",
            player_text="Signed and sealed.",
            targets=["players"],
            revealed_at=NOW - timedelta(minutes=10),
        ),
        ShelfReveal(
            session_id=session.id,
            title="Taken back",
            player_text="Not this.",
            targets=["players"],
            revealed_at=NOW - timedelta(minutes=1),
            revoked_at=NOW,
        ),
    ]
    db.add_all(rows)
    await db.flush()
    return rows


async def test_all_of_a_sessions_handouts_print_in_the_order_shown(
    gm_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    await _reveals(db, confirmed_session)
    r = await gm_client.get(url(confirmed_session))
    assert r.status_code == 200, r.text
    body = r.json()
    assert [h["title"] for h in body["handouts"]] == [
        "Surveyor's Warrant",
        "Odile's letter",
    ]
    assert set(body["handouts"][0]) == {"id", "kind", "title", "player_text"}
    assert body["session_number"] == confirmed_session.number
    assert body["campaign_name"]


async def test_one_reveal_prints_and_one_of_another_session_doesnt(
    gm_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    rows = await _reveals(db, confirmed_session)
    r = await gm_client.get(url(confirmed_session), params={"reveal": str(rows[0].id)})
    assert [h["title"] for h in r.json()["handouts"]] == ["Odile's letter"]
    taken = await gm_client.get(
        url(confirmed_session), params={"reveal": str(rows[2].id)}
    )
    assert taken.status_code == 404


async def test_a_card_prints_its_player_text_only(
    gm_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    card = ShelfCard(
        session_id=confirmed_session.id,
        card_kind="note",
        snapshot={"title": "Bank floor plan", "gm_notes": "the vault is fake"},
        position={},
        player_text="A marble lobby.",
    )
    blank = ShelfCard(
        session_id=confirmed_session.id,
        card_kind="note",
        snapshot={"title": "x"},
        position={},
    )
    db.add_all([card, blank])
    await db.flush()
    r = await gm_client.get(url(confirmed_session), params={"card": str(card.id)})
    assert r.status_code == 200
    assert r.json()["handouts"] == [
        {
            "id": str(card.id),
            "kind": "handout",
            "title": "Bank floor plan",
            "player_text": "A marble lobby.",
        }
    ]
    assert "fake" not in r.text
    none = await gm_client.get(url(confirmed_session), params={"card": str(blank.id)})
    assert (
        none.status_code == 409 and "nothing for the players" in none.json()["detail"]
    )


async def test_a_player_cant_print(
    player_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    await _reveals(db, confirmed_session)
    r = await player_client.get(url(confirmed_session))
    assert r.status_code in (403, 404)


async def test_nothing_shown_is_404(gm_client: AsyncClient, confirmed_session: Session):
    r = await gm_client.get(url(confirmed_session))
    assert r.status_code == 404
