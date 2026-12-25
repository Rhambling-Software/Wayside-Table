"""Tests for the Session Reference Shelf endpoints (#239, carry-forward #254).

Covers adding generation/lore cards (with their captured snapshot), updating
position/tonight-notes/scene, deleting, the GM-only boundary, 404s for an
unknown session or card, and the 422 validation guards (missing source id on
create, and a source belonging to a different campaign than the session).

Carry-forward coverage (#254): idempotent lore add, pin/unpin state, date-order
materialization across sessions, forward truncation + note migration on unpin,
live lore rendering on carried cards, cancelled sessions skipping carry-forward,
and the pin/unpin GM-only + 404 boundaries.

Lifecycle coverage (#254 PR 2): completion harvests wiki tonight-notes into
gm_notes (idempotently), cancellation prunes unused carried cards while keeping
manual/noted/origin cards, and the copy-from endpoint clones another session's
shelf onto this one.
"""

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.generation_result import GENERATION_STATUS_READY
from app.models.lore_entry import LoreEntry, LoreType
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.shelf_card import SHELF_CARD_KIND_LORE, ShelfCard
from app.models.user import User
from app.services import generation_result_service as results_svc
from app.services import shelf_service, wiki_text


def _gm_notes(entry: LoreEntry) -> str | None:
    """The page's GM notes: the ``:::gm`` block at the top of its text since
    lane 8, where the harvest writes."""
    return wiki_text.split_legacy(entry.body, foot=False).gm_notes


_NAMES = [
    {"name": "Blackwake", "description": "A drowned smuggler's cove."},
    {"name": "Saltreach", "description": ""},
]


def _make_session(
    campaign: Campaign,
    gm_user: User,
    *,
    when: datetime,
    title: str,
    status: SessionStatus = SessionStatus.confirmed,
) -> Session:
    """Build (unflushed) a direct-mode session at a specific confirmed_time,
    for tests that need explicit date ordering across several sessions."""
    return Session(
        campaign_id=campaign.id,
        title=title,
        scheduling_mode=SchedulingMode.direct,
        status=status,
        confirmed_time=when,
        created_by=gm_user.id,
    )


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


async def test_notes_somebody_else_changed_are_not_written_over(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """Two GMs writing on one card: the second is told, and sent the first
    one's notes (#1659)."""
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Old Maribel",
        body="A retired sailor.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()
    created = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
    )
    url = f"/api/sessions/{confirmed_session.id}/shelf/{created.json()['id']}"

    async def save(notes: str, **was):
        return await gm_client.patch(url, json={"tonight_notes": notes, **was})

    first = await save("Agreed to guide them.", tonight_notes_was="")
    assert first.status_code == 200, first.text

    late = await save("Asked for gold.", tonight_notes_was="")
    assert late.status_code == 409
    assert late.json()["card"]["tonight_notes"] == "Agreed to guide them."
    assert late.json()["detail"].startswith("Somebody else changed these notes")

    # The same save arriving twice is not a clash.
    again = await save("Agreed to guide them.", tonight_notes_was="")
    assert again.status_code == 200

    both = await save(
        "Agreed to guide them. Asked for gold.",
        tonight_notes_was="Agreed to guide them.",
    )
    assert both.status_code == 200
    # An older page doesn't say what it started from, and still saves.
    plain = await save("Left at dawn.")
    assert plain.status_code == 200
    assert plain.json()["tonight_notes"] == "Left at dawn."


# ── Scene packs (#244) ───────────────────────────────────────────────────────────


async def test_scene_is_stripped_and_cleared_by_empty_string(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """Blank clears the tag; omitting the field still means "leave unchanged"."""
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Harbour Watch",
        body="Keeps the peace along the docks.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    create_resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
    )
    card_id = create_resp.json()["id"]
    url = f"/api/sessions/{confirmed_session.id}/shelf/{card_id}"

    # Surrounding whitespace is trimmed, so " Docks" and "Docks" are one scene.
    resp = await gm_client.patch(url, json={"scene": "  Docks  "})
    assert resp.status_code == 200
    assert resp.json()["scene"] == "Docks"

    # Patching something else leaves the scene alone.
    resp = await gm_client.patch(url, json={"tonight_notes": "still tagged"})
    assert resp.status_code == 200
    assert resp.json()["scene"] == "Docks"

    # An empty string is the only way to take the card back out of its scene.
    resp = await gm_client.patch(url, json={"scene": ""})
    assert resp.status_code == 200
    assert resp.json()["scene"] is None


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
    other_campaign = Campaign(
        name="Other Campaign",
        game_system="D&D 5e",
        owner_id=confirmed_session.created_by,
    )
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


