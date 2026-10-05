"""A quest's details and a sheet in a campaign's export, and back in on import
(#991; export schema 17).

Before this a quest came back as a plain page and a character as a picture of
a sheet. These tests make each on the old campaign through the ordinary
routes, move the campaign, and then read both campaigns side by side **as a
GM and as players**: the reader who was named, the one in the party, the one
outside it.

* **Quests**: status, giver, reward, sessions, arc and objectives come back;
  a hidden objective stays hidden; one for a named person comes back as the
  GMs' (D263); a giver in the bin is kept and found again on Restore.
* **Sheets**: the source and the hot half, locks, kept rolls and where it
  came from come back under the definition it was made under; its player
  still owns it through their placeholder; a field for named people comes
  back as the GMs'; history comes back as one ``import`` version; a sheet on
  a binned page goes into the bin; a definition this server does not have
  leaves the sheet out, says so, and installs nothing.
* **A file somebody edited**: a part that is not what it should be is the
  import's ordinary refusal, never a 500, and an older file imports as it did.

The table is the discussions tests' (:mod:`tests.discussions.world`): Dana
runs *The Amberwake Accord*; Priya plays Ossian Vale, Marcus plays Wren
Halloway, Ade plays no one and so is outside the party.
"""

from __future__ import annotations

import copy
import json
import uuid

import pytest
from sqlalchemy import func, select

from app.models.campaign import Campaign
from app.models.campaign_arc import CampaignArc
from app.models.content_pack import utcnow
from app.models.game_system import GameSystem
from app.models.loot import XpAward, XpAwardScope
from app.models.lore_entry import LoreEntry, LoreType
from app.models.quest import QuestDetails, QuestObjective
from app.models.sheet import CharacterSheet, CharacterSheetVersion, SheetDefinition
from app.services.archive_zip import Archive
from app.services import (
    archive_json,
    import_service,
    quest_archive,
    sheet_archive,
    sheet_definitions_service,
)
from tests.discussions.world import NAMES
from tests.export.test_export_bin import _export, _import, _ok, _rows, _zip
from tests.sheets.test_sheet_content_packs import FIXTURES, _add, _character_sheet
from tests.sheets.test_sheet_content_packs import _import as _import_pack
from tests.sheets.test_sheets_server import TEST_CREATURE, _test_system
from tests.import_answer import import_answer

# ── Helpers ──────────────────────────────────────────────────────────────────


def _base(campaign_id) -> str:
    return f"/api/campaigns/{campaign_id}"


async def _claim(api, world, campaign_id, who: str) -> None:
    """The GM gives a member's placeholder to their account, the way the
    Members page does."""
    stubs = await _ok(
        await api("dana", "GET", f"{_base(campaign_id)}/unlinked-members")
    )
    stub = next(s for s in stubs if s["display_name"] == NAMES[who])
    response = await api(
        "dana",
        "POST",
        f"{_base(campaign_id)}/unlinked-members/{stub['id']}/assign",
        json={"user_id": str(world.id(who))},
    )
    assert response.status_code < 300, response.text


async def _pages(db, campaign_id) -> dict[str, LoreEntry]:
    return {e.title: e for e in await _rows(db, LoreEntry, campaign_id)}


async def _page(db, world, title: str, entry_type: LoreType, **kw) -> LoreEntry:
    entry = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=entry_type,
        title=title,
        body=kw.pop("body", ""),
        **kw,
    )
    db.add(entry)
    await db.flush()
    return entry


def _data(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))["data"]


async def _moved(api, world, db, *who: str) -> tuple[uuid.UUID, dict]:
    """Export the world's campaign, import it, and give *who* their
    placeholders. Returns the new campaign's id and the file's data."""
    content, _archive, data = await _export(api, world)
    new_id = await _import(api, content)
    for name in who:
        await _claim(api, world, new_id, name)
    return new_id, data


def _file_page(data: dict, title: str) -> dict:
    return next(
        p
        for p in [*data["lore_entries"], *data["wiki_bin"]["pages"]]
        if p["title"] == title
    )


# ── Quests ───────────────────────────────────────────────────────────────────

GIVER = "Sister Quill"
REWARD = "Forty crowns and a berth on the Amber Gull"
GIVER_NOTE = "Asked in the chapel, out of the harbourmaster's hearing"
OPEN = "Find the ledger she kept"
DONE = "Ask at the chandler's"
HIDDEN = "She is in the Survey Office's pay"
FOR_PRIYA = "Ossian recognises her hand in the margins"
ARC = "The drowned archive"


async def _seed_quest(api, world, db) -> LoreEntry:
    """The world's table quest, filled in by the GM through the route."""
    giver = await _page(db, world, GIVER, LoreType.npc, audience_kind="table")
    arc = CampaignArc(campaign_id=world.campaign.id, title=ARC)
    db.add(arc)
    await db.flush()
    world.extra["quest_details"].arc_id = arc.id
    await db.flush()
    await _ok(
        await api(
            "dana",
            "PATCH",
            f"{_base(world.campaign.id)}/lore/{world.quest.id}/quest",
            json={
                "status": "completed",
                "main": True,
                "giver_entry_id": str(giver.id),
                "giver_note": GIVER_NOTE,
                "reward": REWARD,
                "started_session_id": str(world.played.id),
                "ended_session_id": str(world.upcoming.id),
                "objectives": [
                    {"text": OPEN},
                    {
                        "text": DONE,
                        "done_session_id": str(world.played.id),
                        "note": "He remembered the seal.",
                        "audience": {"kind": "party"},
                    },
                    {"text": HIDDEN, "audience": {"kind": "gm"}},
                    {
                        "text": FOR_PRIYA,
                        "audience": {
                            "kind": "chosen",
                            "people": [{"user_id": str(world.id("priya"))}],
                        },
                    },
                ],
            },
        )
    )
    await _ok(
        await api(
            "dana",
            "PATCH",
            f"{_base(world.campaign.id)}/lore/{world.secret_quest.id}/quest",
            json={"status": "rumored", "reward": "Nothing anyone would admit to"},
        )
    )
    return giver


async def _quest_as(api, db, who: str, campaign_id, page_id) -> dict:
    """One quest as *who* reads it, with every id said as what it names."""
    body = await _ok(
        await api(who, "GET", f"{_base(campaign_id)}/lore/{page_id}/quest")
    )
    sessions = {
        str(s.id): s.title
        for s in (
            await db.scalars(
                select(import_service.Session).where(
                    import_service.Session.campaign_id == campaign_id
                )
            )
        ).all()
    }
    return {
        "status": body["status"],
        "main": body["main"],
        "giver": body["giver"]["title"] if body["giver"] else None,
        "giver_note": body["giver_note"],
        "reward": body["reward"],
        "started": sessions.get(str(body["started_session_id"])),
        "ended": sessions.get(str(body["ended_session_id"])),
        "objectives": [
            (
                o["text"],
                o["note"],
                sessions.get(str(o["done_session_id"])),
                o["audience"]["kind"],
            )
            for o in body["objectives"]
        ],
    }


async def _log_as(api, who: str, campaign_id) -> list[tuple]:
    rows = await _ok(await api(who, "GET", f"{_base(campaign_id)}/lore/quests"))
    return sorted((q["title"], q["status"], q["audience_kind"]) for q in rows)


async def test_a_quest_comes_back_as_the_quest_it_was_for_a_gm_and_for_players(
    api, world, db
):
    await _seed_quest(api, world, db)
    old = world.campaign.id
    new_id, data = await _moved(api, world, db, "priya", "marcus", "ade")
    pages = await _pages(db, new_id)
    quest, secret = pages[world.quest.title], pages[world.secret_quest.title]

    # The file: the details are on the page's own object, ids as keys.
    written = _file_page(data, world.quest.title)["quest"]
    assert written["status"] == "completed" and written["main"] is True
    assert written["giver_lore_key"] == _file_page(data, GIVER)["key"]
    assert [a["title"] for a in data["story_arcs"]["arcs"]][
        int(written["arc_key"])
    ] == (ARC)
    assert [o["audience"]["kind"] for o in written["objectives"]] == [
        "table",
        "party",
        "gm",
        "chosen",
    ]
    assert str(world.id("priya")) not in json.dumps(written)
    assert _file_page(data, world.article.title)["quest"] is None

    # The quest log, to each reader, in both campaigns.
    for who in ("dana", "priya", "marcus", "ade"):
        assert await _log_as(api, who, new_id) == await _log_as(api, who, old), who
    assert len(await _log_as(api, "dana", new_id)) == 2
    assert len(await _log_as(api, "ade", new_id)) == 1

    # The GM reads the same quest, but for the objective that named Priya:
    # nobody the file names has an account here, so it is the GMs' (D263).
    was = await _quest_as(api, db, "dana", old, world.quest.id)
    now = await _quest_as(api, db, "dana", new_id, quest.id)
    assert was["objectives"][3] == (FOR_PRIYA, None, None, "chosen")
    assert now["objectives"][3] == (FOR_PRIYA, None, None, "gm")
    assert {**now, "objectives": now["objectives"][:3]} == {
        **was,
        "objectives": was["objectives"][:3],
    }
    assert was["giver"] == GIVER and was["reward"] == REWARD
    assert was["started"] == world.played.title and was["ended"] == world.upcoming.title
    assert was["objectives"][1] == (
        DONE,
        "He remembered the seal.",
        world.played.title,
        "party",
    )

    # Marcus (in the party) and Ade (outside it) read exactly what they did.
    for who, texts in (("marcus", [OPEN, DONE]), ("ade", [OPEN])):
        was = await _quest_as(api, db, who, old, world.quest.id)
        now = await _quest_as(api, db, who, new_id, quest.id)
        assert now == was, who
        assert [o[0] for o in now["objectives"]] == texts
    # Priya read the one written for her; here she reads what the party does.
    was = await _quest_as(api, db, "priya", old, world.quest.id)
    now = await _quest_as(api, db, "priya", new_id, quest.id)
    assert [o[0] for o in was["objectives"]] == [OPEN, DONE, FOR_PRIYA]
    assert [o[0] for o in now["objectives"]] == [OPEN, DONE]
    # Nobody but a GM reads the hidden one, or the GMs' quest, in either.
    for campaign_id, page in ((old, world.secret_quest), (new_id, secret)):
        for who in ("priya", "marcus", "ade"):
            response = await api(
                who, "GET", f"{_base(campaign_id)}/lore/{page.id}/quest"
            )
            assert response.status_code == 403, (who, response.text)
            for url in (f"/lore/{quest.id}/quest", "/lore/quests"):
                text = (await api(who, "GET", _base(new_id) + url)).text
                assert HIDDEN not in text and "Nothing anyone" not in text
    assert (await _quest_as(api, db, "dana", new_id, secret.id))["status"] == "rumored"

    # The arc, by its key; who posted it is an account, and nobody's here.
    details = await db.get(QuestDetails, quest.id)
    arc = await db.get(CampaignArc, details.arc_id)
    assert arc.title == ARC and arc.campaign_id == new_id
    assert details.posted_by_user_id is None
    hidden = (
        await db.scalars(
            select(QuestObjective).where(QuestObjective.lore_entry_id == quest.id)
        )
    ).all()
    assert all(o.audience_user_id is None for o in hidden)


