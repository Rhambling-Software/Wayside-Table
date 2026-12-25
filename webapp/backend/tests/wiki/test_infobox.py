"""The page's infobox (#1279; D319 to D322): suggested facts, the values
Wayside Table already knows, a caption, and a map as the picture.

The table is the discussions tests' (:mod:`tests.discussions.world`): Dana and
Joss are the GMs; Priya (she/her) plays Ossian Vale; Marcus plays Wren; Ade
plays no one; Kit is not a member.

What is held here: the file's lists are valid; each known source; **each known
value is computed for the reader** (a sheet field its audience hides, a map or
marker the reader may not view); a removed fact is not offered again; known
values never reach ``sidebar_fields``; the writes and their limits.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models.content_pack import ContentPack
from app.models.lore_entry import (
    LoreEntry,
    LoreEntryOwner,
    LoreEntryOwnerRole,
    LoreSessionAppearance,
    LoreType,
)
from app.models.map import Atlas, Map, MapMarker
from app.models.reference_entry import ReferenceEntry
from app.services import (
    game_system_service,
    sheet_definitions_service,
    wiki_facts,
)

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _base(world) -> str:
    return f"/api/campaigns/{world.campaign.id}"


async def _page(db, world, title, entry_type, **kw) -> LoreEntry:
    entry = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=entry_type,
        title=title,
        body=kw.pop("body", "Known to the harbour."),
        **kw,
    )
    db.add(entry)
    await db.flush()
    return entry


async def _read(api, who, page):
    r = await api(who, "GET", f"{_base(api.world)}/lore/{page.id}")
    assert r.status_code == 200, r.text
    return r.json()["entry"]


async def _system(db, world, key: str) -> None:
    await sheet_definitions_service.ensure_builtin(db)
    world.campaign.game_system_id = game_system_service.BUILTIN_SYSTEMS[key]["id"]
    await db.flush()


def _known(entry: dict) -> dict[str, dict]:
    """``{label: known}`` for the suggested facts that have one."""
    return {s["label"]: s["known"] for s in entry["facts"]["suggested"] if "known" in s}


async def _atlas(db, world, name="The Marches", **kw) -> Atlas:
    atlas = Atlas(campaign_id=world.campaign.id, name=name, created_at=T0, **kw)
    db.add(atlas)
    await db.flush()
    return atlas


async def _map(db, world, atlas, name, minutes=0, **kw) -> Map:
    m = Map(
        campaign_id=world.campaign.id,
        atlas_id=atlas.id,
        name=name,
        created_at=T0 + timedelta(minutes=minutes),
        **kw,
    )
    db.add(m)
    await db.flush()
    return m


# ── The file ─────────────────────────────────────────────────────────────────


async def test_the_file_loads_and_every_list_is_for_a_real_type():
    data = wiki_facts.load()
    assert set(data) == {"generic", "pf2e", "dnd5e"}
    types = {t.value for t in LoreType}
    for system, lists in data.items():
        assert set(lists) <= types - {"quest"}, system
        # Every type but the quest has a list, in every system.
        assert set(lists) == types - {"quest"}, system
        for facts in lists.values():
            labels = [f["label"] for f in facts]
            assert labels and len(set(labels)) == len(labels)
            for fact in facts:
                assert set(fact) <= {"label", "known"}
                if "known" in fact:
                    source, _, key = fact["known"].partition(".")
                    assert source in wiki_facts.SOURCES and key
                assert len(fact["label"]) <= wiki_facts.MAX_LABEL


async def test_the_lists_are_the_drawings():
    data = wiki_facts.load()
    labels = lambda s, t: [f["label"] for f in data[s][t]]  # noqa: E731
    assert labels("pf2e", "npc") == [
        "Role", "Ancestry", "Home", "Allegiances", "Status", "First met", "Last seen",
    ]  # fmt: skip
    assert labels("dnd5e", "npc")[1:3] == ["Species", "Alignment"]
    assert labels("generic", "npc") == [
        "Role", "Home", "Allegiances", "Status", "First met", "Last seen",
    ]  # fmt: skip
    assert labels("dnd5e", "player_character")[:4] == [
        "Player", "Species", "Class", "Subclass",
    ]  # fmt: skip
    # "Same" in the drawing is written out.
    assert data["dnd5e"]["settlement"] == data["pf2e"]["settlement"]
    assert data["generic"]["country"] == data["pf2e"]["country"]
    assert [f["label"] for f in data["pf2e"]["deity"]][:3] == [
        "Domains", "Edicts", "Anathema",
    ]  # fmt: skip


# ── The article read ─────────────────────────────────────────────────────────


async def test_a_page_reads_its_types_list_for_the_campaigns_system(api, world, db):
    npc = await _page(db, world, "Ysolde Marsh", LoreType.npc)
    entry = await _read(api, "marcus", npc)
    facts = entry["facts"]
    assert facts["system"] == "generic" and facts["system_label"] == "Generic"
    assert facts["type_label"] == "NPC"
    assert [s["label"] for s in facts["suggested"]][0] == "Role"
    assert facts["dismissed"] == []
    assert entry["image_caption"] is None and entry["image_map"] is None

    await _system(db, world, "pf2e")
    facts = (await _read(api, "marcus", npc))["facts"]
    assert facts["system"] == "pf2e" and facts["system_label"] == "Pathfinder 2e"
    assert "Ancestry" in [s["label"] for s in facts["suggested"]]


async def test_a_quest_has_no_suggested_facts(api, world):
    entry = await _read(api, "marcus", world.quest)
    assert entry["facts"]["suggested"] == []
    assert entry["facts"]["type_label"] == "Quest"


async def test_known_values_are_never_stored_in_the_sidebar(api, world, db):
    npc = await _page(db, world, "Ysolde Marsh", LoreType.npc)
    db.add(LoreSessionAppearance(lore_entry_id=npc.id, session_id=world.played.id))
    await db.flush()
    entry = await _read(api, "dana", npc)
    assert "First met" in _known(entry)
    assert entry["sidebar_fields"] == []
    await db.refresh(npc)
    assert npc.sidebar_fields == []


# ── sessions ─────────────────────────────────────────────────────────────────


async def test_first_met_and_last_seen_are_the_earliest_and_latest_session(
    api, world, db
):
    world.played.confirmed_time = T0 + timedelta(days=1)
    world.upcoming.confirmed_time = T0 + timedelta(days=9)
    # A cancelled session never happened, however early it was set.
    world.cancelled.confirmed_time = T0
    npc = await _page(db, world, "Ysolde Marsh", LoreType.npc)
    for s in (world.played, world.upcoming, world.cancelled):
        db.add(LoreSessionAppearance(lore_entry_id=npc.id, session_id=s.id))
    await db.flush()

    known = _known(await _read(api, "marcus", npc))
    assert known["First met"] == {
        "value": f"Session {world.played.number} · The Tidewright's Bargain",
        "source": "sessions",
        "href": f"/sessions/{world.played.id}",
    }
    assert known["Last seen"]["value"] == (
        f"Session {world.upcoming.number} · Kettlebridge at dusk"
    )
    assert known["Last seen"]["href"] == f"/sessions/{world.upcoming.id}"


async def test_a_session_with_no_title_is_its_number_alone(api, world, db):
    world.played.title = None
    npc = await _page(db, world, "Ysolde Marsh", LoreType.npc)
    db.add(LoreSessionAppearance(lore_entry_id=npc.id, session_id=world.played.id))
    await db.flush()
    known = _known(await _read(api, "dana", npc))
    assert known["First met"]["value"] == f"Session {world.played.number}"


async def test_no_appearances_means_no_known_value(api, world, db):
    npc = await _page(db, world, "Ysolde Marsh", LoreType.npc)
    entry = await _read(api, "dana", npc)
    assert _known(entry) == {}


# ── member ───────────────────────────────────────────────────────────────────


async def test_a_characters_player_comes_with_their_pronouns(api, world, db):
    page = await _page(db, world, "Ossian Vale", LoreType.player_character)
    db.add(
        LoreEntryOwner(
            lore_entry_id=page.id,
            user_id=world.id("priya"),
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    await db.flush()
    known = _known(await _read(api, "marcus", page))
    assert known["Player"] == {"value": "Priya (she/her)", "source": "member"}

    # No pronouns set: the name alone.
    other = await _page(db, world, "Wren Halloway", LoreType.player_character)
    db.add(
        LoreEntryOwner(
            lore_entry_id=other.id,
            user_id=world.id("marcus"),
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    await db.flush()
    assert _known(await _read(api, "dana", other))["Player"]["value"] == "Marcus"


# ── sheet ────────────────────────────────────────────────────────────────────


async def _sheet_page(api, db, world) -> LoreEntry:
    """Ossian's page, its pf2e sheet, and its fields' audiences: the class kept to its player and the GMs,
    the level and the ancestry the table's."""
    await _system(db, world, "pf2e")
    page = await _page(db, world, "Ossian Vale", LoreType.player_character)
    world.characters["Ossian Vale"].lore_entry_id = page.id
    await db.flush()
    r = await api("priya", "POST", f"{_base(world)}/lore/{page.id}/sheet", json={})
    assert r.status_code == 201, r.text
    sheet = r.json()
    r = await api(
        "priya",
        "PATCH",
        f"{_base(world)}/sheets/{sheet['id']}",
        json={
            "expected_version": sheet["version"],
            "data": {"class": "Rogue", "ancestry": "Human", "level": 3},
            "visibility": {
                "class": {"kind": "mine"},
                "level": {"kind": "table"},
                "ancestry": {"kind": "table"},
            },
        },
    )
    assert r.status_code == 200, r.text
    return page