# ── Carry-forward pins (#254) ─────────────────────────────────────────────────


async def test_add_lore_card_twice_is_idempotent(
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

    first = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
    )
    second = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
    )
    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["id"] == second.json()["id"]

    list_resp = await gm_client.get(f"/api/sessions/{confirmed_session.id}/shelf")
    assert list_resp.status_code == 200
    cards = list_resp.json()
    assert len(cards) == 1
    assert cards[0]["lore_entry_id"] == str(entry.id)


async def test_pin_sets_state(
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

    add_resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
    )
    card_id = add_resp.json()["id"]
    assert add_resp.json()["pinned"] is False

    pin_resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/{card_id}/pin"
    )
    assert pin_resp.status_code == 200
    body = pin_resp.json()
    assert body["pinned"] is True
    assert body["pin_origin_session_id"] == str(confirmed_session.id)


async def test_carry_forward_by_date_order(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """A pin created on session A materializes onto every later session (by
    scheduled date), but not onto a session scheduled earlier than A."""
    base = datetime.now(timezone.utc)
    session_before = _make_session(
        campaign, gm_user, when=base + timedelta(days=1), title="Before"
    )
    session_a = _make_session(
        campaign, gm_user, when=base + timedelta(days=2), title="A"
    )
    session_b = _make_session(
        campaign, gm_user, when=base + timedelta(days=3), title="B"
    )
    session_c = _make_session(
        campaign, gm_user, when=base + timedelta(days=4), title="C"
    )
    db.add_all([session_before, session_a, session_b, session_c])
    await db.flush()

    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Carried NPC",
        body="Body text.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    add_resp = await gm_client.post(
        f"/api/sessions/{session_a.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
    )
    card_id = add_resp.json()["id"]
    pin_resp = await gm_client.post(f"/api/sessions/{session_a.id}/shelf/{card_id}/pin")
    assert pin_resp.status_code == 200

    for sess in (session_b, session_c):
        resp = await gm_client.get(f"/api/sessions/{sess.id}/shelf")
        assert resp.status_code == 200
        cards = resp.json()
        assert len(cards) == 1
        assert cards[0]["lore_entry_id"] == str(entry.id)
        assert cards[0]["pinned"] is True
        assert cards[0]["pin_origin_session_id"] == str(session_a.id)

    before_resp = await gm_client.get(f"/api/sessions/{session_before.id}/shelf")
    assert before_resp.status_code == 200
    assert before_resp.json() == []