async def test_a_quests_file_under_wiki_says_what_the_gm_reads(api, world, db):
    await _seed_quest(api, world, db)
    _content, archive, _data = await _export(api, world)
    name = next(n for n in archive.namelist() if n.startswith("wiki/quest_Where"))
    text = archive.read(name).decode("utf-8")
    assert "## Quest" in text
    assert "- **Status:** completed" in text and "- **Main quest**" in text
    assert f"- **Given by:** {GIVER} — {GIVER_NOTE}" in text
    assert f"- **Reward:** {REWARD}" in text
    assert f"- **Started in:** {world.played.title}" in text
    assert f"- [ ] {OPEN}" in text
    assert f"- [x] {DONE} (done in {world.played.title})" in text
    # The GM's own file: the hidden one is in it, and marked.
    assert f"- [ ] {HIDDEN}\n  - Visibility: gm" in text
    assert f"- [ ] {FOR_PRIYA}\n  - Visibility: chosen" in text
    # A page that is not a quest has no such section.
    ledger = next(n for n in archive.namelist() if "Tidewatch" in n)
    assert "## Quest" not in archive.read(ledger).decode("utf-8")


async def test_a_giver_in_the_bin_is_kept_and_found_again_on_restore(api, world, db):
    """As #1009 made a fact behave: the pointer travels, finds no page while
    the page is binned, and finds it when a GM restores it. A binned quest's
    own details go into the bin with it."""
    giver = await _seed_quest(api, world, db)
    base = _base(world.campaign.id)
    for page in (giver, world.secret_quest):
        response = await api("dana", "DELETE", f"{base}/lore/{page.id}")
        assert response.status_code < 300, response.text
    content, archive, data = await _export(api, world)

    binned = {p["title"]: p for p in data["wiki_bin"]["pages"]}
    assert (
        _file_page(data, world.quest.title)["quest"]["giver_lore_key"]
        == (binned[GIVER]["key"])
    )
    assert binned[world.secret_quest.title]["quest"]["status"] == "rumored"
    assert all(e["title"] != world.secret_quest.title for e in data["lore_entries"])
    # Nothing in the bin is in a file a person reads: the quest's own file
    # says what the giver said, and not who the giver is.
    for name in archive.namelist():
        if name != "data.json":
            text = archive.read(name).decode("utf-8")
            assert f"Given by:** {GIVER}" not in text, name
            assert "Nothing anyone would admit to" not in text, name
    quest_file = next(n for n in archive.namelist() if n.startswith("wiki/quest_"))
    assert f"- **Given by:** {GIVER_NOTE}" in archive.read(quest_file).decode("utf-8")

    new_id = await _import(api, content)
    pages = await _pages(db, new_id)
    quest = pages[world.quest.title]
    assert (await _quest_as(api, db, "dana", new_id, quest.id))["giver"] is None
    assert await _log_as(api, "dana", new_id) == [
        (world.quest.title, "completed", "table")
    ]
    for title in (GIVER, world.secret_quest.title):
        await _ok(
            await api("dana", "POST", f"{_base(new_id)}/lore/{pages[title].id}/restore")
        )
    assert (await _quest_as(api, db, "dana", new_id, quest.id))["giver"] == GIVER
    assert len(await _log_as(api, "dana", new_id)) == 2


async def test_an_unidentified_givers_true_name_reaches_no_player(api, world, db):
    giver = await _seed_quest(api, world, db)
    giver.player_title = "A veiled sister"
    await db.flush()
    new_id, _data = await _moved(api, world, db, "priya")
    quest = (await _pages(db, new_id))[world.quest.title]
    assert (await _quest_as(api, db, "dana", new_id, quest.id))["giver"] == GIVER
    response = await api("priya", "GET", f"{_base(new_id)}/lore/{quest.id}/quest")
    assert response.json()["giver"]["title"] == "A veiled sister"
    assert GIVER not in response.text


# ── A character's sheet ──────────────────────────────────────────────────────

ROLL = {
    "id": "8d0f7d4e-6f0b-4b7e-9a51-2f1f6f0c9a11",
    "generator": "hp",
    "method": "roll",
    "kind": "roll",
    "expr": "1d8",
    "resolved": "1d8",
    "results": [{"dice": [{"sides": 8, "value": 7, "dropped": False}], "total": 7}],
    "at": "2026-09-01T19:00:00+00:00",
    "level": 6,
}


async def _seed_character(api, world, db) -> dict:
    """Ossian Vale, a PF2e Rogue 6 on Priya's character's page, with a row
    from a pack, three audiences set by hand, a GM's lock, a kept roll, some
    damage, and XP in the ledger since."""
    ids = await _import_pack(db, "pf2e")
    sheet = await _character_sheet(
        api, world, db, "pf2e", _data("pf2e/fixtures/ossian-vale-level-6.json")
    )
    sheet = await _add(
        api, world, sheet, "inventory", ids["item/dagger"], {"qty": 1, "where": "held"}
    )
    url = f"{_base(world.campaign.id)}/sheets/{sheet['id']}"
    sheet = await _ok(
        await api(
            "priya",
            "PATCH",
            url,
            json={
                "expected_version": sheet["version"],
                "visibility": {
                    "name": {"kind": "table"},
                    "ancestry": {"kind": "mine"},
                    "background": {
                        "kind": "chosen",
                        "people": [{"user_id": str(world.id("marcus"))}],
                    },
                },
            },
        )
    )
    sheet = await _ok(
        await api(
            "dana",
            "PATCH",
            url,
            json={"expected_version": sheet["version"], "locks": {"level": True}},
        )
    )
    await _ok(
        await api(
            "priya",
            "POST",
            f"{url}/resources",
            json={"ops": [{"path": "hp", "op": "add", "value": -9}]},
        )
    )
    row = await db.get(CharacterSheet, uuid.UUID(sheet["id"]))
    row.rolls_log = [
        {**ROLL, "by": {"id": str(world.id("priya")), "name": NAMES["priya"]}}
    ]
    db.add(
        XpAward(
            campaign_id=world.campaign.id,
            amount=400,
            scope=XpAwardScope.party,
            created_at=utcnow(),
        )
    )
    await db.flush()
    return sheet


def _sheet_view(body: dict) -> dict:
    """A sheet as a reader has it, without what is this server's own."""
    return {
        "status": body["status"],
        "kind": body["entity_kind"],
        "system": body["system"]["key"],
        "definition": {
            k: body["definition"][k] for k in ("version", "name", "digest", "status")
        },
        "data": body["data"],
        "values": body["values"],
        "derivations": body["derivations"],
        "absent": body["absent"],
        "resources": body["resources"],
        "overrides": body["overrides"],
        "entries": [
            (
                r["name"],
                r["field"],
                r["fields"],
                r["gone"],
                (r["entry"] or {}).get("name"),
            )
            for r in body["entries"]
        ],
        "locked": body["locked_paths"],
        "advancement": body["advancement"],
        "access": body["access"],
        "prose": body["prose"],
    }


async def _sheet_as(api, who: str, campaign_id, page_id) -> dict:
    return await _ok(
        await api(who, "GET", f"{_base(campaign_id)}/lore/{page_id}/sheet")
    )