async def test_sheet_values_are_shown_to_those_who_may_read_that_field(api, world, db):
    page = await _sheet_page(api, db, world)
    # The GM and the character's player read the whole sheet.
    for who in ("dana", "priya"):
        known = _known(await _read(api, who, page))
        assert known["Class"] == {"value": "Rogue", "source": "sheet"}
        assert known["Level"]["value"] == "3"
        assert known["Ancestry"]["value"] == "Human"
    # Another member reads the table's fields, and not the GMs' class.
    known = _known(await _read(api, "marcus", page))
    assert "Class" not in known
    assert known["Level"]["value"] == "3" and known["Ancestry"]["value"] == "Human"


async def test_a_sheet_the_reader_may_not_read_gives_no_values(api, world, db):
    page = await _sheet_page(api, db, world)
    # A sheet still being started is its editors' alone: nobody else knows it
    # is there (sheet_service.open_page_sheet).
    from app.models.sheet import CharacterSheet

    sheet = await db.scalar(
        select(CharacterSheet).where(CharacterSheet.lore_entry_id == page.id)
    )
    sheet.status = "creating"
    await db.flush()
    assert {"Class", "Level", "Ancestry"} <= set(_known(await _read(api, "dana", page)))
    known = _known(await _read(api, "marcus", page))
    assert not {"Class", "Level", "Ancestry"} & set(known)
    assert not {"Class", "Level", "Ancestry"} & set(
        _known(await _read(api, "ade", page))
    )