async def test_unpin_truncates_forward_and_migrates_notes(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """Unpinning from session B ends the carry-forward interval there: C
    (materialized before the unpin) loses the card, A and B keep it, and any
    tonight-notes on the now-orphaned forward cards are swept into the wiki
    entry's gm_notes."""
    base = datetime.now(timezone.utc)
    session_a = _make_session(
        campaign, gm_user, when=base + timedelta(days=1), title="A"
    )
    session_b = _make_session(
        campaign, gm_user, when=base + timedelta(days=2), title="B"
    )
    session_c = _make_session(
        campaign, gm_user, when=base + timedelta(days=3), title="C"
    )
    db.add_all([session_a, session_b, session_c])
    await db.flush()

    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Notes NPC",
        body="Body text.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()
    entry_id = entry.id

    add_resp = await gm_client.post(
        f"/api/sessions/{session_a.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry_id)},
    )
    card_a_id = add_resp.json()["id"]
    pin_resp = await gm_client.post(
        f"/api/sessions/{session_a.id}/shelf/{card_a_id}/pin"
    )
    assert pin_resp.status_code == 200

    # Materialize the pin onto B and C before unpinning.
    b_resp = await gm_client.get(f"/api/sessions/{session_b.id}/shelf")
    assert len(b_resp.json()) == 1
    card_b_id = b_resp.json()[0]["id"]
    c_resp = await gm_client.get(f"/api/sessions/{session_c.id}/shelf")
    assert len(c_resp.json()) == 1
    card_c_id = c_resp.json()[0]["id"]

    # A note on the boundary session B stays on its shelf (it keeps the card;
    # its notes harvest at completion, not on unpin). A note on the dropped
    # future session C is swept into the entry's gm_notes.
    b_note = "Boundary note that should stay on B's shelf."
    c_note = "Agreed to guide the party through the mines."
    await gm_client.patch(
        f"/api/sessions/{session_b.id}/shelf/{card_b_id}",
        json={"tonight_notes": b_note},
    )
    await gm_client.patch(
        f"/api/sessions/{session_c.id}/shelf/{card_c_id}",
        json={"tonight_notes": c_note},
    )

    unpin_resp = await gm_client.post(
        f"/api/sessions/{session_b.id}/shelf/{card_b_id}/unpin"
    )
    assert unpin_resp.status_code == 200

    # C (after the boundary) loses the card; A and B keep theirs.
    c_after = await gm_client.get(f"/api/sessions/{session_c.id}/shelf")
    assert c_after.json() == []
    a_after = await gm_client.get(f"/api/sessions/{session_a.id}/shelf")
    assert len(a_after.json()) == 1
    b_after = await gm_client.get(f"/api/sessions/{session_b.id}/shelf")
    assert len(b_after.json()) == 1

    # The dropped card's note migrated to gm_notes; the boundary card's did not.
    refreshed_entry = await db.get(LoreEntry, entry_id)
    assert _gm_notes(refreshed_entry) is not None
    assert c_note in _gm_notes(refreshed_entry)
    assert b_note not in _gm_notes(refreshed_entry)


async def test_carried_lore_card_renders_live_content(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """A carried (materialized) lore card renders the *current* entry content,
    not a frozen snapshot from when the pin was created."""
    base = datetime.now(timezone.utc)
    session_a = _make_session(
        campaign, gm_user, when=base + timedelta(days=1), title="A"
    )
    session_b = _make_session(
        campaign, gm_user, when=base + timedelta(days=2), title="B"
    )
    db.add_all([session_a, session_b])
    await db.flush()

    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Live NPC",
        body="Body text.",
        summary="Original summary.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()
    entry_id = entry.id

    add_resp = await gm_client.post(
        f"/api/sessions/{session_a.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry_id)},
    )
    card_id = add_resp.json()["id"]
    pin_resp = await gm_client.post(f"/api/sessions/{session_a.id}/shelf/{card_id}/pin")
    assert pin_resp.status_code == 200

    b_resp = await gm_client.get(f"/api/sessions/{session_b.id}/shelf")
    assert b_resp.json()[0]["snapshot"]["summary"] == "Original summary."

    entry_row = await db.get(LoreEntry, entry_id)
    entry_row.summary = "Updated summary after session A."
    await db.flush()

    b_resp2 = await gm_client.get(f"/api/sessions/{session_b.id}/shelf")
    assert (
        b_resp2.json()[0]["snapshot"]["summary"] == "Updated summary after session A."
    )


async def test_cancelled_session_skips_carry_forward(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    base = datetime.now(timezone.utc)
    session_a = _make_session(
        campaign, gm_user, when=base + timedelta(days=1), title="A"
    )
    session_cancelled = _make_session(
        campaign,
        gm_user,
        when=base + timedelta(days=2),
        title="Cancelled",
        status=SessionStatus.cancelled,
    )
    db.add_all([session_a, session_cancelled])
    await db.flush()

    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Skip NPC",
        body="Body text.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    add_resp = await gm_client.post(
        f"/api/sessions/{session_a.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
    )
    card_id = add_resp.json()["id"]
    pin_resp = await gm_client.post(f"/api/sessions/{session_a.id}/shelf/{card_id}/pin")
    assert pin_resp.status_code == 200

    resp = await gm_client.get(f"/api/sessions/{session_cancelled.id}/shelf")
    assert resp.status_code == 200
    assert resp.json() == []


async def test_pin_unpin_is_gm_only(
    player_client: AsyncClient,
    confirmed_session: Session,
    campaign_with_player: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """player_client only — requesting gm_client alongside would collide on the
    shared app.dependency_overrides (test_loot.py convention), so the card is
    seeded directly via db instead of through a gm_client POST."""
    entry = LoreEntry(
        campaign_id=campaign_with_player.id,
        entry_type=LoreType.npc,
        title="Guarded NPC",
        body="Body text.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    card = ShelfCard(
        session_id=confirmed_session.id,
        card_kind=SHELF_CARD_KIND_LORE,
        lore_entry_id=entry.id,
        snapshot={"kind": "lore", "title": entry.title},
        created_by=gm_user.id,
    )
    db.add(card)
    await db.flush()

    player_pin = await player_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/{card.id}/pin"
    )
    assert player_pin.status_code == 403

    player_unpin = await player_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/{card.id}/unpin"
    )
    assert player_unpin.status_code == 403


async def test_pin_unpin_404_for_unknown_card(
    gm_client: AsyncClient,
    confirmed_session: Session,
):
    unknown_card_id = uuid.uuid4()
    pin_404 = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/{unknown_card_id}/pin"
    )
    assert pin_404.status_code == 404

    unpin_404 = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/{unknown_card_id}/unpin"
    )
    assert unpin_404.status_code == 404


