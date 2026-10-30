"""The tiling task (lane 8 PR 6, #734, §3.9, IS-080).

The worker runs against its own session in production; here ``task_session``
is pointed at the test session (the same technique
``tests/test_content_pack_task.py`` uses for the content-pack import task).
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager

import pytest_asyncio

from app.models.map import Atlas, Map
from app.tasks import map_tiles
from app.tasks.map_tiles import _cut_map_tiles_async


@pytest_asyncio.fixture
async def task_db(db, monkeypatch):
    @asynccontextmanager
    async def _session():
        yield db

    monkeypatch.setattr(map_tiles, "task_session", _session)
    return db


def _png(size=(300, 300)) -> bytes:
    import io

    from PIL import Image

    img = Image.new("RGB", size, color=(4, 5, 6))
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


async def _map_with_image(db, world, tmp_path, monkeypatch, size=(300, 300)) -> Map:
    from app.services import files_service

    monkeypatch.setattr(files_service.settings, "media_root", str(tmp_path))
    atlas = Atlas(campaign_id=world.campaign.id, name="The Amber Coast")
    db.add(atlas)
    await db.flush()
    m = Map(campaign_id=world.campaign.id, atlas_id=atlas.id, name="The Drowned Halls")
    db.add(m)
    await db.flush()
    path, width, height, size_bytes = files_service.save_map_image(
        _png(size), world.campaign.id, m.id
    )
    m.image_path = path
    m.width = width
    m.height = height
    m.bytes = size_bytes
    m.tiles_status = "cutting"
    await db.flush()
    return m


async def test_cutting_tiles_writes_a_pyramid_and_marks_ready(
    task_db, world, tmp_path, monkeypatch
):
    m = await _map_with_image(task_db, world, tmp_path, monkeypatch, size=(300, 300))

    result = await _cut_map_tiles_async(str(m.id))

    assert result["status"] == "ready"
    # 300px at 256px tiles -> two columns, two rows; and at half size (#1282),
    # 150 px, one tile.
    assert result["tiles"] == 5

    from app.services import files_service

    tile_dir = files_service.map_tile_dir(m.campaign_id, m.id)
    assert (tile_dir / "0" / "0" / "0.jpg").is_file()
    assert (tile_dir / "0" / "1" / "1.jpg").is_file()
    # The 300 px map's edge tiles are 44 px of picture, padded to a full
    # tile: a map viewer draws every tile at 256 px and would stretch them.
    from PIL import Image

    with Image.open(tile_dir / "0" / "1" / "1.jpg") as edge:
        assert edge.size == (256, 256)

    assert (tile_dir / "-1" / "0" / "0.jpg").is_file()
    assert files_service.map_lowest_zoom(m.campaign_id, m.id) == -1

    await task_db.refresh(m)
    assert m.tiles_status == "ready"


def test_the_lowest_level_is_the_one_where_the_map_fits_one_tile():
    """#1282: the largest map a server takes, 8192 × 6144, goes down five
    levels, to 256 × 192."""
    from app.tasks.map_tiles import lowest_zoom

    assert lowest_zoom(8192, 6144) == -5
    assert lowest_zoom(1024, 768) == -2
    assert lowest_zoom(257, 10) == -1
    assert lowest_zoom(256, 256) == 0
    assert lowest_zoom(100, 40) == 0


def test_each_lower_level_is_half_the_one_above_cut_into_full_tiles():
    from PIL import Image

    from app.tasks.map_tiles import cut_lower_levels

    img = Image.new("RGB", (1024, 768), color=(10, 20, 30))
    tiles = list(cut_lower_levels(img))
    # z = -1 is 512 × 384: 2 × 2 tiles; z = -2 is 256 × 192: one tile.
    assert sorted((z, c, r) for z, c, r, _ in tiles) == [
        (-2, 0, 0),
        (-1, 0, 0),
        (-1, 0, 1),
        (-1, 1, 0),
        (-1, 1, 1),
    ]
    import io

    for *_, data in tiles:
        with Image.open(io.BytesIO(data)) as t:
            assert t.size == (256, 256)


def test_a_map_whose_levels_are_unfinished_or_unreadable_is_read_at_zoom_0(
    tmp_path, monkeypatch
):
    """A map cut before #1282, or whose levels were cut part of the way, has
    no (readable) ``levels.json``: the page then asks for zoom 0 only."""
    from app.services import files_service

    monkeypatch.setattr(files_service.settings, "media_root", str(tmp_path))
    cid, mid = uuid.uuid4(), uuid.uuid4()
    assert files_service.map_lowest_zoom(cid, mid) == 0
    tile_dir = files_service.map_tile_dir(cid, mid)
    tile_dir.mkdir(parents=True)
    (tile_dir / "levels.json").write_text("not json")
    assert files_service.map_lowest_zoom(cid, mid) == 0
    (tile_dir / "levels.json").write_text('{"min_zoom": -99}')
    assert files_service.map_lowest_zoom(cid, mid) == -16
    (tile_dir / "levels.json").write_text('{"min_zoom": -3}')
    assert files_service.map_lowest_zoom(cid, mid) == -3


async def test_a_map_with_no_image_fails_cleanly(task_db, world):
    atlas = Atlas(campaign_id=world.campaign.id, name="Empty")
    task_db.add(atlas)
    await task_db.flush()
    m = Map(campaign_id=world.campaign.id, atlas_id=atlas.id, name="No image yet")
    task_db.add(m)
    await task_db.flush()

    result = await _cut_map_tiles_async(str(m.id))

    assert result["status"] == "failed"
    await task_db.refresh(m)
    assert m.tiles_status == "failed"
    assert m.tiles_failure_reason


async def test_a_map_that_no_longer_exists_is_reported_gone():
    result = await _cut_map_tiles_async(str(uuid.uuid4()))
    assert result["status"] == "gone"


def test_a_failure_is_told_in_words_without_the_servers_paths():
    """A read-only media volume (the worker's mount before v4.5.0) failed
    every map, and the GM's page showed the raw exception, paths and all."""
    from PIL import UnidentifiedImageError

    from app.tasks.map_tiles import failure_words

    read_only = OSError(30, "Read-only file system", "/app/media/private/x/tiles")
    assert failure_words(read_only) == "The server couldn't save the map's tiles."
    unreadable = UnidentifiedImageError("cannot identify image file '/app/media/x.png'")
    assert failure_words(unreadable) == "That picture couldn't be read as an image."
    for exc in (read_only, unreadable):
        assert "/" not in failure_words(exc)


async def test_cutting_tiles_also_writes_a_thumbnail_of_at_most_1024_px(
    task_db, world, tmp_path, monkeypatch
):
    from PIL import Image

    from app.services import files_service

    m = await _map_with_image(task_db, world, tmp_path, monkeypatch, size=(2048, 1024))
    await _cut_map_tiles_async(str(m.id))

    thumb = files_service.map_thumb_path(m.campaign_id, m.id)
    assert thumb.is_file()
    with Image.open(thumb) as img:
        assert img.format == "JPEG"
        assert img.size == (1024, 512)
    assert not thumb.with_name("thumb.jpg.partial").exists()


async def test_a_small_map_is_not_enlarged_for_its_thumbnail(
    task_db, world, tmp_path, monkeypatch
):
    from PIL import Image

    from app.services import files_service

    m = await _map_with_image(task_db, world, tmp_path, monkeypatch, size=(300, 200))
    await _cut_map_tiles_async(str(m.id))
    with Image.open(files_service.map_thumb_path(m.campaign_id, m.id)) as img:
        assert img.size == (300, 200)


async def test_the_backfill_writes_the_thumbnail_of_a_map_cut_before_there_were_any(
    task_db, world, tmp_path, monkeypatch
):
    from datetime import datetime, timezone

    from app.services import files_service
    from app.tasks.map_tiles import _backfill_map_thumbs

    m = await _map_with_image(task_db, world, tmp_path, monkeypatch, size=(600, 300))
    m.tiles_status = "ready"
    other = await _map_with_image(task_db, world, tmp_path, monkeypatch)
    other.tiles_status = "cutting"  # not cut yet: left to the cutting pass
    binned = await _map_with_image(task_db, world, tmp_path, monkeypatch)
    binned.tiles_status = "ready"
    binned.deleted_at = datetime.now(timezone.utc)
    await task_db.flush()

    assert await _backfill_map_thumbs() == {
        "written": 1,
        "levels": 1,
        "failed": 0,
        "busy": 0,
    }
    assert files_service.map_thumb_path(m.campaign_id, m.id).is_file()
    # Its zoom levels too (#1282): 600 × 300 goes down two.
    assert files_service.map_lowest_zoom(m.campaign_id, m.id) == -2
    assert not files_service.map_thumb_path(other.campaign_id, other.id).exists()
    assert not files_service.map_thumb_path(binned.campaign_id, binned.id).exists()
    # Again: nothing to do.
    assert await _backfill_map_thumbs() == {
        "written": 0,
        "levels": 0,
        "failed": 0,
        "busy": 0,
    }


async def test_the_backfill_cuts_the_levels_of_a_map_that_has_its_thumbnail(
    task_db, world, tmp_path, monkeypatch
):
    """A map cut in 4.6.2-rc1 or rc2 has a thumbnail and no levels (#1282)."""
    from app.services import files_service
    from app.tasks.map_tiles import _backfill_map_thumbs

    m = await _map_with_image(task_db, world, tmp_path, monkeypatch, size=(600, 300))
    m.tiles_status = "ready"
    thumb = files_service.map_thumb_path(m.campaign_id, m.id)
    thumb.parent.mkdir(parents=True, exist_ok=True)
    thumb.write_bytes(b"already here")
    await task_db.flush()

    counts = await _backfill_map_thumbs()
    assert (counts["written"], counts["levels"]) == (0, 1)
    assert thumb.read_bytes() == b"already here"
    assert files_service.map_lowest_zoom(m.campaign_id, m.id) == -2