# ── map ──────────────────────────────────────────────────────────────────────


async def test_a_places_region_is_a_map_the_reader_may_view(api, world, db):
    town = await _page(db, world, "Kettlebridge", LoreType.settlement)
    atlas = await _atlas(db, world)
    secret = await _map(db, world, atlas, "The drowned coast", 0, audience_kind="gm")
    open_ = await _map(db, world, atlas, "The Saltmarsh Coast", 5)
    for m in (secret, open_):
        db.add(
            MapMarker(
                map_id=m.id,
                x=0.1,
                y=0.2,
                kind="place",
                label="K",
                lore_entry_id=town.id,
            )
        )
    await db.flush()
    # The GM reads the first map by order; a player may not view it, so reads
    # the next.
    assert _known(await _read(api, "dana", town))["Region"] == {
        "value": "The drowned coast",
        "source": "map",
    }
    assert _known(await _read(api, "marcus", town))["Region"]["value"] == (
        "The Saltmarsh Coast"
    )


async def test_a_marker_narrowed_to_the_gms_gives_no_region(api, world, db):
    town = await _page(db, world, "Kettlebridge", LoreType.settlement)
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas, "The Saltmarsh Coast")
    db.add(
        MapMarker(
            map_id=m.id, x=0.1, y=0.2, kind="place", label="K",
            lore_entry_id=town.id, audience_kind="gm",
        )
    )  # fmt: skip
    await db.flush()
    assert "Region" in _known(await _read(api, "dana", town))
    assert "Region" not in _known(await _read(api, "marcus", town))