# ── Lifecycle: completion harvest (#254 PR 2) ────────────────────────────────


async def test_complete_session_harvests_wiki_notes(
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
    entry_id = entry.id

    add_resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry_id)},
    )
    card_id = add_resp.json()["id"]
    note = "Agreed to guide the party through the mines."
    patch_resp = await gm_client.patch(
        f"/api/sessions/{confirmed_session.id}/shelf/{card_id}",
        json={"tonight_notes": note},
    )
    assert patch_resp.status_code == 200

    complete_resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/complete"
    )
    assert complete_resp.status_code == 200
    assert complete_resp.json()["status"] == "completed"

    entry_row = await db.get(LoreEntry, entry_id)
    assert _gm_notes(entry_row) is not None
    assert note in _gm_notes(entry_row)
    assert "[Shelf notes" in _gm_notes(entry_row)
    # The block names the session by its number (D86), not its title.
    session_row = await db.get(Session, confirmed_session.id)
    assert f"[Shelf notes — Session {session_row.number}]" in _gm_notes(entry_row)
    assert "Confirmed Session" not in _gm_notes(entry_row)

    card = await db.get(ShelfCard, uuid.UUID(card_id))
    assert card.notes_harvested_at is not None

    # Idempotency: calling the service function again does not double-append.
    session_row = await db.get(Session, confirmed_session.id)
    await shelf_service.harvest_notes_on_complete(db, session_row)
    await db.commit()
    entry_after = await db.get(LoreEntry, entry_id)
    assert _gm_notes(entry_after).count("[Shelf notes") == 1


async def test_complete_session_harvest_skips_generation_and_empty_notes(
    gm_client: AsyncClient,
    confirmed_session: Session,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    gen = await results_svc.create_result(
        db,
        campaign_id=campaign.id,
        tool_id="names",
        params={"category": "settlement"},
        status=GENERATION_STATUS_READY,
        output={"title": "Blackwake Cove", "options": _NAMES},
    )
    gen_add = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf",
        json={"card_kind": "generation", "generation_result_id": str(gen.id)},
    )
    gen_card_id = gen_add.json()["id"]
    await gm_client.patch(
        f"/api/sessions/{confirmed_session.id}/shelf/{gen_card_id}",
        json={"tonight_notes": "Some scene notes on a generated card."},
    )

    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Quiet NPC",
        body="Never touched tonight.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()
    entry_id = entry.id
    await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry_id)},
    )
    # No tonight_notes added to the wiki card.

    complete_resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/complete"
    )
    assert complete_resp.status_code == 200

    entry_row = await db.get(LoreEntry, entry_id)
    assert _gm_notes(entry_row) is None


# ── Lifecycle: cancellation prune (#254 PR 2) ────────────────────────────────