async def test_a_characters_sheet_comes_back_whole_for_its_player_and_the_gm(
    api, world, db
):
    made = await _seed_character(api, world, db)
    old = world.campaign.id
    old_page = uuid.UUID(made["lore_entry_id"])
    old_versions = (
        await db.scalars(
            select(CharacterSheetVersion).where(
                CharacterSheetVersion.sheet_id == uuid.UUID(made["id"])
            )
        )
    ).all()
    assert len(old_versions) >= 2

    new_id, data = await _moved(api, world, db, "priya", "marcus", "ade")
    page = (await _pages(db, new_id))["Ossian Vale"]

    # ── The file ─────────────────────────────────────────────────────────
    written = _file_page(data, "Ossian Vale")["sheet"]
    assert written["definition"] == {
        "system": "pf2e",
        "system_name": written["definition"]["system_name"],
        "entity_kind": "character",
        "version": 1,
        "key": "pf2e-character",
        "name": written["definition"]["name"],
        "source": "builtin",
        "digest": made["definition"]["digest"],
    }
    assert written["field_visibility"]["name"] == {"kind": "table"}
    assert written["field_visibility"]["ancestry"]["kind"] == "mine"
    assert written["field_visibility"]["background"]["kind"] == "chosen"
    assert written["locked_paths"] == ["level"]
    assert written["history"] == {"versions_left_behind": len(old_versions)}
    # People by member key: no account's id is in a sheet, or anywhere else.
    everything = json.dumps(data)
    for who in ("priya", "marcus", "dana"):
        assert str(world.id(who)) not in everything, who
    priya_key = next(m["key"] for m in data["members"] if m["display_name"] == "Priya")
    assert written["rolls_log"][0]["by"] == {"member_key": priya_key, "name": "Priya"}
    assert written["entries"][0]["added_by_member_key"] == priya_key
    # A built-in definition is on every server: the file names it only.
    assert [
        (d["system"], d["entity_kind"], d["source"], d["document"])
        for d in data["sheet_definitions"]
    ] == [("pf2e", "character", "builtin", None)]
    assert data["campaign"]["game_system_key"] == "pf2e"
    assert data["campaign"]["advancement"] == "xp"

    # ── The new campaign ─────────────────────────────────────────────────
    campaign = await db.get(Campaign, new_id)
    assert campaign.game_system_id == world.campaign.game_system_id
    sheet = await db.scalar(
        select(CharacterSheet).where(CharacterSheet.lore_entry_id == page.id)
    )
    old_sheet = await db.get(CharacterSheet, uuid.UUID(made["id"]))
    # Under the definition it was made under: the same row, not another.
    assert sheet.definition_id == old_sheet.definition_id
    assert sheet.campaign_id == new_id and sheet.status == "active"
    assert sheet.created_at == old_sheet.created_at
    # History starts again, as a page's does: one version, the importer's.
    versions = (
        await db.scalars(
            select(CharacterSheetVersion).where(
                CharacterSheetVersion.sheet_id == sheet.id
            )
        )
    ).all()
    assert [(v.number, v.kind, v.author_id) for v in versions] == [
        (1, "import", world.id("dana"))
    ]
    assert versions[0].summary == sheet_archive.IMPORT_SUMMARY
    assert versions[0].data == sheet.data
    # Named people become the GMs'; the table's stays the table's.
    assert sheet.field_visibility == {
        "name": {"kind": "table"},
        "ancestry": {"kind": "gm"},
        "background": {"kind": "gm"},
    }
    assert sheet.rolls_log == [{**ROLL, "by": {"id": None, "name": "Priya"}}]
    assert [r["added_by"] for r in sheet.entries] == [None]
    # The page's printed block is this sheet's, written from it.
    assert page.stats["kind"] == "sheet" and page.stats["sheet_id"] == str(sheet.id)

    # The GM, and the player whose character it is (through her
    # placeholder), read the sheet they read before: every value, the damage
    # taken, the dagger still found in its pack, the XP the ledger gave.
    for who in ("dana", "priya"):
        was = _sheet_view(await _sheet_as(api, who, old, old_page))
        now = _sheet_view(await _sheet_as(api, who, new_id, page.id))
        assert now == was, who
    now = await _sheet_as(api, "priya", new_id, page.id)
    assert now["access"]["role"] == "owner" and now["access"]["can_edit"]
    assert now["data"]["level"] == 6 and now["values"]["xp.current"] == 400
    assert now["resources"]["hp"]["current"] == now["values"]["hp.max"] - 9
    assert now["entries"][0]["gone"] is None
    assert now["rolls_log"] == [{**ROLL, "by": {"id": None, "name": "Priya"}}]
    assert now["updated_by"]["name"] == "Dana"

    # The lock holds: the player may not change her level.
    response = await api(
        "priya",
        "PATCH",
        f"{_base(new_id)}/sheets/{sheet.id}",
        json={"expected_version": now["version"], "data": {"level": 7}},
    )
    assert response.status_code == 403, response.text

    # Marcus was named for one field. He reads it there, and not here; and
    # nothing here that he did not read there.
    was = _sheet_view(await _sheet_as(api, "marcus", old, old_page))
    now = _sheet_view(await _sheet_as(api, "marcus", new_id, page.id))
    assert "background" in was["data"] and "background" not in now["data"]
    assert "ancestry" not in was["data"] and "ancestry" not in now["data"]
    assert set(now["data"]) == set(was["data"]) - {"background"}
    assert set(now["values"]) <= set(was["values"])
    assert {k: now["data"][k] for k in now["data"]} == {
        k: was["data"][k] for k in now["data"]
    }
    # Ade, outside the party, reads what the table reads: the same in both.
    was = _sheet_view(await _sheet_as(api, "ade", old, old_page))
    now = _sheet_view(await _sheet_as(api, "ade", new_id, page.id))
    assert now == was and set(now["data"]) == {"name"}

    # And the page's block, to each of them.
    for who in ("dana", "priya", "ade"):
        was = await _ok(await api(who, "GET", f"{_base(old)}/lore/{old_page}"))
        now = await _ok(await api(who, "GET", f"{_base(new_id)}/lore/{page.id}"))
        assert (now["entry"]["stats"] or {}).get("block") == (
            was["entry"]["stats"] or {}
        ).get("block"), who


async def test_a_character_still_being_started_stays_behind(api, world, db):
    made = await _seed_character(api, world, db)
    row = await db.get(CharacterSheet, uuid.UUID(made["id"]))
    row.status = "creating"
    await db.flush()
    content, _archive, data = await _export(api, world)
    assert _file_page(data, "Ossian Vale")["sheet"] is None
    assert data["sheet_definitions"] == []
    new_id = await _import(api, content)
    assert await _rows(db, CharacterSheet, new_id) == []


# ── Stat blocks ──────────────────────────────────────────────────────────────

SHOWN = "Odile Marsh"
FOR_ONE = "Hesper Lune"
BINNED = "The Saltmaw eel"


async def _creature(api, world, db, title: str, **page) -> dict:
    entry = await _page(db, world, title, LoreType.npc, audience_kind="table", **page)
    data = {**_data("pf2e/fixtures/odile-marsh-block.json"), "name": title}
    return await _ok(
        await api(
            "dana",
            "POST",
            f"{_base(world.campaign.id)}/lore/{entry.id}/sheet",
            json={"data": data},
        ),
        201,
    )


async def _seed_creatures(api, world, db) -> dict[str, dict]:
    from app.services import game_system_service

    systems = await game_system_service.ensure_builtin_systems(db)
    world.campaign.game_system_id = systems["pf2e"].id
    await db.flush()
    base = _base(world.campaign.id)
    sheets = {t: await _creature(api, world, db, t) for t in (SHOWN, FOR_ONE, BINNED)}
    # Shown to the table (D206), and one line of it to everyone at it.
    await _ok(
        await api(
            "dana",
            "POST",
            f"{base}/sheets/{sheets[SHOWN]['id']}/reveal",
            json={"groups": ["identity"], "targets": []},
        )
    )
    for title, visibility in (
        (SHOWN, {"perception": {"kind": "table"}}),
        (
            FOR_ONE,
            {
                "identity": {
                    "kind": "chosen",
                    "people": [{"user_id": str(world.id("priya"))}],
                }
            },
        ),
    ):
        current = await _sheet_as(
            api, "dana", world.campaign.id, sheets[title]["lore_entry_id"]
        )
        await _ok(
            await api(
                "dana",
                "PATCH",
                f"{base}/sheets/{current['id']}",
                json={"expected_version": current["version"], "visibility": visibility},
            )
        )
    return sheets


async def _block_as(api, who: str, campaign_id, page_id) -> list | None:
    body = await _ok(await api(who, "GET", f"{_base(campaign_id)}/lore/{page_id}"))
    stats = body["entry"]["stats"]
    return stats["block"] if stats else None


async def test_a_block_shown_to_the_table_stays_shown_and_one_for_one_person_is_the_gms(
    api, world, db
):
    sheets = await _seed_creatures(api, world, db)
    old = world.campaign.id
    new_id, data = await _moved(api, world, db, "priya", "ade")
    pages = await _pages(db, new_id)

    assert _file_page(data, FOR_ONE)["sheet"]["field_visibility"]["identity"] == {
        "kind": "chosen",
        "member_keys": [
            next(m["key"] for m in data["members"] if m["display_name"] == "Priya")
        ],
        "characters": [],
    }
    # The printed block names its people the same way.
    assert str(world.id("priya")) not in json.dumps(data)

    # Shown to the table: Priya (in the party) and Ade (outside it) each read
    # the lines they read before, and the GM the whole block.
    old_shown = uuid.UUID(sheets[SHOWN]["lore_entry_id"])
    for who in ("dana", "priya", "ade"):
        was = await _block_as(api, who, old, old_shown)
        now = await _block_as(api, who, new_id, pages[SHOWN].id)
        assert now == was and now, who
    assert len(await _block_as(api, "priya", new_id, pages[SHOWN].id)) > len(
        await _block_as(api, "ade", new_id, pages[SHOWN].id)
    )
    assert len(await _block_as(api, "dana", new_id, pages[SHOWN].id)) > len(
        await _block_as(api, "priya", new_id, pages[SHOWN].id)
    )

    # Shown to Priya alone: she read it there. Here it is the GMs' until one
    # shows it again (D263), on the page and on the sheet.
    old_one = uuid.UUID(sheets[FOR_ONE]["lore_entry_id"])
    assert await _block_as(api, "priya", old, old_one)
    assert await _block_as(api, "priya", new_id, pages[FOR_ONE].id) is None
    assert await _block_as(api, "ade", new_id, pages[FOR_ONE].id) is None
    assert await _block_as(api, "dana", new_id, pages[FOR_ONE].id) == (
        await _block_as(api, "dana", old, old_one)
    )
    sheet = await _sheet_as(api, "dana", new_id, pages[FOR_ONE].id)
    assert sheet["visibility"]["identity"]["kind"] == "gm"
    assert (await _sheet_as(api, "priya", new_id, pages[FOR_ONE].id))["data"] == {}
    row = await db.scalar(
        select(CharacterSheet).where(CharacterSheet.lore_entry_id == pages[FOR_ONE].id)
    )
    assert row.field_visibility == {"identity": {"kind": "gm"}}
    assert pages[FOR_ONE].stats["visibility"]["name"] == {"kind": "gm"}
    shown = await db.scalar(
        select(CharacterSheet).where(CharacterSheet.lore_entry_id == pages[SHOWN].id)
    )
    assert shown.field_visibility == {
        "identity": {"kind": "party"},
        "perception": {"kind": "table"},
    }