async def test_a_map_in_a_gm_only_atlas_or_the_bin_gives_no_region(api, world, db):
    town = await _page(db, world, "Kettlebridge", LoreType.settlement)
    atlas = await _atlas(db, world, audience_kind="gm")
    m = await _map(db, world, atlas, "Prep")
    db.add(
        MapMarker(
            map_id=m.id, x=0.1, y=0.2, kind="place", label="K", lore_entry_id=town.id
        )
    )
    await db.flush()
    assert "Region" not in _known(await _read(api, "marcus", town))
    atlas.audience_kind = "table"
    m.deleted_at = T0
    await db.flush()
    assert "Region" not in _known(await _read(api, "dana", town))


# ── the map as the picture ───────────────────────────────────────────────────


async def test_image_map_is_hidden_from_a_reader_who_may_not_view_it(api, world, db):
    atlas = await _atlas(db, world)
    secret = await _map(db, world, atlas, "The drowned coast", audience_kind="gm")
    town = await _page(
        db, world, "Kettlebridge", LoreType.settlement, image_map_id=secret.id
    )
    assert (await _read(api, "dana", town))["image_map"] == {
        "id": str(secret.id),
        "atlas_id": str(atlas.id),
        "name": "The drowned coast",
        "image_version": None,
    }
    assert (await _read(api, "marcus", town))["image_map"] is None

    secret.audience_kind = "table"
    await db.flush()
    assert (await _read(api, "marcus", town))["image_map"][
        "name"
    ] == "The drowned coast"


async def test_image_map_is_hidden_when_its_atlas_is_narrower(api, world, db):
    atlas = await _atlas(db, world, audience_kind="gm")
    m = await _map(db, world, atlas, "Prep")
    town = await _page(
        db, world, "Kettlebridge", LoreType.settlement, image_map_id=m.id
    )
    assert (await _read(api, "marcus", town))["image_map"] is None
    assert (await _read(api, "dana", town))["image_map"] is not None


async def test_a_map_in_the_bin_is_no_picture(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas, "Gone", deleted_at=T0)
    town = await _page(
        db, world, "Kettlebridge", LoreType.settlement, image_map_id=m.id
    )
    assert (await _read(api, "dana", town))["image_map"] is None


# ── rules ────────────────────────────────────────────────────────────────────


async def _rule(db, system_id, *, visibility="members", **kw) -> ReferenceEntry:
    pack = ContentPack(
        scope="instance",
        system_id=system_id,
        key=f"t-{uuid.uuid4().hex[:6]}",
        name="Test pack",
        format="questboard",
        status="active",
        licence={"id": "cc-by-4.0", "notice": "n"},
    )
    db.add(pack)
    await db.flush()
    entry = ReferenceEntry(
        pack_id=pack.id,
        system_id=system_id,
        kind="item",
        slug="x",
        name="Starfall blade",
        visibility=visibility,
        **kw,
    )
    db.add(entry)
    await db.flush()
    return entry


async def test_rules_fields_come_from_the_entry_the_page_is_based_on(api, world, db):
    await _system(db, world, "pf2e")
    rule = await _rule(
        db,
        game_system_service.PF2E_SYSTEM_ID,
        level=5,
        traits=["magical", "rare"],
        fields={
            "rarity": "Rare",
            "bulk": 1,
            "usage": "held in 1 hand",
            "price_cp": 12500,
        },
    )
    page = await _page(
        db, world, "The Starfall Blade", LoreType.artifact,
        source_reference_entry_id=rule.id,
    )  # fmt: skip
    known = _known(await _read(api, "marcus", page))
    assert known["Level"] == {"value": "5", "source": "rules"}
    assert known["Rarity"]["value"] == "Rare"
    assert known["Traits"]["value"] == "magical, rare"
    assert known["Bulk"]["value"] == "1"
    assert known["Usage"]["value"] == "held in 1 hand"
    assert known["Price"]["value"] == "125 gp"


