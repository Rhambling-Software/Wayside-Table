"""What a shelf card can be, and what its face needs (lane 5 PR 2, #731).

* **Rules cards (IS-177).** ``card_kind: "rule"`` holds a record from a content
  pack — a rule, a condition, a spell, a creature — found through Find's rules
  lookup. Who may add one is decided by the same rule ``GET /reference/{id}``
  uses, and the players see only its name and what the GM writes.
* **Note cards the GM writes (D119, IS-439).** "Add a card" → "Write a note"
  takes a title and text, and both can be edited afterwards.
* **Filing on add.** "Add a card to it" in a scene, and Find's "Add to the
  shelf", file the new card in the scene the GM is looking at.
* **Pronouns and the stat block (IS-235).** A wiki card's face shows an NPC's
  pronouns and a creature's stat block, live from the entry.

Every name and rule here is invented for this file.
"""

import uuid
from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.lore_entry import LoreEntry, LoreType
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User
from tests.test_reference_search import make_entry, make_pack


def _shelf_url(session: Session) -> str:
    return f"/api/sessions/{session.id}/shelf"


async def _shelf(client: AsyncClient, session: Session) -> list[dict]:
    resp = await client.get(_shelf_url(session))
    assert resp.status_code == 200
    return resp.json()


async def _rule(db: AsyncSession, **kwargs):
    pack = kwargs.pop("pack", None) or await make_pack(db, key="tidewater-rules")
    defaults = {
        "slug": "slack-water",
        "name": "Slack Water",
        "kind": "rule",
        "summary": "Between the tides, boats cross without a roll.",
        "body_md": "When the tide turns, a crossing takes no check.",
    }
    defaults.update(kwargs)
    return await make_entry(db, pack, **defaults)


def _add_rule(entry) -> dict:
    return {"card_kind": "rule", "reference_entry_id": str(entry.id)}


# ── Rules cards ───────────────────────────────────────────────────────────────


async def test_a_rules_card_carries_the_record_it_was_made_from(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session: Session
):
    entry = await _rule(db, traits=["water", "travel"], level=None)

    resp = await gm_client.post(_shelf_url(confirmed_session), json=_add_rule(entry))
    assert resp.status_code == 201
    body = resp.json()
    assert body["card_kind"] == "rule"
    assert body["reference_entry_id"] == str(entry.id)
    assert body["lore_entry_id"] is None
    assert body["snapshot"] == {
        "kind": "rule",
        "title": "Slack Water",
        "summary": "Between the tides, boats cross without a roll.",
        "entry_kind": "rule",
        "level": None,
        "traits": ["water", "travel"],
        "stats": None,
        "system": "D&D 5e",
        "source": "Tidewater Rules",
        # What finds the record again once a re-import has given it a new id.
        "pack_id": str(entry.pack_id),
        "slug": "slack-water",
        # The pack's scope and whether the record is the GM's (lane 6).
        "scope": "instance",
        "gm": False,
    }
    assert [c["id"] for c in await _shelf(gm_client, confirmed_session)] == [body["id"]]


async def test_a_rule_with_no_summary_shows_the_start_of_its_text(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session: Session
):
    entry = await _rule(db, summary="", body_md="Long rule text. " * 100)

    resp = await gm_client.post(_shelf_url(confirmed_session), json=_add_rule(entry))
    summary = resp.json()["snapshot"]["summary"]
    assert summary.startswith("Long rule text.")
    assert len(summary) == 500


async def test_a_creature_from_a_pack_keeps_its_stat_block(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session: Session
):
    stats = {"system": "dnd5e", "schema_version": 1, "values": {"ac": 13}}
    entry = await _rule(
        db,
        slug="reed-lurker",
        name="Reed Lurker",
        kind="creature",
        level=2,
        stats=stats,
    )

    resp = await gm_client.post(_shelf_url(confirmed_session), json=_add_rule(entry))
    snapshot = resp.json()["snapshot"]
    assert snapshot["entry_kind"] == "creature"
    assert snapshot["level"] == 2
    assert snapshot["stats"] == stats


