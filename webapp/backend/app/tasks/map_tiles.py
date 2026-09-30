"""Cutting a map image into tiles (lane 8 PR 6, #734, §3.9, IS-080).

Queued by ``app.services.map_service.upload_map_image`` through
``await enqueue(cut_map_tiles, ...)`` (#850: async code never publishes to
Celery directly). Writes a 256 px tile pyramid under the map's own private
directory (``app.services.files_service.map_tile_dir``) — one level below
the public media root, exactly where the original image already lives, so a
tile is exactly as private as the map it was cut from and is served through
the same private-files route the page's ``GET .../maps/{id}/tiles/{z}/{x}/{y}``
answers with ``X-Accel-Redirect``.

**One zoom level.** This cuts the image at its native resolution into
``256`` px tiles (``z = 0``); it does not build the downsampled levels a
very large map wants for "zoomed all the way out". The tile pyramid's
address (``z/x/y``) and ``tiles_status`` are exactly what a Leaflet-based
page (P7) needs to start reading tiles; adding lower-resolution levels later
is additive and does not move anything this PR ships. Said here rather than
claimed as done — see the PR description and the report.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Iterator

from app.database import task_session
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)

#: Pillow's tile size, and the size the private files route hands to the page.
TILE_SIZE = 256


def failure_words(exc: BaseException) -> str:
    """Why a map's tiles failed, as the GM's map page says it: in words,
    never the exception, which carries the server's paths (the log has it
    all)."""
    if type(exc).__name__ in {"UnidentifiedImageError", "DecompressionBombError"}:
        return "That picture couldn't be read as an image."
    return "The server couldn't save the map's tiles."


def cut_tiles(img) -> Iterator[tuple[int, int, bytes]]:
    """``(column, row, JPEG bytes)`` for every 256 px tile of *img*, at zoom 0.

    Pure: it touches neither the database nor the disk, so the task below and
    the dev demo seed (``demo/engine.py``, which may not queue Celery work)
    cut a map exactly the same way.
    """
    import io

    from PIL import Image

    img = img.convert("RGB")
    width, height = img.size
    for x0 in range(0, width, TILE_SIZE):
        for y0 in range(0, height, TILE_SIZE):
            box = (x0, y0, min(x0 + TILE_SIZE, width), min(y0 + TILE_SIZE, height))
            tile = img.crop(box)
            if tile.size != (TILE_SIZE, TILE_SIZE):
                # A map viewer draws every tile at the full 256 px, so a short
                # edge tile would be stretched to fill it. Pad it out instead,
                # in the colour of its own last corner.
                full = Image.new(
                    "RGB",
                    (TILE_SIZE, TILE_SIZE),
                    tile.getpixel((tile.width - 1, tile.height - 1)),
                )
                full.paste(tile, (0, 0))
                tile = full
            out = io.BytesIO()
            tile.save(out, format="JPEG", quality=85)
            yield x0 // TILE_SIZE, y0 // TILE_SIZE, out.getvalue()


@celery_app.task(name="app.tasks.map_tiles.cut_map_tiles")
def cut_map_tiles(map_id: str) -> dict:
    return asyncio.run(_cut_map_tiles_async(map_id))


async def _cut_map_tiles_async(map_id: str) -> dict:
    from app.models.map import Map
    from app.services import files_service

    async with task_session() as db:
        m = await db.get(Map, uuid.UUID(map_id))
        if m is None:
            logger.warning("cut_map_tiles: map %s no longer exists", map_id)
            return {"status": "gone", "map_id": map_id}
        if not m.image_path:
            m.tiles_status = "failed"
            m.tiles_failure_reason = "No image was uploaded for this map."
            await db.commit()
            return {"status": "failed", "map_id": map_id}

        try:
            from PIL import Image

            source = files_service.absolute_path(m.campaign_id, m.image_path)
            tile_dir = files_service.map_tile_dir(m.campaign_id, m.id)
            tile_dir.mkdir(parents=True, exist_ok=True)

            with Image.open(source) as img:
                tiles_written = 0
                for col, row, data in cut_tiles(img):
                    col_dir = tile_dir / "0" / str(col)
                    col_dir.mkdir(parents=True, exist_ok=True)
                    (col_dir / f"{row}.jpg").write_bytes(data)
                    tiles_written += 1

            m.tiles_status = "ready"
            m.tiles_failure_reason = None
            await db.commit()
            return {"status": "ready", "map_id": map_id, "tiles": tiles_written}
        except Exception as exc:  # noqa: BLE001 — any cutting failure, told plainly
            await db.rollback()
            m = await db.get(Map, uuid.UUID(map_id))
            if m is not None:
                m.tiles_status = "failed"
                m.tiles_failure_reason = failure_words(exc)
                await db.commit()
            logger.warning("cut_map_tiles %s failed: %s", map_id, exc)
            return {"status": "failed", "map_id": map_id, "error": str(exc)}
