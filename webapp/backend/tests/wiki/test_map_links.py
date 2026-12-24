"""What a map's answers tell a player who may not see everything on it
(#1698, #1701): the ids of what its rows link to, who a map in a narrower atlas
is for, how long a browser keeps its picture, and the picture's version."""

from datetime import datetime, timezone

import pytest

from app.models.lore_entry import LoreEntry, LoreType
from app.services import files_service
from tests.wiki.test_maps_api import _atlas, _map, _marker

PICTURE = "campaigns/c/maps/m/original.0123456789ab.png"


def _url(world, path: str) -> str:
    return f"/api/campaigns/{world.campaign.id}{path}"


async def _read(api, who, world, path):
    response = await api(who, "GET", _url(world, path))
    assert response.status_code == 200, response.text
    return response.json()


async def _page(db, world, title, audience_kind="gm") -> LoreEntry:
    page = LoreEntry(
        campaign_id=world.campaign.id,
        title=title,
        entry_type=LoreType.settlement,
        body="",
        audience_kind=audience_kind,
    )
    db.add(page)
    await db.flush()
    return page


# ── Ids only for what the reader may open ───────────────────────────────────


@pytest.mark.parametrize("audience", ["gm", "table"])
async def test_a_marker_names_only_what_its_reader_may_open(api, world, db, audience):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    below = await _map(db, world, atlas, audience_kind=audience)
    lair = await _page(db, world, "The drowned lair", audience)
    guild = await _page(db, world, "The Saltborn", audience)
    await _marker(
        db, m, child_map_id=below.id, lore_entry_id=lair.id, org_entry_id=guild.id
    )
    await db.commit()
    stored = {
        "child_map_id": str(below.id),
        "lore_entry_id": str(lair.id),
        "org_entry_id": str(guild.id),
    }

    [gm] = await _read(api, "dana", world, f"/maps/{m.id}/markers")
    assert {k: gm[k] for k in stored} == stored
    [player] = await _read(api, "priya", world, f"/maps/{m.id}/markers")
    told = stored if audience == "table" else dict.fromkeys(stored)
    assert {k: player[k] for k in stored} == told
    assert player["label"] == "Odile Marsh"


async def test_a_map_in_an_atlas_the_reader_cannot_see_is_not_named(api, world, db):
    m = await _map(db, world, await _atlas(db, world))
    hidden = await _map(db, world, await _atlas(db, world, audience_kind="gm"))
    await _marker(db, m, child_map_id=hidden.id)
    await db.commit()
    [player] = await _read(api, "priya", world, f"/maps/{m.id}/markers")
    assert player["child_map_id"] is None


async def test_the_page_markers_route_keeps_the_same_rule(api, world, db):
    atlas = await _atlas(db, world)
    m = await _map(db, world, atlas)
    below = await _map(db, world, atlas, audience_kind="gm")
    town = await _page(db, world, "Kettlebridge", "table")
    await _marker(db, m, child_map_id=below.id, lore_entry_id=town.id)
    await db.commit()
    [gm] = await _read(api, "dana", world, f"/lore/{town.id}/markers")
    [player] = await _read(api, "priya", world, f"/lore/{town.id}/markers")
    assert gm["child_map_id"] == str(below.id)
    assert (player["child_map_id"], player["lore_entry_id"]) == (None, str(town.id))


async def test_a_page_shown_as_a_handout_keeps_its_id(api, world, db):
    m = await _map(db, world, await _atlas(db, world))
    letter = await _page(db, world, "A sealed letter")
    await _marker(db, m, lore_entry_id=letter.id)
    await db.commit()
    shown = await api(
        "dana",
        "POST",
        _url(world, f"/lore/{letter.id}/reveals"),
        json={"audience": {"kind": "table"}, "discord": False},
    )
    assert shown.status_code == 201, shown.text
    [player] = await _read(api, "priya", world, f"/maps/{m.id}/markers")
    assert player["lore_entry_id"] == str(letter.id)