async def test_a_missing_rules_field_is_skipped_silently(api, world, db):
    await _system(db, world, "pf2e")
    rule = await _rule(db, game_system_service.PF2E_SYSTEM_ID, level=5)
    page = await _page(
        db, world, "The Starfall Blade", LoreType.artifact,
        source_reference_entry_id=rule.id,
    )  # fmt: skip
    known = _known(await _read(api, "marcus", page))
    assert list(known) == ["Level"]


async def test_a_gm_only_rules_entry_gives_a_player_nothing(api, world, db):
    await _system(db, world, "pf2e")
    rule = await _rule(db, game_system_service.PF2E_SYSTEM_ID, level=5, visibility="gm")
    page = await _page(
        db, world, "The Starfall Blade", LoreType.artifact,
        source_reference_entry_id=rule.id,
    )  # fmt: skip
    assert _known(await _read(api, "marcus", page)) == {}
    assert "Level" in _known(await _read(api, "dana", page))


# ── removed facts ────────────────────────────────────────────────────────────


async def test_a_removed_fact_is_not_offered_and_its_known_value_not_shown(
    api, world, db
):
    npc = await _page(db, world, "Ysolde Marsh", LoreType.npc)
    db.add(LoreSessionAppearance(lore_entry_id=npc.id, session_id=world.played.id))
    await db.flush()
    r = await api(
        "dana",
        "PATCH",
        f"{_base(world)}/lore/{npc.id}",
        json={"facts_dismissed": ["  first MET ", "Status", "status", ""]},
    )
    assert r.status_code == 200, r.text
    facts = r.json()["facts"]
    assert facts["dismissed"] == ["first MET", "Status"]
    labels = [s["label"] for s in facts["suggested"]]
    assert "First met" not in labels and "Status" not in labels
    assert "Last seen" in labels
    assert "First met" not in _known(r.json())
    await db.refresh(npc)
    assert npc.facts_dismissed == ["first MET", "Status"]


async def test_the_dismissed_list_is_bounded(api, world, db):
    npc = await _page(db, world, "Ysolde Marsh", LoreType.npc)
    url = f"{_base(world)}/lore/{npc.id}"
    r = await api(
        "dana", "PATCH", url, json={"facts_dismissed": [f"f{i}" for i in range(61)]}
    )
    assert r.status_code == 422
    r = await api("dana", "PATCH", url, json={"facts_dismissed": ["x" * 81]})
    assert r.status_code == 422
    r = await api(
        "dana", "PATCH", url, json={"facts_dismissed": [f"f{i}" for i in range(60)]}
    )
    assert r.status_code == 200, r.text


# ── caption and map writes ───────────────────────────────────────────────────


async def test_the_caption_is_trimmed_cleared_and_limited(api, world, db):
    town = await _page(db, world, "Kettlebridge", LoreType.settlement)
    url = f"{_base(world)}/lore/{town.id}"
    r = await api("dana", "PATCH", url, json={"image_caption": "  The harbour  "})
    assert r.status_code == 200 and r.json()["image_caption"] == "The harbour"
    r = await api("dana", "PATCH", url, json={"image_caption": "x" * 200})
    assert r.status_code == 200
    r = await api("dana", "PATCH", url, json={"image_caption": "x" * 201})
    assert r.status_code == 422
    r = await api("dana", "PATCH", url, json={"image_caption": "   "})
    assert r.status_code == 200 and r.json()["image_caption"] is None