async def test_a_blocks_file_under_wiki_is_the_gms_view_with_the_hidden_lines_marked(
    api, world, db
):
    await _seed_creatures(api, world, db)
    _content, archive, _data = await _export(api, world)
    text = archive.read("wiki/npc_Odile_Marsh.md").decode("utf-8")
    assert "## Stat block" in text
    lines = text.split("## Stat block")[1].split("\n## ")[0].strip().split("\n")
    # The table reads the perception line; the armour class it does not.
    perception = next(i for i, line in enumerate(lines) if "Perception" in line)
    assert not lines[perception + 1].startswith("  - Visibility")
    armour = next(i for i, line in enumerate(lines) if line.startswith("- AC"))
    assert lines[armour + 1] == "  - Visibility: gm"


async def test_a_sheet_on_a_binned_page_goes_into_the_bin_and_reaches_no_player(
    api, world, db
):
    sheets = await _seed_creatures(api, world, db)
    old_page = sheets[BINNED]["lore_entry_id"]
    response = await api(
        "dana", "DELETE", f"{_base(world.campaign.id)}/lore/{old_page}"
    )
    assert response.status_code < 300, response.text
    content, archive, data = await _export(api, world)

    binned = next(p for p in data["wiki_bin"]["pages"] if p["title"] == BINNED)
    assert binned["sheet"]["data"]["name"] == BINNED
    assert all(p["title"] != BINNED for p in data["lore_entries"])
    for name in archive.namelist():
        if name != "data.json":
            assert BINNED not in archive.read(name).decode("utf-8"), name

    new_id = await _import(api, content)
    await _claim(api, world, new_id, "priya")
    page = (await _pages(db, new_id))[BINNED]
    assert page.deleted_at is not None
    sheet = await db.scalar(
        select(CharacterSheet).where(CharacterSheet.lore_entry_id == page.id)
    )
    assert sheet is not None and sheet.data["name"] == BINNED
    for who in ("priya", "dana"):
        for url in (f"/lore/{page.id}/sheet", f"/sheets/{sheet.id}/resources"):
            response = await api(who, "GET", _base(new_id) + url)
            assert response.status_code == 404, (who, url, response.text)
    listed = await api("priya", "GET", f"{_base(new_id)}/sheets/editable")
    assert BINNED not in listed.text
    # Restore brings the sheet back with its page.
    await _ok(await api("dana", "POST", f"{_base(new_id)}/lore/{page.id}/restore"))
    back = await _sheet_as(api, "dana", new_id, page.id)
    assert back["data"]["name"] == BINNED and back["values"]["ac"] == 20


async def test_an_unidentified_creatures_true_name_reaches_no_player(api, world, db):
    """A sheet's own name is written with the name the table knows the page
    by, and the import carries it as it is."""
    from app.services import game_system_service

    systems = await game_system_service.ensure_builtin_systems(db)
    world.campaign.game_system_id = systems["pf2e"].id
    entry = await _page(
        db,
        world,
        "Hesper Lune, the forger",
        LoreType.npc,
        audience_kind="table",
        player_title="A hooded cartographer",
    )
    made = await _ok(
        await api(
            "dana", "POST", f"{_base(world.campaign.id)}/lore/{entry.id}/sheet", json={}
        ),
        201,
    )
    await _ok(
        await api(
            "dana",
            "POST",
            f"{_base(world.campaign.id)}/sheets/{made['id']}/reveal",
            json={"groups": ["identity"], "targets": []},
        )
    )
    new_id, _data = await _moved(api, world, db, "priya")
    page = (await _pages(db, new_id))["Hesper Lune, the forger"]
    for url in (f"/lore/{page.id}", f"/lore/{page.id}/sheet", "/lore"):
        response = await api("priya", "GET", _base(new_id) + url)
        assert response.status_code == 200, response.text
        assert "the forger" not in response.text, url
    assert (
        "A hooded cartographer"
        in (await api("priya", "GET", f"{_base(new_id)}/lore/{page.id}")).text
    )


# ── A definition that is not built in ────────────────────────────────────────


async def _seed_pack_block(api, world, db) -> tuple[GameSystem, dict]:
    system = await _test_system(db, world)
    entry = await _page(db, world, "The harbour pilot", LoreType.npc)
    made = await _ok(
        await api(
            "dana",
            "POST",
            f"{_base(world.campaign.id)}/lore/{entry.id}/sheet",
            json={"data": {"level": 3, "dex": 2, "concept": "Knows the bar."}},
        ),
        201,
    )
    return system, made


async def _count(db, model) -> int:
    return await db.scalar(select(func.count()).select_from(model))


async def test_a_sheet_under_a_packs_definition_comes_in_under_that_definition_only(
    api, world, db
):
    system, made = await _seed_pack_block(api, world, db)
    content, _archive, data = await _export(api, world)

    # The file carries the document of a definition that is not built in.
    [carried] = data["sheet_definitions"]
    assert carried["source"] == "pack" and carried["system"] == system.key
    assert carried["document"] == TEST_CREATURE
    assert carried["digest"] == made["definition"]["digest"]

    # Every server has the built-in ones (here, written on first use).
    await sheet_definitions_service.ensure_builtin(db)
    definitions, systems = (
        await _count(db, SheetDefinition),
        await _count(db, GameSystem),
    )
    # On a server that has it (this one): the same definition, by its digest.
    report: dict = {}
    campaign = await import_service.import_campaign(
        Archive.from_bytes(content), world.users["dana"], db, report
    )
    assert report["sheets_left_out"] == [] and report["files_left_out"] == []
    page = (await _pages(db, campaign.id))["The harbour pilot"]
    sheet = await db.scalar(
        select(CharacterSheet).where(CharacterSheet.lore_entry_id == page.id)
    )
    old = await db.get(CharacterSheet, uuid.UUID(made["id"]))
    assert sheet.definition_id == old.definition_id
    assert campaign.game_system_id == system.id
    body = await _sheet_as(api, "dana", campaign.id, page.id)
    assert body["values"]["ac"] == 12 and body["data"]["concept"] == "Knows the bar."
    # And it can be edited on arrival.
    saved = await _ok(
        await api(
            "dana",
            "PATCH",
            f"{_base(campaign.id)}/sheets/{sheet.id}",
            json={"expected_version": body["version"], "data": {"dex": 3}},
        )
    )
    assert saved["values"]["ac"] == 13

    # On a server that does not: the same version of the same system, with
    # another document; or no such system at all. The sheet is left out and
    # said so. It is never put under the definition that is there, and
    # nothing is installed: only an administrator's pack brings one (L9).
    for change in ({"digest": "0" * 64}, {"system": "a-system-nobody-has"}):
        other = copy.deepcopy(data)
        _file_page(other, "The harbour pilot")["sheet"]["definition"].update(change)
        response = import_answer(
            await api(
                "dana",
                "POST",
                "/api/campaigns/import",
                files={"file": ("export.zip", _zip(other), "application/zip")},
            )
        )
        assert response.status_code == 201, response.text
        assert response.json()["sheets_left_out"] == [
            {"page": "The harbour pilot", "rules": "Test creature, version 1"}
        ]
        new_id = uuid.UUID(response.json()["id"])
        assert await _rows(db, CharacterSheet, new_id) == []
        # The page came, with the block it printed, as every page did
        # before schema 17; the GM reads it, and it has no sheet.
        page = (await _pages(db, new_id))["The harbour pilot"]
        read = await _ok(await api("dana", "GET", f"{_base(new_id)}/lore/{page.id}"))
        assert (
            read["entry"]["stats"]["kind"] == "sheet"
            and read["entry"]["stats"]["block"]
        )
        assert read["entry"]["sheet"] is None
        missing = await api("dana", "GET", f"{_base(new_id)}/lore/{page.id}/sheet")
        assert missing.status_code == 404
    assert await _count(db, SheetDefinition) == definitions
    assert await _count(db, GameSystem) == systems