async def test_adding_a_rule_twice_gives_the_one_card(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session: Session
):
    """Find's Spotlight and Show the table are "add, then act", so adding
    what is already on the shelf must be harmless."""
    entry = await _rule(db)
    first = await gm_client.post(_shelf_url(confirmed_session), json=_add_rule(entry))
    second = await gm_client.post(_shelf_url(confirmed_session), json=_add_rule(entry))

    assert second.json()["id"] == first.json()["id"]
    assert len(await _shelf(gm_client, confirmed_session)) == 1


async def test_a_rules_card_needs_its_record(
    gm_client: AsyncClient, confirmed_session: Session
):
    missing = await gm_client.post(
        _shelf_url(confirmed_session), json={"card_kind": "rule"}
    )
    assert missing.status_code == 422

    unknown = await gm_client.post(
        _shelf_url(confirmed_session),
        json={"card_kind": "rule", "reference_entry_id": str(uuid.uuid4())},
    )
    assert unknown.status_code == 422
    assert unknown.json() == {"detail": "Rule not found for this campaign."}


async def test_a_rule_from_another_campaigns_pack_is_refused(
    gm_client: AsyncClient,
    db: AsyncSession,
    confirmed_session: Session,
    gm_user: User,
):
    """The GM is a member of both campaigns, but Find only ever offers this
    campaign's packs and the instance's, and so does the shelf."""
    other = Campaign(name="Hollow & Ash", game_system="D&D 5e", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    db.add(CampaignMember(campaign_id=other.id, user_id=gm_user.id, role=MemberRole.gm))
    await db.flush()
    pack = await make_pack(
        db, key="hollow-rules", scope="campaign", campaign_id=other.id
    )
    entry = await _rule(db, pack=pack)

    resp = await gm_client.post(_shelf_url(confirmed_session), json=_add_rule(entry))
    assert resp.status_code == 422


async def test_this_campaigns_own_pack_and_a_gm_only_rule_are_fine(
    gm_client: AsyncClient,
    db: AsyncSession,
    confirmed_session: Session,
    campaign: Campaign,
):
    pack = await make_pack(
        db, key="our-table", scope="campaign", campaign_id=campaign.id
    )
    entry = await _rule(db, pack=pack, visibility="gm")

    resp = await gm_client.post(_shelf_url(confirmed_session), json=_add_rule(entry))
    assert resp.status_code == 201
    # The snapshot says so, for the prep sheet's pack chip and "GM only".
    assert resp.json()["snapshot"]["scope"] == "campaign"
    assert resp.json()["snapshot"]["gm"] is True


async def test_a_rule_from_a_disabled_pack_is_refused(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session: Session
):
    pack = await make_pack(db, key="old-rules", status="disabled")
    entry = await _rule(db, pack=pack)

    resp = await gm_client.post(_shelf_url(confirmed_session), json=_add_rule(entry))
    assert resp.status_code == 422


async def test_the_players_see_only_what_the_gm_writes_about_a_rule(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session: Session
):
    entry = await _rule(db)
    card = (
        await gm_client.post(_shelf_url(confirmed_session), json=_add_rule(entry))
    ).json()
    url = f"{_shelf_url(confirmed_session)}/{card['id']}/reveal"

    unwritten = await gm_client.post(url, json={})
    assert unwritten.status_code == 422

    written = await gm_client.post(url, json={"player_text": "Cross now, freely."})
    assert written.status_code == 201
    assert written.json()["title"] == "Slack Water"
    assert written.json()["player_text"] == "Cross now, freely."


async def test_a_pinned_rules_card_is_carried_and_copied(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    now = datetime.now(timezone.utc)
    sessions = [
        Session(
            campaign_id=campaign.id,
            title=title,
            scheduling_mode=SchedulingMode.direct,
            status=SessionStatus.confirmed,
            confirmed_time=now + timedelta(days=days),
            created_by=gm_user.id,
        )
        for days, title in ((1, "The ferry"), (8, "Low tide"), (15, "The key"))
    ]
    db.add_all(sessions)
    await db.flush()
    a, b, c = sessions
    entry = await _rule(db)
    card = (await gm_client.post(_shelf_url(a), json=_add_rule(entry))).json()
    await gm_client.post(f"{_shelf_url(a)}/{card['id']}/pin")

    (carried,) = await _shelf(gm_client, b)
    assert carried["card_kind"] == "rule"
    assert carried["reference_entry_id"] == str(entry.id)
    assert carried["pinned"] is True
    # Adding it by hand on a shelf the pin reaches is the carried card, not a
    # second one.
    again = await gm_client.post(_shelf_url(b), json=_add_rule(entry))
    assert again.json()["id"] == carried["id"]

    copied = await gm_client.post(f"{_shelf_url(c)}/copy-from/{a.id}")
    assert [x["reference_entry_id"] for x in copied.json()] == [str(entry.id)]


# ── Note cards the GM writes (D119) ───────────────────────────────────────────


async def test_a_note_card_is_written_with_a_title_and_text(
    gm_client: AsyncClient, confirmed_session: Session
):
    resp = await gm_client.post(
        _shelf_url(confirmed_session),
        json={
            "card_kind": "note",
            "title": "  The guard changes at midnight ",
            "text": "Two of them, and one is asleep by one.\n",
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["card_kind"] == "note"
    # A note's text is its snapshot's `summary`, the key a wiki card's text
    # has, so one card face reads both.
    assert body["snapshot"] == {
        "kind": "note",
        "title": "The guard changes at midnight",
        "summary": "Two of them, and one is asleep by one.",
    }


async def test_a_note_card_can_be_blank(
    gm_client: AsyncClient, confirmed_session: Session
):
    resp = await gm_client.post(
        _shelf_url(confirmed_session),
        json={"card_kind": "note", "title": "   ", "text": ""},
    )
    assert resp.status_code == 201
    assert resp.json()["snapshot"] == {"kind": "note"}


async def test_a_note_cards_title_and_text_can_be_edited(
    gm_client: AsyncClient, confirmed_session: Session
):
    card = (
        await gm_client.post(
            _shelf_url(confirmed_session),
            json={"card_kind": "note", "title": "Guard", "text": "Two of them."},
        )
    ).json()
    url = f"{_shelf_url(confirmed_session)}/{card['id']}"

    retitled = await gm_client.patch(url, json={"title": "The guard"})
    assert retitled.status_code == 200
    assert retitled.json()["snapshot"] == {
        "kind": "note",
        "title": "The guard",
        "summary": "Two of them.",
    }

    cleared = await gm_client.patch(url, json={"text": "  "})
    assert cleared.json()["snapshot"] == {"kind": "note", "title": "The guard"}


async def test_only_a_note_has_a_title_and_text_to_edit(
    gm_client: AsyncClient,
    db: AsyncSession,
    confirmed_session: Session,
    campaign: Campaign,
    gm_user: User,
):
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Old Maribel",
        body="Keeps the ferry-house.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()
    card = (
        await gm_client.post(
            _shelf_url(confirmed_session),
            json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
        )
    ).json()

    resp = await gm_client.patch(
        f"{_shelf_url(confirmed_session)}/{card['id']}", json={"title": "Maribel"}
    )
    assert resp.status_code == 422
    assert resp.json() == {
        "detail": "Only a note card's title and text can be edited here."
    }


async def test_a_notes_title_and_text_are_only_for_notes(
    gm_client: AsyncClient, db: AsyncSession, confirmed_session: Session
):
    entry = await _rule(db)
    resp = await gm_client.post(
        _shelf_url(confirmed_session),
        json={**_add_rule(entry), "title": "Mine now"},
    )
    assert resp.status_code == 422


async def test_a_note_card_is_named_by_its_title_when_shown(
    gm_client: AsyncClient, confirmed_session: Session
):
    card = (
        await gm_client.post(
            _shelf_url(confirmed_session),
            json={"card_kind": "note", "title": "The ferryman's price"},
        )
    ).json()
    shown = await gm_client.post(
        f"{_shelf_url(confirmed_session)}/{card['id']}/reveal",
        json={"player_text": "One silver, each way."},
    )
    assert shown.json()["title"] == "The ferryman's price"


# ── Filing a card as it is added ──────────────────────────────────────────────


async def test_a_card_is_filed_in_a_scene_as_it_is_added(
    gm_client: AsyncClient, confirmed_session: Session, campaign: Campaign
):
    scene = (
        await gm_client.post(
            f"/api/campaigns/{campaign.id}/scenes", json={"name": "The ferry-house"}
        )
    ).json()

    resp = await gm_client.post(
        _shelf_url(confirmed_session),
        json={"card_kind": "note", "title": "Guard", "scene_id": scene["id"]},
    )
    assert resp.status_code == 201
    assert resp.json()["scene_id"] == scene["id"]
    assert resp.json()["scene"] == "The ferry-house"


async def test_a_card_is_not_added_into_a_deleted_or_foreign_scene(
    gm_client: AsyncClient, confirmed_session: Session, campaign: Campaign
):
    scene = (
        await gm_client.post(
            f"/api/campaigns/{campaign.id}/scenes", json={"name": "The ferry-house"}
        )
    ).json()
    await gm_client.delete(f"/api/campaigns/{campaign.id}/scenes/{scene['id']}")

    deleted = await gm_client.post(
        _shelf_url(confirmed_session),
        json={"card_kind": "note", "scene_id": scene["id"]},
    )
    assert deleted.status_code == 422
    unknown = await gm_client.post(
        _shelf_url(confirmed_session),
        json={"card_kind": "note", "scene_id": str(uuid.uuid4())},
    )
    assert unknown.status_code == 422
    assert await _shelf(gm_client, confirmed_session) == []


# ── Pronouns and the stat block on a wiki card (IS-235) ───────────────────────


async def test_a_wiki_card_shows_pronouns_and_the_stat_block_live(
    gm_client: AsyncClient,
    db: AsyncSession,
    confirmed_session: Session,
    campaign: Campaign,
    gm_user: User,
):
    stats = {
        "system": "dnd5e",
        "schema_version": 1,
        "values": {"ac": 12, "hp": 9},
        "visibility": "gm",
    }
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.npc,
        title="Old Maribel",
        pronouns="she/her",
        body="Keeps the ferry-house.",
        stats=stats,
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    added = await gm_client.post(
        _shelf_url(confirmed_session),
        json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
    )
    snapshot = added.json()["snapshot"]
    assert snapshot["pronouns"] == "she/her"
    assert snapshot["stats"] == stats

    # Live: an edit to the entry shows on the card already on the shelf.
    entry.pronouns = "they/them"
    entry.stats = None
    await db.flush()
    (card,) = await _shelf(gm_client, confirmed_session)
    assert card["snapshot"]["pronouns"] == "they/them"
    assert card["snapshot"]["stats"] is None


async def test_a_wiki_card_without_pronouns_says_so(
    gm_client: AsyncClient,
    db: AsyncSession,
    confirmed_session: Session,
    campaign: Campaign,
    gm_user: User,
):
    entry = LoreEntry(
        campaign_id=campaign.id,
        entry_type=LoreType.business,
        title="The ferry-house",
        body="Low and damp.",
        created_by=gm_user.id,
    )
    db.add(entry)
    await db.flush()

    added = await gm_client.post(
        _shelf_url(confirmed_session),
        json={"card_kind": "lore", "lore_entry_id": str(entry.id)},
    )
    assert added.json()["snapshot"]["pronouns"] is None
    assert added.json()["snapshot"]["stats"] is None