@patch("app.tasks.announcement_tasks.send_session_cancelled")
async def test_cancel_prunes_unused_carried_card_but_keeps_others(
    mock_task,
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """Cancelling B removes a carried card that was never touched, but keeps a
    manually-added card and a carried card that picked up tonight-notes."""
    mock_task.delay = lambda *a, **kw: None
    base = datetime.now(timezone.utc)
    session_a = _make_session(
        campaign, gm_user, when=base + timedelta(days=1), title="A"
    )
    session_b = _make_session(
        campaign, gm_user, when=base + timedelta(days=2), title="B"
    )
    db.add_all([session_a, session_b])
    await db.flush()

    entry_unused = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Unused NPC",
        body="Body text.",
        created_by=gm_user.id,
    )
    entry_noted = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Noted NPC",
        body="Body text.",
        created_by=gm_user.id,
    )
    db.add_all([entry_unused, entry_noted])
    await db.flush()

    for entry in (entry_unused, entry_noted):
        add_resp = await gm_client.post(
            f"/api/sessions/{session_a.id}/shelf",
            json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
        )
        card_id = add_resp.json()["id"]
        pin_resp = await gm_client.post(
            f"/api/sessions/{session_a.id}/shelf/{card_id}/pin"
        )
        assert pin_resp.status_code == 200

    b_resp = await gm_client.get(f"/api/sessions/{session_b.id}/shelf")
    assert b_resp.status_code == 200
    b_cards = b_resp.json()
    assert len(b_cards) == 2
    by_lore = {c["lore_entry_id"]: c for c in b_cards}
    unused_card_id = by_lore[str(entry_unused.id)]["id"]
    noted_card_id = by_lore[str(entry_noted.id)]["id"]

    patch_resp = await gm_client.patch(
        f"/api/sessions/{session_b.id}/shelf/{noted_card_id}",
        json={"tonight_notes": "Something happened here on B."},
    )
    assert patch_resp.status_code == 200

    manual_resp = await gm_client.post(
        f"/api/sessions/{session_b.id}/shelf",
        json={"card_kind": "note"},
    )
    assert manual_resp.status_code == 201
    manual_card_id = manual_resp.json()["id"]

    cancel_resp = await gm_client.delete(f"/api/sessions/{session_b.id}")
    assert cancel_resp.status_code == 204

    after_resp = await gm_client.get(f"/api/sessions/{session_b.id}/shelf")
    assert after_resp.status_code == 200
    after_ids = {c["id"] for c in after_resp.json()}
    assert unused_card_id not in after_ids
    assert noted_card_id in after_ids
    assert manual_card_id in after_ids


@patch("app.tasks.announcement_tasks.send_session_cancelled")
async def test_cancel_keeps_pin_origin_card_on_origin_session(
    mock_task,
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    """Cancelling the session a pin *originated* on keeps that card, even
    though it has no notes — it's session-specific work, not a mere carry."""
    mock_task.delay = lambda *a, **kw: None
    base = datetime.now(timezone.utc)
    session_a = _make_session(
        campaign, gm_user, when=base + timedelta(days=1), title="A"
    )
    db.add(session_a)
    await db.flush()

    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Origin NPC",
        body="Body text.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    add_resp = await gm_client.post(
        f"/api/sessions/{session_a.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
    )
    card_id = add_resp.json()["id"]
    pin_resp = await gm_client.post(f"/api/sessions/{session_a.id}/shelf/{card_id}/pin")
    assert pin_resp.status_code == 200

    cancel_resp = await gm_client.delete(f"/api/sessions/{session_a.id}")
    assert cancel_resp.status_code == 204

    after_resp = await gm_client.get(f"/api/sessions/{session_a.id}/shelf")
    assert after_resp.status_code == 200
    after_ids = {c["id"] for c in after_resp.json()}
    assert card_id in after_ids


# ── Lifecycle: copy-from (#254 PR 2) ─────────────────────────────────────────


async def test_copy_shelf_from_session(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    base = datetime.now(timezone.utc)
    source = _make_session(
        campaign, gm_user, when=base + timedelta(days=1), title="Source"
    )
    target = _make_session(
        campaign, gm_user, when=base + timedelta(days=2), title="Target"
    )
    db.add_all([source, target])
    await db.flush()

    gen = await results_svc.create_result(
        db,
        campaign_id=campaign.id,
        tool_id="names",
        params={"category": "settlement"},
        status=GENERATION_STATUS_READY,
        output={"title": "Blackwake Cove", "options": _NAMES},
    )
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Copied NPC",
        body="Body text.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    gen_add = await gm_client.post(
        f"/api/sessions/{source.id}/shelf",
        json={"card_kind": "generation", "generation_result_id": str(gen.id)},
    )
    assert gen_add.status_code == 201
    lore_add = await gm_client.post(
        f"/api/sessions/{source.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
    )
    assert lore_add.status_code == 201

    copy_resp = await gm_client.post(
        f"/api/sessions/{target.id}/shelf/copy-from/{source.id}"
    )
    assert copy_resp.status_code == 200
    body = copy_resp.json()
    assert len(body) == 2
    lore_entry_ids = {c["lore_entry_id"] for c in body}
    gen_result_ids = {c["generation_result_id"] for c in body}
    assert str(entry.id) in lore_entry_ids
    assert str(gen.id) in gen_result_ids
    # Copies are fresh one-off cards, not carried-forward pins.
    assert all(c["pinned"] is False for c in body)