async def test_a_map_of_another_campaign_is_refused(api, world, db):
    foreign_atlas = Atlas(campaign_id=world.other_campaign.id, name="Elsewhere")
    db.add(foreign_atlas)
    await db.flush()
    foreign = Map(
        campaign_id=world.other_campaign.id, atlas_id=foreign_atlas.id, name="Theirs"
    )
    db.add(foreign)
    await db.flush()
    town = await _page(db, world, "Kettlebridge", LoreType.settlement)
    r = await api(
        "dana",
        "PATCH",
        f"{_base(world)}/lore/{town.id}",
        json={"image_map_id": str(foreign.id)},
    )
    assert r.status_code == 422
    assert r.json() == {"detail": "That map isn't one of this campaign's."}
    r = await api(
        "dana",
        "POST",
        f"{_base(world)}/lore",
        json={
            "entry_type": "settlement",
            "title": "Ferrow",
            "body": "x",
            "image_map_id": str(foreign.id),
        },
    )
    assert r.status_code == 422
    await db.refresh(town)
    assert town.image_map_id is None


async def test_a_map_is_set_and_cleared_and_keeps_the_picture(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas, "The Saltmarsh Coast")
    town = await _page(
        db, world, "Kettlebridge", LoreType.settlement, image_url="/media/old.png"
    )
    url = f"{_base(world)}/lore/{town.id}"
    r = await api("dana", "PATCH", url, json={"image_map_id": str(m.id)})
    assert r.status_code == 200, r.text
    assert r.json()["image_map"]["id"] == str(m.id)
    await db.refresh(town)
    assert town.image_url == "/media/old.png"  # not deleted by choosing a map
    r = await api("dana", "PATCH", url, json={"image_map_id": None})
    assert r.status_code == 200 and r.json()["image_map"] is None