def test_a_printed_blocks_audiences_are_narrowed_whatever_wrote_the_file():
    """A page whose sheet does not come in keeps the block it printed, and
    that block names people. Schema 16 wrote account ids, which on the server
    the file came from are still somebody's."""
    someone = str(uuid.uuid4())
    stats = {
        "kind": "sheet",
        "block": [],
        "visibility": {
            "name": {"kind": "table"},
            "level": {"kind": "party"},
            "ac": {"kind": "party", "party_id": str(uuid.uuid4())},
            "hp.max": {"kind": "chosen", "user_ids": [someone]},
            "speed": {"kind": "mine", "user_id": someone},
            "senses": {"kind": "chosen", "member_keys": ["0"]},
            "traits": {"kind": "gm"},
            "size": "table",
            "rarity": None,
        },
    }
    assert sheet_archive.projection_in(stats)["visibility"] == {
        "name": {"kind": "table"},
        "level": {"kind": "party"},
        "ac": {"kind": "gm"},
        "hp.max": {"kind": "gm"},
        "speed": {"kind": "gm"},
        "senses": {"kind": "gm"},
        "traits": {"kind": "gm"},
        "size": {"kind": "gm"},
        "rarity": {"kind": "gm"},
    }
    assert someone not in json.dumps(sheet_archive.projection_in(stats))
    # An old stat envelope is not a projection, and is left as it is.
    envelope = {"system": "pf2e", "schema_version": 1, "values": {"ac": 20}}
    assert sheet_archive.projection_in(envelope) is envelope
    assert sheet_archive.projection_in(None) is None
    assert sheet_archive.projection_in({"kind": "sheet", "visibility": "x"}) == {
        "kind": "sheet",
        "visibility": {},
    }


# ── Older files, and files somebody edited ───────────────────────────────────

GOOD_SHEET = {
    "definition": {
        "system": "generic",
        "entity_kind": "creature",
        "version": 1,
        "key": "generic-creature",
        "source": "builtin",
        "digest": None,
    },
    "data": {"name": "The pilot", "concept": "Knows the bar."},
}


def _file(version: str = "17", **page) -> dict:
    """A hand-made file: one quest page and one person's page."""
    return {
        "schema_version": version,
        "campaign": {"name": "The Tuesday Tide, moved"},
        "members": [{"key": "0", "display_name": "Wren", "role": "player"}],
        "sessions": [{"key": "0", "title": "The first night", "status": "completed"}],
        "lore_entries": [
            {
                "key": "0",
                "entry_type": "quest",
                "title": "The sealed writ",
                "audience": {"kind": "table"},
                "quest": {
                    "status": "active",
                    "main": True,
                    "reward": "A favour",
                    "giver_lore_key": "1",
                    "started_session_key": "0",
                    "objectives": [
                        {"text": "Open it", "audience": {"kind": "table"}},
                        {"text": "Burn it", "audience": {"kind": "gm"}},
                        {"text": "Tell Wren", "audience": {"kind": "mine"}},
                        {"text": "For the others", "audience": {"kind": "party"}},
                    ],
                },
            },
            {
                "key": "1",
                "entry_type": "npc",
                "title": "The pilot",
                "audience": {"kind": "table"},
                "sheet": copy.deepcopy(GOOD_SHEET),
                **page,
            },
        ],
    }


async def test_a_hand_made_file_brings_its_quest_and_its_sheet(api, world, db):
    new_id = await _import(api, _zip(_file()))
    pages = await _pages(db, new_id)
    quest = await _quest_as(api, db, "dana", new_id, pages["The sealed writ"].id)
    assert quest["status"] == "active" and quest["giver"] == "The pilot"
    assert quest["started"] == "The first night"
    assert [o[3] for o in quest["objectives"]] == ["table", "gm", "gm", "party"]
    sheet = await _sheet_as(api, "dana", new_id, pages["The pilot"].id)
    assert sheet["system"]["key"] == "generic"
    assert sheet["data"] == {"name": "The pilot", "concept": "Knows the bar."}
    assert sheet["version"] == 1 and sheet["rolls_log"] == []


@pytest.mark.parametrize("version", ["15", "16"])
async def test_an_older_file_brings_neither_and_imports_as_it_always_did(
    api, world, db, version
):
    """16 and earlier never carried a quest's details or a sheet. A file that
    claims one of them and has the keys all the same gets nothing out of
    them: not a quest's row, not a sheet, and no refusal for what is in them."""
    file = _file(version)
    file["lore_entries"][0]["quest"] = "not a quest at all"
    file["lore_entries"][1]["sheet"] = ["nor", "a", "sheet"]
    file["campaign"].update(game_system_key="pf2e", advancement="milestone")
    new_id = await _import(api, _zip(file))
    pages = await _pages(db, new_id)
    assert set(pages) == {"The sealed writ", "The pilot"}
    assert await db.get(QuestDetails, pages["The sealed writ"].id) is None
    assert await _rows(db, CharacterSheet, new_id) == []
    campaign = await db.get(Campaign, new_id)
    assert campaign.game_system_id is None and campaign.advancement == "xp"
    response = await api("dana", "GET", f"{_base(new_id)}/lore/quests")
    assert response.json() == []
    # And an award keeps being given "now", as it was.
    file = _file(version)
    file["xp_awards"] = [{"amount": 50, "created_at": "2020-01-01T00:00:00+00:00"}]
    new_id = await _import(api, _zip(file))
    [award] = await _rows(db, XpAward, new_id)
    assert award.created_at.year > 2020
    # Nor are 17's parties read, or what 17 says an award was for: a
    # ``parties`` that 17 would refuse is no refusal here, and every award is
    # the party's, as it always was.
    file = _file(version)
    file["parties"] = "not parties at all"
    file["xp_awards"] = [
        {
            "amount": 40,
            "scope": "member",
            "character": {"lore_key": "1"},
            "party_key": "9",
        }
    ]
    new_id = await _import(api, _zip(file))
    [award] = await _rows(db, XpAward, new_id)
    assert award.scope == XpAwardScope.party and award.party_id is None
    assert award.character_id is None and award.member_user_id is None


async def test_a_file_that_carries_sheets_keeps_the_day_each_award_was_given(
    api, world, db
):
    file = _file()
    file["xp_awards"] = [
        {"amount": 50, "created_at": "2020-01-01T00:00:00+00:00"},
        {"amount": 60, "created_at": "2999-01-01T00:00:00+00:00"},
        {"amount": 70, "created_at": "the day after"},
    ]
    new_id = await _import(api, _zip(file))
    years = sorted(a.created_at.year for a in await _rows(db, XpAward, new_id))
    assert years[0] == 2020 and years[1] == years[2] == utcnow().year


NUL = "a\x00b"
DEEP: dict = {}
_inner = DEEP
for _ in range(80):
    _inner["a"] = {}
    _inner = _inner["a"]

BAD_QUESTS = [
    "x",
    ["status"],
    5,
    {"status": "won"},
    {"status": None},
    {"status": ["active"]},
    {"main": "yes"},
    {"reward": {"gold": 5}},
    {"giver_note": 5},
    {"objectives": "x"},
    {"objectives": {"text": "x"}},
    {"objectives": ["x"]},
    {"objectives": [None]},
    {"objectives": [{}]},
    {"objectives": [{"text": 5}]},
    {"objectives": [{"text": "  "}]},
    {"objectives": [{"text": "x", "note": ["y"]}]},
    {"reward": NUL},
    {"reward": "\ud800"},
    {"objectives": [{"text": "x", "audience": DEEP}]},
    # Longer, or more, than the quest's own form lets a GM write (#991): a
    # file made by hand, which would come in as a quest no GM could save.
    {"objectives": [{"text": f"Step {i}"} for i in range(51)]},
    {"objectives": [{"text": "x" * 1001}]},
    {"objectives": [{"text": "x", "note": "x" * 2001}]},
    {"giver_note": "x" * 1001},
    {"reward": "x" * 2001},
]


@pytest.mark.parametrize("quest", BAD_QUESTS, ids=lambda q: json.dumps(q)[:40])
async def test_a_quest_that_is_not_one_is_the_imports_ordinary_refusal(
    world, db, quest
):
    file = _file()
    file["lore_entries"][0]["quest"] = quest
    with pytest.raises(import_service.ImportError) as refused:
        await import_service.import_campaign(
            Archive.from_bytes(_zip(file)), world.users["dana"], db
        )
    assert "The sealed writ" in str(refused.value)
    # Refused before anything was written: there is nothing to undo.
    assert not db.new and not db.dirty


async def test_a_quest_as_long_as_its_form_allows_comes_in(api, world, db):
    """The limits are the form's own, so whatever a GM could write travels."""
    file = _file()
    file["lore_entries"][0]["quest"].update(
        giver_note="x" * 1000,
        reward="x" * 2000,
        objectives=[
            {"text": "x" * 1000, "note": "x" * 2000, "audience": {"kind": "table"}}
            for _ in range(50)
        ],
    )
    new_id = await _import(api, _zip(file))
    pages = await _pages(db, new_id)
    count = await db.scalar(
        select(func.count())
        .select_from(QuestObjective)
        .where(QuestObjective.lore_entry_id == pages["The sealed writ"].id)
    )
    assert count == 50


def test_the_quest_limits_are_the_forms():
    """The import's limits and the quest form's are one set of numbers."""
    from app.routers.campaigns import QuestDetailsUpdate, QuestObjectiveIn

    def most(model, name):
        [limit] = [
            m.max_length
            for m in model.model_fields[name].metadata
            if hasattr(m, "max_length")
        ]
        return limit

    assert quest_archive.OBJECTIVES_MAX == most(QuestDetailsUpdate, "objectives")
    assert quest_archive.OBJECTIVE_TEXT_MAX == most(QuestObjectiveIn, "text")
    assert quest_archive.OBJECTIVE_NOTE_MAX == most(QuestObjectiveIn, "note")
    assert quest_archive.GIVER_NOTE_MAX == most(QuestDetailsUpdate, "giver_note")
    assert quest_archive.REWARD_MAX == most(QuestDetailsUpdate, "reward")