async def test_copy_shelf_from_session_skips_existing_wiki_card(
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    base = datetime.now(timezone.utc)
    source = _make_session(
        campaign, gm_user, when=base + timedelta(days=1), title="Source"
    )
    target = _make_session(
        campaign, gm_user, when=base + timedelta(days=2), title="Target"
    )
    db.add_all([source, target])
    await db.flush()

    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Already There NPC",
        body="Body text.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    await gm_client.post(
        f"/api/sessions/{source.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
    )
    target_add = await gm_client.post(
        f"/api/sessions/{target.id}/shelf",
        json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
    )
    target_card_id = target_add.json()["id"]

    copy_resp = await gm_client.post(
        f"/api/sessions/{target.id}/shelf/copy-from/{source.id}"
    )
    assert copy_resp.status_code == 200
    body = copy_resp.json()
    assert len(body) == 1
    assert body[0]["id"] == target_card_id


async def test_copy_shelf_from_cross_campaign_is_422(
    gm_client: AsyncClient,
    confirmed_session: Session,
    db: AsyncSession,
):
    other_campaign = Campaign(
        name="Other Campaign",
        game_system="D&D 5e",
        owner_id=confirmed_session.created_by,
    )
    db.add(other_campaign)
    await db.flush()
    other_session = Session(
        campaign_id=other_campaign.id,
        title="Other",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=1),
        created_by=confirmed_session.created_by,
    )
    db.add(other_session)
    await db.flush()

    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/copy-from/{other_session.id}"
    )
    assert resp.status_code == 422


async def test_copy_shelf_from_self_is_422(
    gm_client: AsyncClient, confirmed_session: Session
):
    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/copy-from/{confirmed_session.id}"
    )
    assert resp.status_code == 422


async def test_copy_shelf_from_unknown_source_is_422(
    gm_client: AsyncClient, confirmed_session: Session
):
    unknown_source_id = uuid.uuid4()
    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/copy-from/{unknown_source_id}"
    )
    assert resp.status_code == 422


async def test_copy_shelf_from_is_gm_only(
    player_client: AsyncClient,
    confirmed_session: Session,
    campaign_with_player: Campaign,
):
    unknown_source_id = uuid.uuid4()
    resp = await player_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf/copy-from/{unknown_source_id}"
    )
    assert resp.status_code == 403


async def test_add_generation_card_inline_draw_item(
    gm_client: AsyncClient,
    confirmed_session: Session,
):
    """A draw-pool item with no persisted GenerationResult adds by snapshot (#155)."""
    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/shelf",
        json={
            "card_kind": "generation",
            "generation_tool_id": "instant_npc",
            "generation_output": {"name": "Sella", "occupation": "smith"},
        },
    )
    assert resp.status_code == 201, resp.text
    card = resp.json()
    assert card["generation_result_id"] is None
    assert card["snapshot"]["title"] == "Sella"
    assert card["snapshot"]["tool_id"] == "instant_npc"


# ── How the shelf names a session (D86, lane 5) ──────────────────────────────


def test_session_label_says_session_n():
    """The harvest and unpin blocks name a session by its number (D86), with
    the title and then the date as fallbacks for one that has none."""
    when = datetime(2026, 9, 26, 19, 0, tzinfo=timezone.utc)
    label = shelf_service._session_label
    assert (
        label(Session(number=14, title="The coast road", confirmed_time=when))
        == "Session 14"
    )
    assert label(Session(number=None, title="The coast road")) == "The coast road"
    assert label(Session(number=None, title=None, confirmed_time=when)) == "2026-09-26"
    assert label(None) == "a later session"