async def test_a_new_page_takes_the_infobox_fields(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas, "The Saltmarsh Coast")
    r = await api(
        "dana",
        "POST",
        f"{_base(world)}/lore",
        json={
            "entry_type": "settlement",
            "title": "Ferrow",
            "body": "A town.",
            "image_caption": "Ferrow at dawn",
            "image_map_id": str(m.id),
            "facts_dismissed": ["Size"],
        },
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["image_caption"] == "Ferrow at dawn"
    assert body["image_map"]["name"] == "The Saltmarsh Coast"
    assert body["facts"]["dismissed"] == ["Size"]


async def test_a_player_may_remove_a_fact_but_not_change_the_picture(api, world, db):
    page = await _page(db, world, "Wren Halloway", LoreType.player_character)
    db.add(
        LoreEntryOwner(
            lore_entry_id=page.id,
            user_id=world.id("marcus"),
            owner_role=LoreEntryOwnerRole.primary,
        )
    )
    world.characters["Wren Halloway"].lore_entry_id = page.id
    await db.flush()
    url = f"{_base(world)}/lore/{page.id}"
    r = await api("marcus", "PATCH", url, json={"image_caption": "Mine"})
    assert r.status_code == 403
    assert r.json()["detail"]
    # The editor sends the whole form: what it did not change is not a write.
    r = await api(
        "marcus",
        "PATCH",
        url,
        json={"image_caption": None, "image_map_id": None, "facts_dismissed": ["Home"]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["facts"]["dismissed"] == ["Home"]


# ── the suggested-facts read ─────────────────────────────────────────────────


async def test_the_suggested_facts_read(api, world, db):
    await _system(db, world, "pf2e")
    url = f"{_base(world)}/wiki/suggested-facts"
    r = await api("marcus", "GET", url, params={"type": "settlement"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"system", "system_label", "type_label", "suggested"}
    assert body["system"] == "pf2e" and body["type_label"] == "Settlement"
    assert body["suggested"][0] == {"label": "Region"}
    assert all("known" not in s for s in body["suggested"])  # no page: nothing known

    r = await api("marcus", "GET", url, params={"type": "nonsense"})
    assert r.status_code == 422 and "detail" in r.json()
    r = await api("kit", "GET", url, params={"type": "npc"})
    assert r.status_code in (403, 404)


async def test_the_suggested_facts_read_with_a_page_knows_its_values(api, world, db):
    npc = await _page(db, world, "Ysolde Marsh", LoreType.npc)
    db.add(LoreSessionAppearance(lore_entry_id=npc.id, session_id=world.played.id))
    npc.facts_dismissed = ["Status"]
    await db.flush()
    url = f"{_base(world)}/wiki/suggested-facts"
    r = await api("marcus", "GET", url, params={"type": "npc", "entry_id": str(npc.id)})
    assert r.status_code == 200, r.text
    suggested = {s["label"]: s for s in r.json()["suggested"]}
    assert suggested["First met"]["known"]["source"] == "sessions"
    assert "Status" not in suggested
    # A page the reader may not read is not a way to learn about it.
    r = await api(
        "marcus",
        "GET",
        url,
        params={"type": "npc", "entry_id": str(world.secret_quest.id)},
    )
    assert r.status_code == 403
    assert r.json()["detail"]


async def test_the_json_is_valid_utf8_text():
    json.loads(wiki_facts.FACTS_FILE.read_text(encoding="utf-8"))


async def test_a_gm_only_stored_fact_never_lets_the_known_value_stand_in(
    api, world, db
):
    npc = await _page(db, world, "Ysolde Marsh", LoreType.npc)
    db.add(LoreSessionAppearance(lore_entry_id=npc.id, session_id=world.played.id))
    await db.flush()
    r = await api(
        "dana",
        "PATCH",
        f"{_base(world)}/lore/{npc.id}",
        json={
            "sidebar_fields": [
                {"label": "last SEEN", "value": "Session 99", "visibility": "gm"}
            ]
        },
    )
    assert r.status_code == 200, r.text
    assert "Last seen" not in _known(r.json())  # the save's own answer
    player = await _read(api, "marcus", npc)
    assert player["sidebar_fields"] == []
    known = _known(player)
    assert "Last seen" not in known
    assert "First met" in known  # the rest are still known
    gm = await _read(api, "dana", npc)
    assert [f["value"] for f in gm["sidebar_fields"]] == ["Session 99"]
    assert "Last seen" not in _known(gm)


async def test_a_written_label_gets_no_known_value_from_a_source_another_label_shares(
    api, world, db, monkeypatch
):
    monkeypatch.setattr(
        wiki_facts,
        "list_for",
        lambda system, entry_type: [
            {"label": "First met", "known": "sessions.first"},
            {"label": "Met first", "known": "sessions.first"},
        ],
    )
    npc = await _page(db, world, "Ysolde Marsh", LoreType.npc)
    db.add(LoreSessionAppearance(lore_entry_id=npc.id, session_id=world.played.id))
    await db.flush()
    r = await api(
        "dana",
        "PATCH",
        f"{_base(world)}/lore/{npc.id}",
        json={
            "sidebar_fields": [
                {"label": "First met", "value": "A secret", "visibility": "gm"}
            ]
        },
    )
    assert r.status_code == 200, r.text
    for who in ("marcus", "dana"):
        known = _known(await _read(api, who, npc))
        assert "First met" not in known, who
        assert "Met first" in known, who


async def test_an_unidentified_item_does_not_name_the_rules_it_is_based_on(
    api, world, db
):
    """#1645: the link, and the values read from it, say what the item is. The
    party gets both once a GM identifies it; the GM has them all along."""
    await _system(db, world, "pf2e")
    rule = await _rule(
        db,
        game_system_service.PF2E_SYSTEM_ID,
        level=5,
        traits=["magical", "cursed"],
        fields={"rarity": "Rare", "price_cp": 12500},
    )
    page = await _page(
        db,
        world,
        "The Starfall Blade",
        LoreType.artifact,
        source_reference_entry_id=rule.id,
    )
    url = f"{_base(world)}/lore/{page.id}/identity"

    async def identify(identified: bool) -> None:
        r = await api(
            "dana",
            "PUT",
            url,
            json={"player_title": "A pitted sword", "identified": identified},
        )
        assert r.status_code == 200, r.text

    await identify(False)
    player = await _read(api, "priya", page)
    assert player["title"] == "A pitted sword"
    assert player["source_reference_entry_id"] is None
    assert not _known(player)
    gm = await _read(api, "dana", page)
    assert gm["source_reference_entry_id"] == str(rule.id)
    assert _known(gm)

    await identify(True)
    player = await _read(api, "priya", page)
    assert player["source_reference_entry_id"] == str(rule.id)
    assert _known(player)