def _sheet(**changes) -> dict:
    return {**copy.deepcopy(GOOD_SHEET), **changes}


def _definition(**changes) -> dict:
    return _sheet(definition={**GOOD_SHEET["definition"], **changes})


ROW = {"id": "r1", "field": "inventory", "name": "A lantern"}

BAD_SHEETS = [
    "x",
    ["data"],
    7,
    _sheet(definition=None),
    _sheet(definition="generic"),
    _definition(system=5),
    _definition(system=""),
    _definition(entity_kind="vehicle"),
    _definition(version="1"),
    _definition(version=0),
    _definition(version=True),
    _definition(version=2**40),
    _definition(source="homebrew"),
    _definition(key=["generic-creature"]),
    _definition(digest=5),
    _sheet(data=["name"]),
    _sheet(data="name"),
    _sheet(entries="x"),
    _sheet(entries={"id": "r1"}),
    _sheet(entries=["x"]),
    _sheet(entries=[None]),
    _sheet(entries=[{**ROW, "id": 5}]),
    _sheet(entries=[{**ROW, "id": ""}]),
    _sheet(entries=[{**ROW, "id": "x" * 65}]),
    _sheet(entries=[ROW, ROW]),
    _sheet(entries=[{"id": "r1", "name": "No field"}]),
    _sheet(entries=[{**ROW, "name": ["A lantern"]}]),
    _sheet(entries=[{**ROW, "ref": "dagger"}]),
    _sheet(entries=[{**ROW, "ref": {"entry_id": 5}}]),
    _sheet(entries=[{**ROW, "snapshot": ["fields"]}]),
    _sheet(entries=[{**ROW, "snapshot": {"fields": "x"}}]),
    _sheet(entries=[{**ROW, "snapshot": {"level": "four"}}]),
    _sheet(entries=[{**ROW, "snapshot": {"traits": "agile"}}]),
    _sheet(entries=[{**ROW, "fields": [1]}]),
    _sheet(entries=[{**ROW, "overrides": "x"}]),
    _sheet(entries=[{**ROW, "id": str(i)} for i in range(2001)]),
    _sheet(resources=["hp"]),
    _sheet(resources={"conditions": ["frightened"]}),
    _sheet(resources={"conditions": {"frightened": 1}}),
    _sheet(resources={"conditions": {"frightened": {"ref": "x"}}}),
    _sheet(overrides=["ac"]),
    _sheet(overrides={"ac": 20}),
    _sheet(overrides={"ac": {"value": "20", "reason": "x"}}),
    _sheet(overrides={"ac": {"value": True, "reason": "x"}}),
    _sheet(overrides={"ac": {"value": 20, "reason": 5}}),
    _sheet(field_visibility=["name"]),
    _sheet(field_visibility={"name": "table"}),
    _sheet(field_visibility={"name": None}),
    _sheet(locked_paths="level"),
    _sheet(locked_paths=[5]),
    _sheet(rolls_log="x"),
    _sheet(rolls_log=["x"]),
    _sheet(rolls_log=[{"id": "r"}]),
    _sheet(rolls_log=[{"id": 1, "generator": "hp", "method": "roll"}]),
    _sheet(rolls_log=[{"id": "r", "generator": "hp", "method": "roll", "results": 7}]),
    _sheet(
        rolls_log=[
            {"id": "r", "generator": "hp", "method": "roll", "results": [{"dice": "x"}]}
        ]
    ),
    _sheet(
        rolls_log=[
            {
                "id": "r",
                "generator": "hp",
                "method": "roll",
                "results": [{"dice": [{"sides": "d8", "value": 7}]}],
            }
        ]
    ),
    _sheet(
        rolls_log=[
            {"id": "r", "generator": "hp", "method": "roll", "level": "six"},
        ]
    ),
    _sheet(
        rolls_log=[
            {"id": str(i), "generator": "hp", "method": "roll"} for i in range(201)
        ]
    ),
    _sheet(source_ref="legacy"),
    _sheet(source_ref={"legacy": "x"}),
    _sheet(source_ref={"creation": ["methods"]}),
    _sheet(source_ref={"creation": {"methods": "roll"}}),
    _sheet(source_ref={"creation": {"methods": {"hp": 5}}}),
    _sheet(source_ref={"creation": {"picked": {"class": "fighter"}}}),
    _sheet(source_ref={"levels": ["2"]}),
    _sheet(source_ref={"levels": {"2": "x"}}),
    _sheet(source_ref={"levels": {"2": {"choices": ["x"]}}}),
    _sheet(source_ref={"projected_from": "x"}),
    _sheet(data={"name": NUL}),
    _sheet(data={NUL: 1}),
    _sheet(data={"name": "\udc00"}),
    _sheet(data={"level": float("nan")}),
    _sheet(data={"level": float("inf")}),
    _sheet(data=DEEP),
]


@pytest.mark.parametrize("sheet", BAD_SHEETS, ids=lambda s: json.dumps(s)[:60])
async def test_a_sheet_that_is_not_one_is_the_imports_ordinary_refusal(
    world, db, sheet
):
    file = _file()
    file["lore_entries"][1]["sheet"] = sheet
    with pytest.raises(import_service.ImportError) as refused:
        await import_service.import_campaign(
            Archive.from_bytes(_zip(file)), world.users["dana"], db
        )
    assert "The pilot" in str(refused.value)
    assert isinstance(refused.value, archive_json.Refused)
    assert not db.new and not db.dirty


async def test_the_refusal_is_a_422_at_the_route(api, world, db):
    for where, bad in ((0, {"quest": {"status": "won"}}), (1, {"sheet": "x"})):
        file = _file()
        file["lore_entries"][where].update(bad)
        response = import_answer(
            await api(
                "dana",
                "POST",
                "/api/campaigns/import",
                files={"file": ("export.zip", _zip(file), "application/zip")},
            )
        )
        assert response.status_code == 422, response.text
        assert set(response.json()) == {"detail"}


ODD_VALUES = [
    # Values no route would have stored. None of them is a 500, on the way
    # in or on any read afterwards: it comes in and reads, or it is refused.
    {"data": {"name": 5, "concept": {"a": [1, 2]}, "attributes": "strong"}},
    {"data": {"attributes": [5, None, {"label": 7, "value": []}], "tracks": {"x": 1}}},
    {"data": {"no.such.field": {"deep": [[[]]]}, "": 0, "resources": [{"max": "x"}]}},
    {
        "resources": {
            "hp": "full",
            "no-such": [1],
            "conditions": {"dead": {"value": []}},
        }
    },
    {"entries": [{**ROW, "kind": "item", "fields": {"qty": "many"}, "ref": {}}]},
    {"entries": [{**ROW, "field": "no-such-list", "snapshot": {"fields": {"a": 1}}}]},
    {"field_visibility": {"no-such-field": {"kind": "table"}, "*": {"kind": "party"}}},
    {"locked_paths": ["no-such-field", "*", ""]},
    {"overrides": {"no-such-field": {"value": 1e300, "reason": ""}}},
    {"version": -4, "resources_rev": 2**40, "created_at": "0001-01-01T00:00:00+14:00"},
    {"source_ref": {"levels": {"x": {}}, "projected_from": {"lore_key": "nowhere"}}},
    {"source_ref": {"projected_from": {"lore_key": "0", "version": "x"}}},
]


@pytest.mark.parametrize("odd", ODD_VALUES, ids=lambda o: json.dumps(o)[:60])
async def test_odd_values_in_a_sheet_are_never_a_500(api, world, db, odd):
    file = _file()
    file["lore_entries"][1]["sheet"].update(odd)
    response = import_answer(
        await api(
            "dana",
            "POST",
            "/api/campaigns/import",
            files={"file": ("export.zip", _zip(file), "application/zip")},
        )
    )
    assert response.status_code in (201, 422), response.text
    if response.status_code == 422:
        assert "The pilot" in response.json()["detail"]
        return
    new_id = response.json()["id"]
    page = (await _pages(db, uuid.UUID(new_id)))["The pilot"]
    sheet = await db.scalar(
        select(CharacterSheet).where(CharacterSheet.lore_entry_id == page.id)
    )
    assert 1 <= sheet.version < 2**31 and 0 <= sheet.resources_rev < 2**31
    for url in (
        f"/lore/{page.id}",
        f"/lore/{page.id}/sheet",
        f"/sheets/{sheet.id}/resources",
        f"/sheets/{sheet.id}/versions",
        f"/sheets/{sheet.id}/export",
        f"/sheets/{sheet.id}/rests",
        f"/sheets/{sheet.id}/reveal",
        "/lore",
        "/export",
    ):
        read = await api("dana", "GET", _base(new_id) + url)
        assert read.status_code == 200, (url, read.text)


async def test_two_pages_cannot_share_a_quest_or_a_sheet(api, world, db):
    """The details and the sheet are on the page's own object, so two pages
    that share a key (a file made by hand) each keep their own: there is no
    list of keys for them to collide in."""
    file = _file()
    twin = copy.deepcopy(file["lore_entries"][1])
    twin["title"] = "The pilot's brother"
    twin["sheet"]["data"]["name"] = "The pilot's brother"
    file["lore_entries"].append(twin)
    file["wiki_bin"] = {"pages": [{**copy.deepcopy(twin), "title": "A binned twin"}]}
    new_id = await _import(api, _zip(file))
    pages = await _pages(db, new_id)
    sheets = await _rows(db, CharacterSheet, new_id)
    assert len(sheets) == 3
    assert {s.lore_entry_id for s in sheets} == {
        pages[t].id for t in ("The pilot", "The pilot's brother", "A binned twin")
    }
    assert pages["A binned twin"].deleted_at is not None


