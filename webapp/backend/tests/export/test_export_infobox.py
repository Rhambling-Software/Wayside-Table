"""A page's infobox in a campaign's export and back in on import (#1279).

The caption and the removed facts ride on the page's object; the map a page
shows as its picture travels with the maps (``atlas.page_maps``), so a page
comes back showing the new campaign's copy of the map, or none where the file
carries no maps.

The table is the discussions tests' (:mod:`tests.discussions.world`).
"""

from __future__ import annotations

from sqlalchemy import select

from app.models.lore_entry import LoreEntry, LoreType
from app.models.map import Atlas, Map
from app.services import atlas_archive, setup_archive
from tests.export.test_export_bin import _export
from tests.export.test_export_files_maps import _import, _new_rows, _rewrite


async def _seed(db, world):
    atlas = Atlas(campaign_id=world.campaign.id, name="The Marches")
    db.add(atlas)
    await db.flush()
    the_map = Map(
        campaign_id=world.campaign.id, atlas_id=atlas.id, name="Kettle Valley"
    )
    db.add(the_map)
    await db.flush()
    town = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.settlement,
        title="Kettlebridge",
        body="A town.",
        image_caption="Kettlebridge at dawn",
        image_map_id=the_map.id,
        facts_dismissed=["Size", "Ruler"],
    )
    plain = LoreEntry(
        campaign_id=world.campaign.id,
        entry_type=LoreType.concept,
        title="Tides",
        body="Water.",
    )
    db.add_all([town, plain])
    await db.flush()
    return town, the_map


async def test_caption_dismissed_facts_and_map_round_trip(
    api, world, db, media_root, queued, walks
):
    town, the_map = await _seed(db, world)
    _content, _archive, data = await _export(api, world)
    page = next(p for p in data["lore_entries"] if p["title"] == "Kettlebridge")
    assert page["image_caption"] == "Kettlebridge at dawn"
    assert page["facts_dismissed"] == ["Size", "Ruler"]
    key = page["key"]
    assert data["atlas"]["page_maps"] == {key: data["atlas"]["maps"][0]["key"]}
    plain = next(p for p in data["lore_entries"] if p["title"] == "Tides")
    assert plain["image_caption"] is None and plain["facts_dismissed"] == []

    new_id, _answer = await _import(api, _content)
    new = await _new_rows(db, new_id)
    copy = new["pages"]["Kettlebridge"]
    assert copy.image_caption == "Kettlebridge at dawn"
    assert copy.facts_dismissed == ["Size", "Ruler"]
    assert copy.image_map_id == new["maps"]["Kettle Valley"].id
    assert copy.image_map_id != the_map.id  # the new campaign's own map
    assert new["pages"]["Tides"].image_map_id is None


async def test_a_file_with_no_maps_comes_back_without_the_pages_map(
    api, world, db, media_root, queued, walks
):
    await _seed(db, world)
    content, _archive, _data = await _export(api, world)

    def drop_the_maps(data):
        data.pop("atlas", None)

    new_id, _ = await _import(api, _rewrite(content, drop_the_maps))
    copy = (
        await db.scalars(
            select(LoreEntry).where(
                LoreEntry.campaign_id == new_id, LoreEntry.title == "Kettlebridge"
            )
        )
    ).one()
    assert copy.image_map_id is None
    assert copy.image_caption == "Kettlebridge at dawn"


async def test_a_hostile_file_cannot_point_a_page_at_a_map_it_does_not_carry(
    api, world, db, media_root, queued, walks
):
    await _seed(db, world)
    content, _archive, _data = await _export(api, world)

    def lie(data):
        data["atlas"]["page_maps"] = {"nonsense": "0", "0": "99", "1": None}
        data["lore_entries"][0]["image_caption"] = "x" * 5000
        data["lore_entries"][0]["facts_dismissed"] = [1, None, "ok", "ok", "y" * 500]

    new_id, _ = await _import(api, _rewrite(content, lie))
    pages = (
        await db.scalars(select(LoreEntry).where(LoreEntry.campaign_id == new_id))
    ).all()
    assert all(p.image_map_id is None for p in pages)
    first = next(p for p in pages if p.title == "Kettlebridge")
    assert len(first.image_caption or "") <= 200
    assert all(len(label) <= 80 for label in first.facts_dismissed)
    assert first.facts_dismissed.count("ok") <= 1


async def test_the_setup_file_keeps_a_pages_map_only_for_a_copied_page():
    atlas = {
        "page_maps": {"0": "3", "1": "4"},
        "markers": [],
        "trail": [{"x": 1}],
    }
    out = setup_archive._cleanse_atlas(atlas, {"0"})
    assert out["page_maps"] == {"0": "3"}
    assert out["trail"] == []


async def test_the_plan_reads_page_maps_and_ignores_what_is_not_text():
    plan = atlas_archive.plan({"page_maps": {"0": "1", "2": None, "3": {"a": 1}}})
    assert plan.page_maps == {"0": "1"}
    assert atlas_archive.plan({"page_maps": [1, 2]}).page_maps == {}
    assert atlas_archive.plan(None).page_maps == {}