async def test_an_atlas_and_a_map_name_only_what_their_reader_may_open(api, world, db):
    atlas = await _atlas(db, world)
    first = await _map(db, world, atlas, audience_kind="gm")
    door = await _marker(db, first, kind="portal")
    m = await _map(db, world, atlas, parent_marker_id=door.id)
    atlas.root_map_id = first.id
    await db.commit()

    async def told(who):
        [a] = await _read(api, who, world, "/atlases")
        listed = await _read(api, who, world, f"/atlases/{atlas.id}/maps")
        one = await _read(api, who, world, f"/maps/{m.id}")
        [row] = [x for x in listed if x["id"] == str(m.id)]
        return a["root_map_id"], row["parent_marker_id"], one["parent_marker_id"]

    assert await told("dana") == (str(first.id), str(door.id), str(door.id))
    assert await told("priya") == (None, None, None)

    # Once the table may see the first map, the marker on it counts by itself.
    first.audience_kind = "table"
    await db.commit()
    assert await told("priya") == (str(first.id), str(door.id), str(door.id))
    door.audience_kind = "gm"
    await db.commit()
    assert await told("priya") == (str(first.id), None, None)


# ── A map is never wider than its atlas ─────────────────────────────────────


@pytest.mark.parametrize(
    "path", ["", "/image", "/tiles/0/0/0", "/thumb", "/markers", "/links"]
)
async def test_a_table_map_in_a_gm_atlas_is_the_gms(api, world, db, path):
    atlas = await _atlas(db, world, audience_kind="gm")
    m = await _map(db, world, atlas, image_path=PICTURE, tiles_status="ready")
    await db.commit()
    response = await api("priya", "GET", _url(world, f"/maps/{m.id}{path}"))
    assert response.status_code == 404


@pytest.mark.parametrize(
    ("atlas_is", "map_is", "kept"),
    [
        ("table", "table", "private, max-age=3600"),
        ("gm", "table", "private, no-store"),
        ("table", "gm", "private, no-store"),
    ],
)
async def test_only_what_the_whole_table_sees_is_kept_by_a_browser(
    api, world, db, media_root, atlas_is, map_is, kept
):
    atlas = await _atlas(db, world, audience_kind=atlas_is)
    m = await _map(
        db,
        world,
        atlas,
        audience_kind=map_is,
        image_path=PICTURE,
        tiles_status="ready",
    )
    await db.commit()
    thumb = (
        media_root / "private" / files_service.map_thumb_relative(m.campaign_id, m.id)
    )
    thumb.parent.mkdir(parents=True, exist_ok=True)
    thumb.write_bytes(b"jpeg")
    for path in ("image", "tiles/0/0/0", "thumb"):
        response = await api("dana", "GET", _url(world, f"/maps/{m.id}/{path}"))
        assert response.status_code == 200, path
        assert response.headers["cache-control"] == kept, path


# ── A replaced picture has a new address ────────────────────────────────────


async def test_a_new_picture_has_a_new_version(api, world, db):
    m = await _map(db, world, await _atlas(db, world), image_path=PICTURE)
    await db.commit()
    assert (await _read(api, "priya", world, f"/maps/{m.id}"))[
        "image_version"
    ] == "0123456789ab"
    m.image_path = "campaigns/c/maps/m/original.ba9876543210.png"
    await db.commit()
    assert (await _read(api, "priya", world, f"/maps/{m.id}"))[
        "image_version"
    ] == "ba9876543210"


@pytest.mark.parametrize("path", [None, "campaigns/c/maps/m/original.png"])
def test_a_picture_without_a_version_says_none(path):
    assert files_service.map_image_version(path) is None


@pytest.mark.parametrize("binned", ["map", "atlas"])
async def test_a_map_in_the_bin_is_named_only_to_a_gm(api, world, db, binned):
    here = await _map(db, world, await _atlas(db, world))
    atlas = await _atlas(db, world)
    gone = await _map(db, world, atlas)
    row = gone if binned == "map" else atlas
    row.deleted_at = datetime.now(timezone.utc)
    await _marker(db, here, child_map_id=gone.id)
    await db.commit()
    (hers,) = await _read(api, "priya", world, f"/maps/{here.id}/markers")
    assert hers["child_map_id"] is None
    (gms,) = await _read(api, "dana", world, f"/maps/{here.id}/markers")
    assert gms["child_map_id"] == str(gone.id)
