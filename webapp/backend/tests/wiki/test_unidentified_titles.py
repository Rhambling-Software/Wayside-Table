"""An unidentified item's true name outside the wiki's own reads (#877).

Lane 8 PR 3 (IS-122) named an unidentified page by its ``player_title`` on
every wiki read, and :mod:`tests.wiki.test_wiki_crawl` holds that. These are
the reads the crawl couldn't reach — each one a place a player was shown the
true name before #877, found by classifying every ``.title`` read in
``app/`` (:mod:`tests.wiki.test_title_readers`).

Each test says the same two things: a player who mustn't know reads the
party's name, and a GM still reads the real one wherever the words are the
GM's own. Words written once for everyone (a reveal, a Discord post, a
milestone) carry the party's name for a GM too.

The same table as the discussions tests (:mod:`tests.discussions.world`):
Dana and Joss are the GMs, Priya plays Ossian Vale.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from sqlalchemy import select

from app.models.lore_entry import LoreEntry, LoreType
from app.models.milestone import Milestone
from app.models.shelf_reveal import ShelfReveal
from app.services import (
    lore_service,
    quest_service,
    settings_service,
    sheet_levelup,
    sheet_rest,
    shelf_service,
    wiki_audience,
    wiki_text,
)
from tests.wiki.test_wiki_edit_api import (
    _create,
    _lore,
    _read,
    _save,
    _unidentified_ring,
)

TRUE = "Ring of the Drowned Tide"
KNOWN = "A tarnished silver ring"


async def _name_for_the_party(api, world, entry_id, player_title: str) -> None:
    response = await api(
        "dana",
        "PUT",
        _lore(world, entry_id, "identity"),
        json={"player_title": player_title},
    )
    assert response.status_code == 200, response.text


# ── The helpers' column forms ────────────────────────────────────────────────


async def test_the_column_forms_agree_with_the_helpers(api, world, db):
    ring = await _unidentified_ring(api, world)
    identified = await _create(api, world, "The Brass Astrolabe", entry_type="artifact")
    response = await api(
        "dana",
        "PUT",
        _lore(world, identified["id"], "identity"),
        json={"player_title": "A brass disc", "identified": True},
    )
    assert response.status_code == 200, response.text

    async def named(column) -> dict[str, str]:
        rows = await db.execute(
            select(LoreEntry.id, column).where(
                LoreEntry.campaign_id == world.campaign.id
            )
        )
        return {str(row[0]): row[1] for row in rows}

    table = await named(wiki_audience.sql_table_title())
    assert table[ring["id"]] == KNOWN
    assert table[identified["id"]] == "The Brass Astrolabe"
    assert table[str(world.article.id)] == world.article.title
    for entry in (await db.scalars(select(LoreEntry))).all():
        if entry.campaign_id == world.campaign.id:
            assert table[str(entry.id)] == wiki_audience.table_title(entry)

    player = await named(wiki_audience.sql_title_for(wiki_text.TABLE_VIEWER))
    assert player == table
    gm = await named(wiki_audience.sql_title_for(wiki_text.GM_VIEWER))
    assert gm[ring["id"]] == TRUE


# ── History ──────────────────────────────────────────────────────────────────


async def test_history_names_an_unidentified_item_as_the_reader_knows_it(api, world):
    """A version keeps the page's true title. A player who may edit the
    page reads its History (D69), and read the real name there."""
    ring = await _unidentified_ring(api, world)
    response = await _save(
        api, world, "priya", ring["id"], text="A plain silver band, cold to hold."
    )
    assert response.status_code == 200, response.text

    response = await api("priya", "GET", _lore(world, ring["id"], "versions"))
    assert response.status_code == 200, response.text
    assert response.json(), "the save made a version to read"
    assert {v["title"] for v in response.json()} == {KNOWN}
    assert TRUE not in response.text

    response = await api("dana", "GET", _lore(world, ring["id"], "versions"))
    assert {v["title"] for v in response.json()} == {TRUE}

    # Identified, it is an ordinary page: its old titles are everyone's.
    response = await api(
        "dana",
        "PUT",
        _lore(world, ring["id"], "identity"),
        json={"player_title": KNOWN, "identified": True},
    )
    assert response.status_code == 200, response.text
    response = await api("priya", "GET", _lore(world, ring["id"], "versions"))
    assert {v["title"] for v in response.json()} == {TRUE}


# ── A name clash ─────────────────────────────────────────────────────────────


async def test_a_player_isnt_told_a_true_name_is_taken(api, world):
    """D72's "another page is already called that" answered a player's guess
    at the true name with the page's id."""
    ring = await _unidentified_ring(api, world)
    # A GM is told, as for any page.
    clash = await _create(api, world, TRUE, who="dana", expect=409)
    assert clash["clash"]["id"] == ring["id"]

    # A player's guess goes through: renaming a page of her own to it…
    other = await _create(api, world, "A page of Priya's", who="priya")
    response = await _save(api, world, "priya", other["id"], title=TRUE.upper())
    assert response.status_code == 200, response.text
    assert ring["id"] not in response.text
    # …and making a new one, which clashes with hers and never with the ring.
    made = await api(
        "priya",
        "POST",
        _lore(world),
        json={"entry_type": "artifact", "title": TRUE, "body": ""},
    )
    assert made.status_code == 409, made.text
    assert made.json()["clash"]["id"] == other["id"]
    assert ring["id"] not in made.text
    # And the ring is still what it was, to both.
    assert (await _read(api, world, "priya", ring["id"]))["title"] == KNOWN
    assert (await _read(api, world, "dana", ring["id"]))["title"] == TRUE