async def test_a_sheet_that_cannot_be_read_once_written_refuses_the_import(
    world, db, monkeypatch
):
    """The last check: each sheet is read once the way the importer's page
    will read it. Whatever a reader trips on is the import's refusal, naming
    the page, and not a campaign whose page fails every time it is opened."""

    async def trips(*_args, **_kwargs):
        raise KeyError("a reader's own bug, or a value no check foresaw")

    monkeypatch.setattr(sheet_archive.S, "sheet_out", trips)
    with pytest.raises(import_service.ImportError) as refused:
        await import_service.import_campaign(
            Archive.from_bytes(_zip(_file())), world.users["dana"], db
        )
    assert "The sheet of page 'The pilot' could not be read" in str(refused.value)
    assert "nothing was imported" in str(refused.value)


async def test_a_generated_definition_is_made_again_where_the_schema_is_and_matched(
    api, world, db
):
    """A pack's system with an old stat schema gets its creature definition
    generated from that schema (D205). The same schema makes the same
    document, so a server that has the system and has not made the definition
    yet makes it, and the digest says it is the one the sheet was made under."""
    from sqlalchemy import delete

    from tests.sheets.test_stat_block_conversion import _starfall

    starfall = await _starfall(db)
    world.campaign.game_system_id = starfall.id
    await db.flush()
    page = await _page(db, world, "Void Skiff", LoreType.creature)
    made = await _ok(
        await api(
            "dana", "POST", f"{_base(world.campaign.id)}/lore/{page.id}/sheet", json={}
        ),
        201,
    )
    content, _archive, data = await _export(api, world)
    [carried] = data["sheet_definitions"]
    assert carried["source"] == "generated" and carried["document"]["sheet"]

    # The other server: the system and its schema, no sheet and no definition.
    old_definition = uuid.UUID(made["definition"]["id"])
    await db.execute(
        delete(CharacterSheet).where(CharacterSheet.id == uuid.UUID(made["id"]))
    )
    await db.execute(
        delete(SheetDefinition).where(SheetDefinition.id == old_definition)
    )
    await db.flush()

    report: dict = {}
    campaign = await import_service.import_campaign(
        Archive.from_bytes(content), world.users["dana"], db, report
    )
    assert report["sheets_left_out"] == [] and report["files_left_out"] == []
    [sheet] = await _rows(db, CharacterSheet, campaign.id)
    definition = await db.get(SheetDefinition, sheet.definition_id)
    assert definition.id != old_definition and definition.source == "generated"
    assert definition.digest == carried["digest"]
    assert definition.system_id == starfall.id

    # A file that says its sheet was made under another document of the same
    # name gets no sheet: the one this server generates is not that one.
    other = copy.deepcopy(data)
    _file_page(other, "Void Skiff")["sheet"]["definition"]["digest"] = "f" * 64
    report = {}
    campaign = await import_service.import_campaign(
        Archive.from_bytes(_zip(other)), world.users["dana"], db, report
    )
    assert [left["page"] for left in report["sheets_left_out"]] == ["Void Skiff"]
    assert await _rows(db, CharacterSheet, campaign.id) == []


async def test_a_sheet_on_a_page_that_is_not_a_persons_reads_without_a_500(
    api, world, db
):
    """Only a person's or a creature's page gets a sheet through the routes,
    but a page's kind can be changed afterwards, and a file can say anything."""
    file = _file()
    file["lore_entries"][0]["sheet"] = copy.deepcopy(GOOD_SHEET)
    new_id = await _import(api, _zip(file))
    page = (await _pages(db, new_id))["The sealed writ"]
    for url in (f"/lore/{page.id}", f"/lore/{page.id}/sheet", "/lore", "/lore/quests"):
        response = await api("dana", "GET", _base(new_id) + url)
        assert response.status_code == 200, (url, response.text)


# ── XP after a move (D204, D254, D260) ───────────────────────────────────────

WATCH = "The Tuesday Watch"


async def _seed_xp(api, world, db) -> dict[str, uuid.UUID]:
    """Four characters with PF2e sheets, in four places: Ossian in the main
    party, Wren moved to a second one, Bastian Crowe retired from the main
    one, Old Bastian never in any. Then five awards, one of each kind.
    Returns each character's page."""
    from app.models.party import Party, PartyMember
    from app.services import game_system_service, party_service

    systems = await game_system_service.ensure_builtin_systems(db)
    world.campaign.game_system_id = systems["pf2e"].id
    pages = {}
    for name in ("Ossian Vale", "Wren Halloway", "Bastian Crowe", "Old Bastian"):
        page = await _page(db, world, name, LoreType.player_character)
        world.characters[name].lore_entry_id = page.id
        pages[name] = page.id
        await db.flush()
        await _ok(
            await api(
                "dana",
                "POST",
                f"{_base(world.campaign.id)}/lore/{page.id}/sheet",
                json={"data": {"level": 1}},
            ),
            201,
        )

    # The main party takes every active character never placed: Ossian, Wren
    # and Bastian Crowe. (Old Bastian is not active, and is in none.)
    main = await party_service.ensure_main_party(db, world.campaign.id)
    watch = Party(campaign_id=world.campaign.id, name=WATCH)
    db.add(watch)
    await db.flush()

    async def span(name: str) -> PartyMember:
        return await db.scalar(
            select(PartyMember).where(
                PartyMember.character_id == world.characters[name].id,
                PartyMember.left_at.is_(None),
            )
        )

    now = utcnow()
    moved = await span("Wren Halloway")
    moved.left_at, moved.left_reason = now, "left"
    retired = await span("Bastian Crowe")
    retired.left_at, retired.left_reason = now, "retired"
    await db.flush()
    db.add(
        PartyMember(
            party_id=watch.id, character_id=world.characters["Wren Halloway"].id
        )
    )
    await db.flush()

    def award(amount: int, note: str, **kw) -> None:
        db.add(
            XpAward(
                campaign_id=world.campaign.id,
                amount=amount,
                note=note,
                created_at=utcnow(),
                **kw,
            )
        )

    award(300, "to no party", scope=XpAwardScope.party)
    award(200, "to the main party", scope=XpAwardScope.party, party_id=main.id)
    award(500, "to the Watch", scope=XpAwardScope.party, party_id=watch.id)
    award(
        1100,
        "to Ossian alone",
        scope=XpAwardScope.member,
        character_id=world.characters["Ossian Vale"].id,
        member_user_id=world.id("priya"),
    )
    award(
        150,
        "to Bastian alone",
        scope=XpAwardScope.member,
        character_id=world.characters["Bastian Crowe"].id,
        member_user_id=world.id("tomas"),
    )
    await db.flush()
    return pages


async def _xp_as(api, campaign_id, pages: dict) -> dict[str, tuple]:
    """Each character's XP and whether a level is waiting, as the GM's page
    reads its sheet."""
    out = {}
    for name, page_id in pages.items():
        body = await _sheet_as(api, "dana", campaign_id, page_id)
        out[name] = (
            body["values"]["xp.current"],
            body["advancement"]["level_waiting"],
        )
    return out


async def test_every_character_has_the_xp_it_had_and_no_level_waits_that_did_not(
    api, world, db
):
    from app.models.campaign_character import CampaignCharacter
    from app.models.party import Party, PartyMember
    from app.services.audience_service import load_roster

    old_pages = await _seed_xp(api, world, db)
    was = await _xp_as(api, world.campaign.id, old_pages)
    assert was == {
        # No party's, the main party's, and his own: a level is waiting.
        "Ossian Vale": (1600, True),
        # The Watch's only: she left the main party.
        "Wren Halloway": (500, False),
        # His own only: a retired character gets none of the party's (D260).
        "Bastian Crowe": (150, False),
        # In no party, ever: what was given to no party (D254).
        "Old Bastian": (300, False),
    }

    content, _archive, data = await _export(api, world)
    assert [(p["name"], p["is_main"]) for p in data["parties"]] == [
        ("The party", True),
        (WATCH, False),
    ]
    assert sorted(
        (a["note"], a["scope"], a["party_key"], (a["character"] or {}).get("name"))
        for a in data["xp_awards"]
    ) == [
        ("to Bastian alone", "member", None, "Bastian Crowe"),
        ("to Ossian alone", "member", None, "Ossian Vale"),
        ("to no party", "party", None, None),
        ("to the Watch", "party", "1", None),
        ("to the main party", "party", "0", None),
    ]

    new_id = await _import(api, content)
    found = await _pages(db, new_id)
    new_pages = {name: found[name].id for name in old_pages}

    # The ledger holds each award as what it was: never all the one party's.
    parties = {p.id: p.name for p in await _rows(db, Party, new_id)}
    awards = {a.note: a for a in await _rows(db, XpAward, new_id)}
    assert {
        note: (a.scope.value, parties.get(a.party_id)) for note, a in awards.items()
    } == {
        "to no party": ("party", None),
        "to the main party": ("party", "The party"),
        "to the Watch": ("party", WATCH),
        "to Ossian alone": ("member", None),
        "to Bastian alone": ("member", None),
    }

    # Before anybody is claimed: a character's own award is nobody's yet, so
    # it counts for no sheet (and never for every sheet). The rest is right
    # already, by each character's page.
    assert await _xp_as(api, new_id, new_pages) == {
        "Ossian Vale": (500, False),
        "Wren Halloway": (500, False),
        "Bastian Crowe": (0, False),
        "Old Bastian": (300, False),
    }

    # The GM gives the placeholders to their accounts.
    for who in ("priya", "marcus", "tomas"):
        await _claim(api, world, new_id, who)
    assert await _xp_as(api, new_id, new_pages) == was

    # Each character is where it was: Ossian in the main party, Wren in the
    # Watch, Bastian Crowe retired from the main one and not put back in it.
    spans = (
        await db.execute(
            select(Party.name, PartyMember)
            .join(PartyMember, PartyMember.party_id == Party.id)
            .where(Party.campaign_id == new_id)
        )
    ).all()
    names = {
        c.id: c.name
        for c in (
            await db.scalars(
                select(CampaignCharacter).where(CampaignCharacter.campaign_id == new_id)
            )
        ).all()
    }
    assert sorted(
        (names[m.character_id], party, m.left_reason or "")
        for party, m in spans
        if m.character_id is not None
    ) == [
        ("Bastian Crowe", "The party", "retired"),
        ("Ossian Vale", "The party", ""),
        ("Wren Halloway", WATCH, ""),
        ("Wren Halloway", "The party", "left"),
    ]
    assert all(m.lore_entry_id is None for _party, m in spans)
    # And the awards that waited are the characters' again.
    for note, name in (
        ("to Ossian alone", "Ossian Vale"),
        ("to Bastian alone", "Bastian Crowe"),
    ):
        await db.refresh(awards[note])
        assert names[awards[note].character_id] == name
    sheet = await db.scalar(
        select(CharacterSheet).where(
            CharacterSheet.lore_entry_id == new_pages["Ossian Vale"]
        )
    )
    await db.refresh(sheet)
    assert sheet_archive.AWARDS_WAITING not in sheet.source_ref
    # Marcus, in the Watch, is not in the main party for what it may read.
    roster = await load_roster(db, new_id)
    assert roster.viewer(world.id("priya")).in_party is True
    assert roster.viewer(world.id("marcus")).in_party is False