# ── The wiki's list ──────────────────────────────────────────────────────────


async def test_the_list_is_sorted_by_the_name_the_reader_knows(api, world):
    """Sorted by its true title, the ring's place among the items said where
    its real name falls in the alphabet."""
    ring = await _unidentified_ring(api, world)
    mirror = await _create(api, world, "Mirror of Salt", entry_type="artifact")

    async def order(who: str) -> list[str]:
        response = await api(who, "GET", _lore(world) + "?entry_type=artifact")
        assert response.status_code == 200, response.text
        wanted = {ring["id"], mirror["id"]}
        return [e["id"] for e in response.json() if e["id"] in wanted]

    assert await order("priya") == [ring["id"], mirror["id"]]  # A… before M…
    assert await order("dana") == [mirror["id"], ring["id"]]  # M… before R…


# ── A handout shown: the bell, the reveal's row, Discord ─────────────────────


async def test_a_shown_handout_is_named_as_the_table_knows_it(api, world, db):
    ring = await _unidentified_ring(api, world)
    world.campaign.guild_id = "1001"
    world.campaign.notification_channel_id = "2002"
    await db.commit()

    with patch(
        "app.services.bot_pubsub.publish_bot_event_async", new_callable=AsyncMock
    ) as publish:
        response = await api(
            "dana",
            "POST",
            _lore(world, ring["id"], "reveals"),
            json={
                "audience": {"kind": "table"},
                "session_id": str(world.played.id),
                "discord": True,
            },
        )
    assert response.status_code == 201, response.text
    reveal_id = response.json()["id"]

    # Discord: the channel everyone reads.
    publish.assert_awaited_once()
    payload = publish.await_args.args[0]
    assert payload["event_type"] == "handout_shown"
    assert payload["extra"]["title"] == KNOWN
    assert TRUE not in str(payload)

    # The reveal's own row, which the session's "revealed" list reads.
    reveal = await db.get(ShelfReveal, uuid.UUID(reveal_id))
    assert reveal.title == KNOWN
    response = await api("priya", "GET", f"/api/sessions/{world.played.id}/revealed")
    assert response.status_code == 200, response.text
    assert TRUE not in response.text

    # The bell.
    response = await api("priya", "GET", "/api/me/notifications")
    assert response.status_code == 200, response.text
    lines = [item["what"] for item in response.json()["items"]]
    assert f"{KNOWN} was shared with you" in lines
    assert TRUE not in response.text

    # Taken back: the other GM is told, by the name a GM knows it by.
    response = await api(
        "dana",
        "POST",
        f"/api/campaigns/{world.campaign.id}/reveals/{reveal_id}/revoke",
        json={},
    )
    assert response.status_code == 200, response.text
    response = await api("joss", "GET", "/api/me/notifications")
    lines = [item["what"] for item in response.json()["items"]]
    assert f"A reveal was taken back · {TRUE}" in lines


# ── Quests: the log, the bot, the reminder, the cold open ────────────────────


async def test_a_quest_is_named_as_the_reader_knows_it(api, world, db):
    """Any page can be given a name for the party, a quest among them."""
    true = world.quest.title
    known = "A rumour about the Sister"
    await _name_for_the_party(api, world, world.quest.id, known)
    cid = world.campaign.id

    async def log(who: str) -> list[str]:
        response = await api(who, "GET", f"/api/campaigns/{cid}/lore/quests")
        assert response.status_code == 200, response.text
        return [q["title"] for q in response.json()]

    assert known in await log("priya") and true not in await log("priya")
    assert true in await log("dana") and known not in await log("dana")

    # The pre-session reminder's "open threads" and the bot's /quests are
    # posted to the players' channel.
    assert await quest_service.list_open_quest_titles(db, cid) == [known]
    assert [q.title for q in await quest_service.list_active_table_quests(db, cid)] == [
        known
    ]

    # The session page's cold open, the players' cut and the GM's.
    players = await shelf_service.cold_open(db, world.upcoming, gm_view=False)
    assert [loop["title"] for loop in players["open_loops"]] == [known]
    gms = await shelf_service.cold_open(db, world.upcoming, gm_view=True)
    assert true in [loop["title"] for loop in gms["open_loops"]]
    assert known not in [loop["title"] for loop in gms["open_loops"]]