async def test_an_award_to_a_party_the_file_does_not_hold_is_nobodys(api, world, db):
    """A file made by hand, or one whose party was left out: the award must
    not become the main party's. It is in the ledger, and in no sheet."""
    file = _file()
    file["lore_entries"][1].update(entry_type="player_character")
    file["lore_entries"][1]["sheet"]["definition"].update(
        entity_kind="character", key="generic-character"
    )
    file["lore_entries"][1]["sheet"]["source_ref"] = {
        sheet_archive.AWARDS_WAITING: [str(uuid.uuid4())]
    }
    file["parties"] = [{"key": "0", "name": "The party", "is_main": True}]
    file["xp_awards"] = [
        {"amount": 40, "scope": "party", "party_key": "7", "note": "gone party"},
        {"amount": 50, "scope": "party", "party_key": "0", "note": "main"},
        {"amount": 60, "scope": "member", "note": "somebody not in the file"},
        {"amount": 70, "scope": "member", "character": {"lore_key": "9"}, "note": "x"},
    ]
    new_id = await _import(api, _zip(file))
    awards = {a.note: a for a in await _rows(db, XpAward, new_id)}
    assert awards["gone party"].scope == XpAwardScope.member
    assert awards["gone party"].party_id is None
    assert awards["main"].scope == XpAwardScope.party and awards["main"].party_id
    assert awards["somebody not in the file"].scope == XpAwardScope.member
    assert all(
        a.character_id is None and a.member_user_id is None for a in awards.values()
    )
    sheet = await db.scalar(
        select(CharacterSheet).where(CharacterSheet.campaign_id == new_id)
    )
    # A file cannot say which awards a sheet is waiting for.
    assert sheet_archive.AWARDS_WAITING not in sheet.source_ref
    page = (await _pages(db, new_id))["The pilot"]
    body = await _sheet_as(api, "dana", new_id, page.id)
    assert body["status"] == "active"


BAD_PARTIES = [
    "x",
    {"name": "The party"},
    ["x"],
    [{"name": 5}],
    [{"name": "  "}],
    [{}],
    [{"name": "The party", "members": "x"}],
    [{"name": "The party", "members": ["x"]}],
    [{"name": NUL}],
]


@pytest.mark.parametrize("parties", BAD_PARTIES, ids=lambda p: json.dumps(p)[:40])
async def test_parties_that_are_not_parties_are_the_imports_ordinary_refusal(
    world, db, parties
):
    file = _file()
    file["parties"] = parties
    with pytest.raises(import_service.ImportError):
        await import_service.import_campaign(
            Archive.from_bytes(_zip(file)), world.users["dana"], db
        )
    assert not db.new and not db.dirty


async def test_odd_members_of_a_party_are_left_out_and_never_a_500(api, world, db):
    from app.models.party import Party, PartyMember

    file = _file()
    member = {"lore_key": "1"}
    file["parties"] = [
        {
            "key": "0",
            "name": "The party",
            "is_main": True,
            "lore_key": {"a": 1},
            "members": [
                member,
                # A second current span for one page: one party at a time.
                member,
                {"lore_key": "nowhere"},
                {"character": {"name": "No page"}},
                {"character": "x", "lore_key": 1, "left_at": "never", "role": 5},
                {"lore_key": "0", "left_reason": "eaten", "joined_reason": []},
            ],
        },
        {"key": "0", "name": "A second main", "is_main": True, "members": [member]},
    ]
    new_id = await _import(api, _zip(file))
    parties = await _rows(db, Party, new_id)
    assert sorted((p.name, p.is_main) for p in parties) == [
        ("A second main", False),
        ("The party", True),
    ]
    spans = (
        await db.scalars(
            select(PartyMember).where(PartyMember.party_id.in_([p.id for p in parties]))
        )
    ).all()
    assert sorted((m.left_reason or "", m.role) for m in spans) == [
        ("", "member"),
        ("left", "member"),
        ("left", "member"),
    ]
    response = await api("dana", "GET", f"{_base(new_id)}/parties")
    assert response.status_code == 200, response.text


# ── A page's stats, in a file somebody edited ────────────────────────────────

BAD_STATS = [
    "AC 20",
    ["ac", 20],
    7,
    {"kind": "sheet", "block": "x"},
    {"kind": "sheet", "block": ["x"]},
    {"kind": "sheet", "block": [{"fields": "name"}]},
    {"kind": "sheet", "block": [{"fields": [5]}]},
    {"kind": "sheet", "block": [{"fields": ["s"], "rows": ["x"], "columns": ["a"]}]},
    {"kind": "sheet", "block": [{"fields": ["s"], "rows": [], "columns": 5}]},
    {"kind": "sheet", "block": [{"type": "list", "items": "a, b"}]},
    {"kind": "sheet", "block": [], "values": ["ac"]},
    {"kind": "sheet", "block": [], "summary": ["x"]},
    {"kind": "sheet", "block": [], "hot": "full"},
    {"schema_version": 1, "values": "ac 20"},
    {"schema_version": 1, "values": {}, "visibility": 5},
    {"schema_version": 1, "values": {"note": NUL}},
    {"kind": "sheet", "block": [{"text": float("nan")}]},
]


@pytest.mark.parametrize("version", ["16", "17"])
@pytest.mark.parametrize("stats", BAD_STATS, ids=lambda s: json.dumps(s)[:50])
async def test_a_stat_block_that_is_not_one_is_the_imports_ordinary_refusal(
    world, db, stats, version
):
    """``stats`` is older than the sheets, and was stored as it arrived: a
    block whose lines are not lines came in, and the page then failed every
    time it was opened."""
    file = _file(version)
    file["lore_entries"][1].pop("sheet")
    file["lore_entries"][1]["stats"] = stats
    with pytest.raises(import_service.ImportError) as refused:
        await import_service.import_campaign(
            Archive.from_bytes(_zip(file)), world.users["dana"], db
        )
    assert "The stat block of page 'The pilot'" in str(refused.value)
    assert not db.new and not db.dirty


ODD_STATS = [
    {},
    {"kind": "sheet"},
    {"kind": "sheet", "block": [{}, {"type": 5, "text": {"a": 1}, "label": []}]},
    {
        "kind": "sheet",
        "block": [{"fields": ["x"], "rows": [{"a": []}], "columns": ["a"]}],
    },
    {
        "kind": "sheet",
        "block": [{"fields": ["x"]}],
        "visibility": {"x": {"kind": "table"}},
    },
    {"schema_version": "one", "values": {"ac": []}, "visibility": {"ac": 5}},
    {"schema_version": 1, "system": 5, "values": {"armor_class": "high"}},
    {"something": "else"},
]


@pytest.mark.parametrize("stats", ODD_STATS, ids=lambda s: json.dumps(s)[:50])
async def test_odd_stats_that_come_in_are_read_without_a_500(api, world, db, stats):
    from tests.export.test_export_bin import _join

    file = _file("16")
    file["lore_entries"][1]["stats"] = stats
    response = import_answer(
        await api(
            "dana",
            "POST",
            "/api/campaigns/import",
            files={"file": ("export.zip", _zip(file), "application/zip")},
        )
    )
    assert response.status_code in (201, 422), response.text
    if response.status_code == 422:
        assert "The pilot" in response.json()["detail"]
        return
    new_id = uuid.UUID(response.json()["id"])
    await _join(db, world, new_id, "priya")
    page = (await _pages(db, new_id))["The pilot"]
    for who in ("dana", "priya"):
        for url in (f"/lore/{page.id}", "/lore", f"/lore/{page.id}/sheet"):
            read = await api(who, "GET", _base(new_id) + url)
            assert read.status_code in (200, 404), (who, url, read.text)