# ── The campaign's timeline ──────────────────────────────────────────────────


async def test_a_timeline_row_with_no_words_takes_the_name_the_reader_knows(
    api, world, db
):
    """A row with no title of its own fell back to the page's true one."""
    ring = await _unidentified_ring(api, world)
    entry = await db.get(LoreEntry, uuid.UUID(ring["id"]))
    entry.timeline_events = [
        {"id": "found", "session_id": str(world.played.id), "visibility": "public"}
    ]
    await db.commit()

    url = f"/api/campaigns/{world.campaign.id}/timeline"
    response = await api("priya", "GET", url)
    assert response.status_code == 200, response.text
    assert KNOWN in response.text
    assert TRUE not in response.text
    response = await api("dana", "GET", url)
    assert TRUE in response.text


# ── A proposal merged into the page ──────────────────────────────────────────


async def test_the_model_merging_a_proposal_is_given_the_tables_name(
    api, world, db, monkeypatch
):
    """What the model writes goes straight into the text the table reads."""
    ring = await _unidentified_ring(api, world)
    proposal = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.artifact,
        title=TRUE,
        body="It hums near salt water.",
        proposed_by_bot=True,
        proposed_for_entry_id=uuid.UUID(ring["id"]),
    )
    db.add(proposal)
    await db.flush()
    told: list[str] = []

    async def _fake_merge(existing, new, title, *args, **kwargs):
        told.append(title)
        return "A plain silver band. It hums near salt water."

    monkeypatch.setattr("app.services.audio_service.merge_lore_entry_body", _fake_merge)
    cfg = settings_service.LLMConfig(
        endpoint_url="http://llm.example.com:8090", api_key="", model="qwen3.5"
    )
    await lore_service.approve_lore_proposal(db, proposal, llm_cfg=cfg)
    assert told == [KNOWN]
    # The page keeps its own name.
    assert (await _read(api, world, "dana", ring["id"]))["title"] == TRUE


# ── Sheets (lane 11): a sheet is named after its page ────────────────────────


async def test_add_to_a_sheet_names_the_page_as_the_reader_knows_it(api, world, db):
    from tests.sheets.test_sheets_seams import _editable
    from tests.sheets.test_sheets_server import _make, _ossian, _test_system

    await _test_system(db, world)
    ossian = await _ossian(db, world, player_title="Stranger in grey")
    await _make(api, "priya", ossian)

    response = await _editable(api, "priya", kind="item")
    assert response.status_code == 200, response.text
    assert [s["title"] for s in response.json()] == ["Stranger in grey"]
    response = await _editable(api, "dana", kind="item")
    assert [s["title"] for s in response.json()] == ["Ossian Vale"]


async def test_a_character_started_on_a_page_takes_the_tables_name(api, world, db):
    from tests.sheets.test_sheets_creation import _start, _system

    await _system(db, world, "pf2e")
    page = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.player_character,
        title="Wren Halloway",
        player_title="Stranger in grey",
        body="",
    )
    db.add(page)
    await db.flush()
    world.characters["Wren Halloway"].lore_entry_id = page.id
    await db.flush()

    started = await _start(api, "marcus", lore_entry_id=str(page.id))
    assert started["sheet"]["data"]["name"] == "Stranger in grey"


async def test_a_level_ups_milestone_and_a_rests_refusal(world, db):
    page = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.player_character,
        title="Wren Halloway",
        player_title="Stranger in grey",
        body="",
    )
    db.add(page)
    await db.flush()

    # "Wren Halloway reached level 7" is on everyone's timeline.
    ctx = SimpleNamespace(
        entry=page,
        sheet=SimpleNamespace(source_ref={}),
        campaign=world.campaign,
        user=world.users["dana"],
    )
    out = await sheet_levelup._milestone(db, ctx, 7, datetime.now(timezone.utc))
    assert out["title"] == "Stranger in grey reached level 7"
    row = await db.get(Milestone, out["id"])
    assert row.title == "Stranger in grey reached level 7"

    # "Wren has no hit dice" is said to whoever opened the rest.
    work = SimpleNamespace(data={})
    player = SimpleNamespace(entry=page, viewer=wiki_text.TABLE_VIEWER)
    assert sheet_rest._first_name(work, player) == "Stranger"
    gm = SimpleNamespace(entry=page, viewer=wiki_text.GM_VIEWER)
    assert sheet_rest._first_name(work, gm) == "Wren"
