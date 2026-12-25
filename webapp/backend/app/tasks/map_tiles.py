"""Cutting a map image into tiles (lane 8 PR 6, #734, §3.9, IS-080).

Queued by ``app.services.map_service.upload_map_image`` through
``await enqueue(restore_imported_map, ...)`` (#850: async code never
publishes to Celery directly), which checks the map's picture here, in the
worker, before its tiles are cut (#991, #1074: the backend has no room to
decode a map). An import queues **one** task for all its maps,
``restore_imported_maps``, which takes them in turn (#1077: a task per map
took both of the worker's two slots, one decoding and one waiting for the
lock, and a recording handed off meanwhile waited for the whole batch).
``cut_map_tiles`` is the tiles alone, kept for a task queued before an
upgrade. No map task waits in a slot for another's picture: one that finds
the lock held gives its slot back and comes again (``one_map_at_a_time``).
Writes a 256 px tile pyramid under the map's own private
directory (``app.services.files_service.map_tile_dir``) — one level below
the public media root, exactly where the original image already lives, so a
tile is exactly as private as the map it was cut from and is served through
the same private-files route the page's ``GET .../maps/{id}/tiles/{z}/{x}/{y}``
answers with ``X-Accel-Redirect``.

**A pyramid (#1282).** The image is cut at its native resolution into
``256`` px tiles (``z = 0``), and then at half that, a quarter, and so on
(``z = -1, -2, …``) until the whole map fits in one tile. A map opened
zoomed out to fit the screen reads the level that fits, a few dozen tiles,
not every native tile scaled down: an 8192 × 6144 map was 768 tiles and 10
to 15 seconds before it was drawn. ``levels.json`` in the tile directory,
written last, says the lower levels are complete (``{"min_zoom": -n}``); a
map without it is read at ``z = 0`` alone, as before, until
:func:`backfill_map_thumbs` cuts its levels.
"""

from __future__ import annotations

import asyncio
import fcntl
import json
import logging
import random
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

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
    return TILES_NOT_SAVED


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


def lowest_zoom(width: int, height: int) -> int:
    """The lowest zoom level a map of *width* × *height* is cut at (#1282): 0,
    or minus the number of halvings that bring its longest side within one
    tile."""
    n, side = 0, max(width, height)
    while side > TILE_SIZE:
        side = (side + 1) // 2
        n += 1
    return -n


def cut_lower_levels(img) -> Iterator[tuple[int, int, int, bytes]]:
    """``(z, column, row, JPEG bytes)`` for every tile of the levels below
    zoom 0 (#1282): the picture halved, then halved again, until it fits in
    one tile, each level cut as :func:`cut_tiles` cuts zoom 0. Pure, like
    :func:`cut_tiles`. Each level is made from the one above it, so the full
    picture is reduced once and every later level is a quarter of the last."""
    from PIL import Image

    level = img.convert("RGB")
    for z in range(-1, lowest_zoom(*img.size) - 1, -1):
        level = level.resize(
            ((level.width + 1) // 2, (level.height + 1) // 2),
            Image.Resampling.LANCZOS,
        )
        for col, row, data in cut_tiles(level):
            yield z, col, row, data


def write_lower_levels(tile_dir: Path, img) -> int:
    """Cut and store the levels below zoom 0, then ``levels.json``, which says
    they are complete; a map is read at its lower levels only once that file
    is there. Returns the tiles written."""
    written = 0
    for z, col, row, data in cut_lower_levels(img):
        col_dir = tile_dir / str(z) / str(col)
        col_dir.mkdir(parents=True, exist_ok=True)
        (col_dir / f"{row}.jpg").write_bytes(data)
        written += 1
    marker = tile_dir / "levels.json"
    partial = tile_dir / "levels.json.partial"
    partial.write_text(json.dumps({"min_zoom": lowest_zoom(*img.size)}))
    partial.replace(marker)
    return written


#: The longest side of a map's thumbnail, in pixels (#1263).
THUMB_SIZE = 1024
THUMB_QUALITY = 80


def make_thumbnail(img) -> bytes:
    """JPEG bytes of *img* scaled to fit ``THUMB_SIZE`` on its longest side
    (never enlarged). Pure, like :func:`cut_tiles`."""
    import io

    from PIL import Image

    thumb = img.convert("RGB")
    thumb.thumbnail((THUMB_SIZE, THUMB_SIZE), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    thumb.save(out, format="JPEG", quality=THUMB_QUALITY)
    return out.getvalue()


def write_thumbnail(campaign_id: uuid.UUID, map_id: uuid.UUID, data: bytes) -> None:
    """Store a thumbnail whole or not at all: a half-written one would be
    served."""
    from app.services import files_service

    path = files_service.map_thumb_path(campaign_id, map_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name("thumb.jpg.partial")
    partial.write_bytes(data)
    partial.replace(path)


#: How long a map task waits in its slot for another's picture before it
#: gives the slot back (#1077). Long enough to take the lock from a holder
#: that is between two maps, short next to anything else the worker does.
LOCK_WAIT_SECONDS = 3.0

#: A map task that found the lock held comes again after this many seconds,
#: half as long again each time, up to the cap, give or take a quarter (so
#: two that gave way together do not come back together).
BUSY_RETRY_FIRST_SECONDS = 5.0
BUSY_RETRY_CAP_SECONDS = 30.0
#: And this many times: about three hours of asking. 200 large maps of one
#: import are under two hours, and one asker only needs the gap between two
#: of them. Under the hourly sweep's eight hours, so the map says why here
#: before the sweep has to.
BUSY_MAX_RETRIES = 360


class MapLockBusy(Exception):
    """Another map's picture is in the worker, and still was after
    ``LOCK_WAIT_SECONDS``. Raised before any work is done."""


def busy_countdown(retries: int) -> float:
    """Seconds until a map task that gave its slot back comes again."""
    base = min(
        BUSY_RETRY_CAP_SECONDS, BUSY_RETRY_FIRST_SECONDS * 1.5 ** min(retries, 10)
    )
    return round(base * random.uniform(0.75, 1.25), 1)


def _take(handle, deadline: float) -> bool | None:
    """Lock *handle* without sleeping in the kernel for it. ``True`` when it
    is taken, ``False`` when another still held it at *deadline*, ``None``
    where the volume cannot lock."""
    while True:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)
        except OSError:
            return None


@contextmanager
def one_map_at_a_time(wait: float | None = None) -> Iterator[None]:
    """Hold the worker to one map's picture at a time, across its processes.

    Decoding a map takes memory by its pixels: checking a 49 MP picture
    peaked at 500 MB, and cutting its tiles decodes it again. The worker has
    1 GB and runs two tasks at once. Five 70 MB maps imported together, two
    at a time, took the worker to 806 MB (measured, #991 part 2); two 49 MP
    ones would not have fitted. One at a time, and with what each frees
    handed back, the same five peaked at 562 MB and four 49 MP ones at
    702 MB.

    A lock on a file in the media volume, which every worker process shares.
    The kernel lets it go when the process that holds it dies, so a killed
    check does not hold the next one up. Where the volume cannot lock (some
    network filesystems) the work goes ahead unlocked, as it did before.

    **It does not wait for long** (#1077). A task waiting here is a slot of
    the worker's two doing nothing, and with one slot decoding that is the
    whole worker: nothing else ran until the maps were done. So the lock is
    asked for *wait* seconds (``LOCK_WAIT_SECONDS``) and then
    :class:`MapLockBusy` is raised, before anything was done, for the task
    to give its slot back and come again.

    **Two files, so that a waiter gets a turn.** One process taking map
    after map lets the lock go and takes it again at once, and a waiter that
    only looks now and then would never find it free. Everyone takes the
    gate first and lets it go once they have the lock. A waiter holds the
    gate while it waits; the process that has just finished a map has to
    come through the gate for its next, finds it held, and the waiter takes
    the lock in between.
    """
    from app.config import settings

    try:
        directory = Path(settings.media_root) / "private"
        directory.mkdir(parents=True, exist_ok=True)
        gate = open(directory / ".map-pictures.gate", "w")  # noqa: SIM115
    except OSError:
        yield
        return
    try:
        lock = open(directory / ".map-pictures.lock", "w")  # noqa: SIM115
    except OSError:
        gate.close()
        yield
        return
    try:
        deadline = time.monotonic() + (LOCK_WAIT_SECONDS if wait is None else wait)
        try:
            taken = _take(gate, deadline)
            if taken is not False:
                taken = _take(lock, deadline)
        finally:
            gate.close()
        if taken is False:
            raise MapLockBusy()
        if taken is None:
            logger.warning("map pictures: the media volume cannot lock; going on")
        try:
            yield
        finally:
            # Before the next process takes the lock: what this one freed is
            # the room the next one needs.
            _give_back_memory()
    finally:
        lock.close()


def _give_back_memory() -> None:
    """Hand the memory a map's picture took back to the system.

    Freeing it is not enough. glibc keeps freed memory in the process that
    freed it, and each worker process that had decoded a map went on holding
    a hundred megabytes or more of nothing: after five maps the idle worker
    stood at 425 MB where it had started at 207 MB (measured, #991 part 2),
    and the next map's peak is counted on top of that. ``malloc_trim`` is
    glibc's; on anything else this does nothing.
    """
    import ctypes
    import gc

    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass


def _one_map(task, map_id: str, work) -> dict:
    """Run *work* for one map under the lock, or give the slot back.

    A task that finds another map's picture in the worker does not wait in
    its slot for it (#1077): it asks Celery to deliver it again later
    (``busy_countdown``), which frees the slot at once. After
    ``BUSY_MAX_RETRIES`` of those the map says, in words, that its picture
    was not checked; it is never left "cutting".
    """
    try:
        with one_map_at_a_time():
            return asyncio.run(work(map_id))
    except MapLockBusy:
        pass
    retries = task.request.retries or 0
    if retries >= BUSY_MAX_RETRIES:
        return asyncio.run(_fail_busy_map_async(map_id))
    raise task.retry(countdown=busy_countdown(retries), max_retries=BUSY_MAX_RETRIES)


@celery_app.task(
    name="app.tasks.map_tiles.cut_map_tiles", bind=True, max_retries=BUSY_MAX_RETRIES
)
def cut_map_tiles(self, map_id: str) -> dict:
    return _one_map(self, map_id, _cut_map_tiles_async)


async def _still_its_picture(db, map_id: str, campaign_id: uuid.UUID, picture: str):
    """The map, locked, while *picture* is still the one it has. ``None`` when
    it was removed, replaced or purged while its tiles were being cut: what
    was cut from it is deleted, and the row says what it was made to say
    since (#1702). Removing a picture commits first and deletes its files
    after, so whichever of the two comes second clears the disk."""
    from sqlalchemy import select

    from app.models.map import Map
    from app.services import files_service

    m = await db.scalar(
        select(Map)
        .where(Map.id == uuid.UUID(map_id))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if m is not None and m.image_path == picture:
        return m
    if m is None:
        files_service.remove_map_files(campaign_id, uuid.UUID(map_id))
    else:
        files_service.remove_map_cuts(campaign_id, m.id)
    return None  # the task ends here, and its session lets the row go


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

        campaign_id, picture = m.campaign_id, m.image_path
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
                tiles_written += write_lower_levels(tile_dir, img)
                write_thumbnail(m.campaign_id, m.id, make_thumbnail(img))

            m = await _still_its_picture(db, map_id, campaign_id, picture)
            if m is None:
                return {"status": "replaced", "map_id": map_id}
            m.tiles_status = "ready"
            m.tiles_failure_reason = None
            await db.commit()
            return {"status": "ready", "map_id": map_id, "tiles": tiles_written}
        except Exception as exc:  # noqa: BLE001 — any cutting failure, told plainly
            await db.rollback()
            m = await _still_its_picture(db, map_id, campaign_id, picture)
            if m is not None:
                m.tiles_status = "failed"
                m.tiles_failure_reason = failure_words(exc)
                await db.commit()
            logger.warning("cut_map_tiles %s failed: %s", map_id, exc)
            return {"status": "failed", "map_id": map_id, "error": str(exc)}


# ── Thumbnails for maps cut before there were any (#1263) ───────────────────


@celery_app.task(name="app.tasks.map_tiles.backfill_map_thumbs")
def backfill_map_thumbs() -> dict:
    """Write the thumbnail, and cut the zoom levels below 0 (#1282), of every
    map that has its picture and tiles but not those, a map at a time under
    the same lock the cutting takes. Safe to run any time and as often as
    wanted: it does nothing for a map that has both. It is on the beat schedule (daily), and the deploy can run it at
    once: ``celery -A app.tasks.celery_app call
    app.tasks.map_tiles.backfill_map_thumbs``. When the lock is busy it stops
    and the next run carries on."""
    return asyncio.run(_backfill_map_thumbs())


async def _backfill_map_thumbs() -> dict:
    from sqlalchemy import select

    from app.models.map import Map
    from app.services import files_service

    counts = {"written": 0, "levels": 0, "failed": 0, "busy": 0}
    async with task_session() as db:
        rows = (
            await db.execute(
                select(Map.id, Map.campaign_id, Map.image_path).where(
                    Map.tiles_status == "ready",
                    Map.image_path.is_not(None),
                    Map.deleted_at.is_(None),
                )
            )
        ).all()
    for map_id, campaign_id, image_path in rows:
        tile_dir = files_service.map_tile_dir(campaign_id, map_id)
        need_thumb = not files_service.map_thumb_path(campaign_id, map_id).is_file()
        need_levels = not (tile_dir / "levels.json").is_file()
        if not (need_thumb or need_levels):
            continue
        source = files_service.absolute_path(campaign_id, image_path)
        if not source.is_file():
            continue
        try:
            with one_map_at_a_time():
                from PIL import Image

                with Image.open(source) as img:
                    if need_thumb:
                        write_thumbnail(campaign_id, map_id, make_thumbnail(img))
                        counts["written"] += 1
                    if need_levels:
                        write_lower_levels(tile_dir, img)
                        counts["levels"] += 1
        except MapLockBusy:
            counts["busy"] += 1
            break
        except Exception as exc:  # noqa: BLE001 — one bad picture must not stop the rest
            counts["failed"] += 1
            logger.warning("backfill_map_thumbs %s failed: %s", map_id, exc)
    return counts


# ── A map's picture that came in an import (#991, export schema 18) ─────────

#: What the GM's map page says when an imported picture did not pass.
IMPORTED_NOT_AN_IMAGE = (
    "This map's picture came in an import and couldn't be read as an image, "
    "so the map has no picture. Add its picture again."
)
IMPORTED_CHECK_DIED = (
    "This map's picture came in an import and the server couldn't finish "
    "checking it, so the map has no picture. Add its picture again."
)
IMPORTED_TOO_LARGE = (
    "This map's picture came in an import and is too large for this server "
    "to check, so the map has no picture."
)


IMPORTED_BUSY = (
    "This map's picture came in an import and the server was busy with other "
    "maps for too long to check it, so the map has no picture. Add its "
    "picture again."
)
#: The same for a GM's upload; followed by what became of the map
#: (:func:`uploaded_words`).
UPLOADED_BUSY = (
    "The server was busy with other maps for too long to check that picture."
)
TILES_NOT_SAVED = "The server couldn't save the map's tiles."


@celery_app.task(
    name="app.tasks.map_tiles.restore_imported_map",
    bind=True,
    max_retries=BUSY_MAX_RETRIES,
)
def restore_imported_map(self, map_id: str) -> dict:
    # One of these per upload (and per map of an import queued before
    # #1077). One at a time, the check and the tiles both, and never waiting
    # in a slot for the lock: see ``_one_map``.
    return _one_map(self, map_id, _restore_imported_map_async)


async def _fail_busy_map_async(map_id: str) -> dict:
    """The lock was held every time this map's task asked, for hours: say
    so on the map and remove the file that was waiting. Does nothing to a
    map that is no longer waiting (another delivery got to it)."""
    from app.models.map import Map
    from app.services import files_service

    async with task_session() as db:
        m = await db.get(Map, uuid.UUID(map_id))
        if m is None:
            return {"status": "gone", "map_id": map_id}
        if m.tiles_status != "cutting":
            return {"status": "nothing", "map_id": map_id}
        uploads = (
            files_service.uploaded_map_path(m.campaign_id, m.id),
            files_service.uploaded_map_checking_path(m.campaign_id, m.id),
        )
        imports = (
            files_service.imported_map_path(m.campaign_id, m.id),
            files_service.imported_map_checking_path(m.campaign_id, m.id),
        )
        if any(path.exists() for path in uploads):
            words = uploaded_words(UPLOADED_BUSY, had_picture=m.image_path is not None)
        elif m.image_path:
            words = TILES_NOT_SAVED
        else:
            words = IMPORTED_BUSY
        for path in (*uploads, *imports):
            path.unlink(missing_ok=True)
        m.tiles_status = "failed"
        m.tiles_failure_reason = words
        await db.commit()
        logger.warning("map %s: gave up waiting for the worker's map lock", map_id)
        return {"status": "failed", "map_id": map_id, "error": "busy"}


async def _restore_imported_map_async(map_id: str) -> dict:
    """Check the picture an import left for this map, make it the map's
    image, and cut its tiles.

    The import copied the file to ``files_service.imported_map_path`` without
    decoding it, which the backend has no room to do (see that module). Here
    it goes through ``files_service.save_map_image``, the same check an upload
    gets: type by content, size cap, re-encoded clean. Only then does the map
    have an image, and its tiles are cut by the same code as an upload's.

    **Tried once.** Tasks are redelivered when their worker dies
    (``task_acks_late``), and a picture that takes more memory than the
    worker has would be redelivered to kill the next one. So the file is
    renamed before it is opened, and a delivery that finds the renamed file
    knows an earlier one died on it: the map is marked failed, in words, and
    the file removed.
    """
    from app.models.map import Map
    from app.services import files_service

    async with task_session() as db:
        m = await db.get(Map, uuid.UUID(map_id))
        if m is None:
            logger.warning("restore_imported_map: map %s no longer exists", map_id)
            return {"status": "gone", "map_id": map_id}

        # A GM's upload first (#1074): it is the newer word on what this
        # map's picture is, and unlike an import's it replaces one the map
        # has.
        uploaded = files_service.uploaded_map_path(m.campaign_id, m.id)
        uploaded_checking = files_service.uploaded_map_checking_path(
            m.campaign_id, m.id
        )
        if uploaded.exists() or uploaded_checking.exists():
            done = await _check_uploaded_picture(db, m, uploaded, uploaded_checking)
            if done is not None:
                return done
            return await _cut_map_tiles_async(map_id)

        waiting = files_service.imported_map_path(m.campaign_id, m.id)
        checking = files_service.imported_map_checking_path(m.campaign_id, m.id)

        async def failed(words: str, why: str) -> dict:
            # Nothing has been written to the row by any path that ends
            # here, so there is nothing to roll back first.
            waiting.unlink(missing_ok=True)
            checking.unlink(missing_ok=True)
            m.tiles_status = "failed"
            m.tiles_failure_reason = words
            await db.commit()
            logger.warning("restore_imported_map %s failed: %s", map_id, why)
            return {"status": "failed", "map_id": map_id, "error": why}

        if not waiting.exists() and not checking.exists():
            # No picture is waiting to be checked, imported or uploaded. The
            # only work a delivery can still owe is the tiles of a picture
            # that was saved and committed by an earlier delivery that then
            # died (#1078): cut them. Otherwise there is nothing to do, and
            # the row is **not** touched — a second task after a failed or
            # finished upload must not re-cut a map to "ready" or write an
            # import's reason over an upload's (#1078 fixes 4 and 6).
            if m.image_path and m.tiles_status == "cutting":
                return await _cut_map_tiles_async(map_id)
            return {"status": "nothing", "map_id": map_id}

        if m.image_path:
            # The map has a picture already, and it is the one to keep: a GM
            # added one while this import's check waited its turn, and theirs
            # is not to be written over. Only the tiles are left to do.
            waiting.unlink(missing_ok=True)
            checking.unlink(missing_ok=True)
        elif checking.exists():
            return await failed(IMPORTED_CHECK_DIED, "an earlier check did not finish")
        else:
            waiting.rename(checking)
            done = await _check_imported_picture(db, m, checking, failed)
            if done is not None:
                return done

    return await _cut_map_tiles_async(map_id)


async def _check_imported_picture(db, m, checking, failed) -> dict | None:
    """Put the file at *checking* through the upload's check and make it
    the map's image. None when it is; the failure's answer when it is not."""
    from app.services import files_service

    try:
        files_service.map_picture_size(checking)
        data = checking.read_bytes()
        path, width, height, size = files_service.save_map_image(
            data, m.campaign_id, m.id
        )
        del data
    except files_service.MapTooLarge as exc:
        return await failed(IMPORTED_TOO_LARGE, str(exc))
    except files_service.AttachmentError as exc:
        return await failed(IMPORTED_NOT_AN_IMAGE, str(exc))
    except Exception as exc:  # noqa: BLE001 — told plainly, the log has it
        return await failed(IMPORTED_CHECK_DIED, repr(exc))

    m.image_path = path
    m.width = width
    m.height = height
    m.bytes = size
    m.tiles_status = "cutting"
    m.tiles_failure_reason = None
    # Committed before the tiles: the map shows its picture, untiled,
    # while they are cut.
    await db.commit()
    checking.unlink(missing_ok=True)
    return None


# ── All the maps of one import, in turn (#1077) ─────────────────────────────

#: After this long the walk hands itself back to the queue between two maps
#: and is delivered again behind whatever was waiting there. A task that ran
#: for the whole of a 200-map import would hold one of the worker's two
#: slots for all of it; with a transcription in the other, a reminder would
#: wait for the maps.
WALK_SLICE_SECONDS = 30.0
#: A map the walk was on when its process died is tried once more, then
#: failed. (A picture's *check* is never tried twice: ``.checking`` is found
#: and the map failed on the second go. This is what bounds a death while
#: the tiles were cut, where no file says so.)
WALK_MAX_TRIES = 2
#: Deliveries in a row that ended without a word and without finishing a
#: map. Past it the maps still waiting are failed, in words: a walk that
#: cannot run is not redelivered for ever.
WALK_MAX_DEATHS = 5
#: A delivery that raised (the database is away, say) comes again after
#: this long, and counts as a death: five minutes of that and the walk gives
#: up.
WALK_ERROR_RETRY_SECONDS = 60.0


def _walk_dir() -> Path:
    from app.config import settings

    return Path(settings.media_root) / "private" / ".map-imports"


def import_walk_state_path(campaign_id: uuid.UUID) -> Path:
    """Where the walk of one import's maps keeps its place: which map it is
    on, and how many times it has given way or died. Written at every step,
    so its age is also how the hourly sweep knows a walk is alive. No
    campaign's file: nothing an export carries or a failed import removes."""
    return _walk_dir() / f"{campaign_id}.json"


def import_walk_alive(campaign_id: uuid.UUID, since) -> bool:
    """Whether a walk of this campaign's imported maps has taken a step
    after *since* (a datetime). It writes its state before and after every
    map and each time it gives way, and no one map takes hours."""
    try:
        return import_walk_state_path(campaign_id).stat().st_mtime > since.timestamp()
    except OSError:
        return False


#: A walk writes its state at every map and each time it gives way, so one
#: that has said nothing for this long is not running: it is waiting in the
#: queue behind long work, or its task was lost (a worker killed outright
#: keeps what it held until the broker's visibility timeout, days). The
#: hourly sweep queues it again; a walk too many does nothing.
WALK_STALLED_SECONDS = 15 * 60.0


def stalled_import_walks(since) -> list[str]:
    """The campaigns whose walk last took a step after *since* (so the sweep
    has not given it up) and more than ``WALK_STALLED_SECONDS`` ago."""
    try:
        found = sorted(_walk_dir().glob("*.json"))
    except OSError:
        return []
    stalled = []
    quiet_since = time.time() - WALK_STALLED_SECONDS
    for path in found:
        try:
            last = path.stat().st_mtime
            uuid.UUID(path.stem)
        except (OSError, ValueError):
            continue
        if since.timestamp() < last <= quiet_since:
            stalled.append(path.stem)
    return stalled


def drop_stale_import_walks(since) -> int:
    """Remove the state of walks that have not taken a step after *since*:
    their task was lost. For the hourly sweep, after it has failed their
    maps. How many were removed."""
    dropped = 0
    try:
        found = list(_walk_dir().iterdir())
    except OSError:
        return 0
    for path in found:
        try:
            if path.stat().st_mtime > since.timestamp():
                continue
            if path.suffix == ".json":
                # Its lock with it, whatever the lock's age: a second
                # delivery that found nothing to do opened it since.
                path.unlink()
                path.with_suffix(".lock").unlink(missing_ok=True)
                dropped += 1
            elif not path.with_suffix(".json").exists():
                path.unlink(missing_ok=True)
        except OSError:
            continue
    return dropped


class _Walk:
    """The place a walk has reached, on disk."""

    def __init__(self, campaign_id: uuid.UUID) -> None:
        self.path = import_walk_state_path(campaign_id)
        self.lock_path = self.path.with_suffix(".lock")

    def load(self) -> dict:
        try:
            state = json.loads(self.path.read_text())
        except (OSError, ValueError):
            state = {}
        if not isinstance(state, dict):
            state = {}
        return {
            "at": state.get("at"),
            "tries": int(state.get("tries") or 0),
            "deaths": int(state.get("deaths") or 0),
            "yields": int(state.get("yields") or 0),
            "running": bool(state.get("running")),
        }

    def save(self, state: dict) -> None:
        # Whole or not at all: a process killed here leaves the last state.
        partial = self.path.with_suffix(".partial")
        partial.write_text(json.dumps(state))
        partial.replace(self.path)

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)
        self.lock_path.unlink(missing_ok=True)


@contextmanager
def _one_walk_per_import(campaign_id: uuid.UUID) -> Iterator[_Walk | None]:
    """The walk of this campaign's imported maps, or ``None`` if another
    process is on it now. A lock of its own, per campaign, never waited for.
    The kernel lets it go when its process dies, so a redelivery after a
    kill takes the walk up."""
    walk = _Walk(campaign_id)
    try:
        walk.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(walk.lock_path, "w")  # noqa: SIM115
    except OSError:
        yield walk
        return
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield None
            return
        except OSError:
            pass  # a volume that cannot lock: go on, as the map lock does
        yield walk
    finally:
        handle.close()


@celery_app.task(
    name="app.tasks.map_tiles.restore_imported_maps", bind=True, max_retries=None
)
def restore_imported_maps(self, campaign_id: str) -> dict:
    """Check the pictures an import left for this campaign's maps and cut
    their tiles, one map after another, in this one task (#1077).

    An import used to queue a task per map. The worker has two slots and
    maps are taken one at a time, so one slot decoded while the other held
    the next map's task, waiting for the lock: both were the maps', and a
    recording handed off then waited for all of them (200 small maps:
    108 seconds; 200 large ones would be over an hour). One task per import
    is one slot at most.

    It gives that slot back too: when another map's picture is in the
    worker (an upload's, or another import's walk) it does not wait for it,
    and every ``WALK_SLICE_SECONDS`` it goes to the back of the queue
    between two maps. Either way Celery delivers it again and it goes on
    from the maps still waiting. ``max_retries=None``: those are not
    failures, and what bounds the walk is in its state
    (``WALK_MAX_DEATHS``, ``BUSY_MAX_RETRIES``).
    """
    try:
        result = asyncio.run(_restore_imported_maps_async(campaign_id))
    except Exception as exc:  # noqa: BLE001 — the database, say; come again
        # Not a death (the task would not be redelivered) but counted as
        # one: the state still says "running", so the next delivery adds it
        # up and, past WALK_MAX_DEATHS, fails what is left in words.
        logger.warning("restore_imported_maps %s: %r", campaign_id, exc)
        raise self.retry(countdown=WALK_ERROR_RETRY_SECONDS) from exc
    if result["status"] == "busy":
        raise self.retry(countdown=result["retry_in"])
    if result["status"] == "more":
        # No countdown: to the back of the queue, behind what is waiting.
        raise self.retry(countdown=0)
    return result


async def _maps_waiting(campaign_id: uuid.UUID, at: str | None) -> list[str]:
    """The campaign's maps an import left a picture for that the worker has
    not finished, in a stable order: as they were made, then by name. And
    the map a dead walk was on, whose file may be gone (its picture saved,
    its tiles not cut)."""
    from sqlalchemy import select

    from app.models.map import Map
    from app.services import files_service

    async with task_session() as db:
        rows = (
            await db.execute(
                select(Map.id)
                .where(Map.campaign_id == campaign_id, Map.tiles_status == "cutting")
                .order_by(Map.created_at, Map.name, Map.id)
            )
        ).all()
    return [
        str(map_id)
        for (map_id,) in rows
        if str(map_id) == at
        or files_service.imported_map_path(campaign_id, map_id).exists()
        or files_service.imported_map_checking_path(campaign_id, map_id).exists()
    ]


async def _fail_unfinished_maps(map_ids: list[str]) -> int:
    """Each of these maps that is still "cutting" says its picture was not
    checked (or, if it has one, that its tiles were not saved), and the file
    that was waiting is removed. How many."""
    from app.models.map import Map

    failed = 0
    async with task_session() as db:
        for map_id in map_ids:
            m = await db.get(Map, uuid.UUID(map_id))
            if m is None or m.tiles_status != "cutting":
                continue
            if m.image_path:
                m.tiles_status = "failed"
                m.tiles_failure_reason = TILES_NOT_SAVED
            else:
                fail_lost_imported_map(m)
            failed += 1
        await db.commit()
    return failed


async def _restore_imported_maps_async(campaign_id: str) -> dict:
    """One delivery of the walk. Its answer's ``status``:

    * ``done``: nothing is left waiting (the state file is removed);
    * ``busy``: another map's picture is in the worker; come again in
      ``retry_in`` seconds;
    * ``more``: ``WALK_SLICE_SECONDS`` are up and maps are left; come again
      at once, behind whatever is queued;
    * ``walking``: another process is on this campaign's walk (a second
      delivery, a duplicate): nothing to do;
    * ``gave-up``: the walk died or gave way too many times in a row; what
      was left is failed, in words.

    **A redelivery after a kill goes on, and does not loop.** The state
    names the map the walk is on before it is opened. A delivery that finds
    the last one never said it had stopped counts a death. The map it died
    on is handed to the same per-map code, which fails a picture whose
    check was begun (``imported.checking``) without opening it again; one
    that died while its tiles were cut is tried once more
    (``WALK_MAX_TRIES``) and then failed. So every death but one costs a
    map, and the walk ends.
    """
    cid = uuid.UUID(campaign_id)
    started = time.monotonic()
    with _one_walk_per_import(cid) as walk:
        if walk is None:
            return {"status": "walking", "campaign_id": campaign_id}
        state = walk.load()
        if state["running"]:
            state["deaths"] += 1
        state["running"] = True
        walk.save(state)

        waiting = await _maps_waiting(cid, state["at"])
        done: list[dict] = []

        def answer(status: str, **more) -> dict:
            return {"status": status, "campaign_id": campaign_id, "maps": done, **more}

        if state["deaths"] > WALK_MAX_DEATHS or state["yields"] > BUSY_MAX_RETRIES:
            failed = await _fail_unfinished_maps(waiting)
            walk.clear()
            logger.warning(
                "restore_imported_maps %s: gave up with %d map(s) left (%s)",
                campaign_id,
                failed,
                state,
            )
            return answer("gave-up", failed=failed)

        for index, map_id in enumerate(waiting):
            tries = state["tries"] + 1 if state["at"] == map_id else 1
            if tries > WALK_MAX_TRIES:
                await _fail_unfinished_maps([map_id])
                done.append({"status": "failed", "map_id": map_id, "error": "died"})
                state.update(at=None, tries=0, deaths=0)
                walk.save(state)
                continue
            try:
                # The lock for this map only: an upload's task gets its turn
                # between two maps of an import.
                with one_map_at_a_time():
                    state.update(at=map_id, tries=tries)
                    walk.save(state)
                    result = await _restore_imported_map_async(map_id)
            except MapLockBusy:
                state["yields"] += 1
                state["running"] = False
                walk.save(state)
                return answer("busy", retry_in=busy_countdown(state["yields"] - 1))
            done.append(result)
            state.update(at=None, tries=0, deaths=0, yields=0)
            walk.save(state)
            left = len(waiting) - index - 1
            if left and time.monotonic() - started >= WALK_SLICE_SECONDS:
                state["running"] = False
                walk.save(state)
                return answer("more", left=left)

        walk.clear()
        return answer("done")


# ── A map's picture that a GM uploaded (#1074) ───────────────────────────────

#: What the GM's map page says when an uploaded picture did not pass. Each is
#: followed by what became of the map (:func:`uploaded_words`).
UPLOADED_NOT_AN_IMAGE = "That picture couldn't be read as an image."
UPLOADED_CHECK_DIED = "The server couldn't finish checking that picture."


def uploaded_words(why: str, *, had_picture: bool) -> str:
    """*why* an uploaded picture was not used, and what the map has now."""
    if had_picture:
        return f"{why} The map keeps the picture it had."
    return f"{why} The map has no picture. Add its picture again."


def refuse_upload(m, why: str) -> None:
    """Say on the map that an uploaded picture was not used. The picture it
    had is as good as it was: with its tiles whole it stays "ready", and is
    still served in tiles (#1702)."""
    from app.services import files_service

    had_picture = m.image_path is not None
    whole = had_picture and files_service.map_tiles_whole(m.campaign_id, m.id)
    m.tiles_status = "ready" if whole else "failed"
    m.tiles_failure_reason = uploaded_words(why, had_picture=had_picture)


def _mtime(path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return -1.0


async def _check_uploaded_picture(db, m, waiting, checking) -> dict | None:
    """Put the upload at *waiting* through the check and make it the map's
    image, in place of any it had. None when it is (the caller then cuts the
    tiles); the failure's answer when it is not, and then the map's picture
    is the one it had.

    Tried once, as an import's is (``_restore_imported_map_async``): the file
    is renamed to *checking* before it is opened, so a delivery that finds
    only the renamed one knows an earlier delivery already took it on. Two
    things can leave *checking* behind: a decode that died (out of memory) —
    the map had no new picture committed — or a success that committed the
    new picture and died before removing the file. They are told apart by
    the row (#1078 fix 6): if ``image_path`` points at a file newer than
    *checking*, this upload was saved and only its tiles remain; otherwise
    an earlier decode died on it.
    """
    from app.services import files_service

    map_id = str(m.id)

    async def failed(why: str, log: str) -> dict:
        # Only the file that was checked: one uploaded since is waiting for
        # a task of its own.
        checking.unlink(missing_ok=True)
        refuse_upload(m, why)
        await db.commit()
        logger.warning("restore_imported_map %s: upload failed: %s", map_id, log)
        return {"status": "failed", "map_id": map_id, "error": log}

    if not waiting.exists():
        # A redelivery that found the renamed file. Did the earlier delivery
        # save the picture before it died, or die on the decode?
        saved = m.image_path and files_service.absolute_path(
            m.campaign_id, m.image_path
        )
        if saved and saved.exists() and _mtime(saved) > _mtime(checking):
            checking.unlink(missing_ok=True)
            files_service.drop_replaced_map_image(m.campaign_id, m.id, m.image_path)
            return None  # the picture is in; the caller cuts its tiles
        return await failed(UPLOADED_CHECK_DIED, "an earlier check did not finish")
    # The file to check. Any ``checking`` from a dead delivery is replaced.
    checking.unlink(missing_ok=True)
    waiting.rename(checking)

    try:
        files_service.map_picture_size(checking)
        data = checking.read_bytes()
        path, width, height, size = files_service.save_map_image(
            data, m.campaign_id, m.id
        )
        del data
    except files_service.MapTooLarge as exc:
        # Its own sentence: the picture's size and the largest taken.
        return await failed(str(exc), str(exc))
    except files_service.AttachmentError as exc:
        words = str(exc)
        if "damaged or incomplete" not in words:
            words = UPLOADED_NOT_AN_IMAGE
        return await failed(words, str(exc))
    except Exception as exc:  # noqa: BLE001 — told plainly, the log has it
        return await failed(UPLOADED_CHECK_DIED, repr(exc))

    m.image_path = path
    m.width = width
    m.height = height
    m.bytes = size
    m.tiles_status = "cutting"
    m.tiles_failure_reason = None
    # Commit the new picture, then remove the file it came from, then the old
    # picture. The new picture is under a name of its own
    # (``save_map_image``), so the old one is whole until the row switches. A
    # crash between the commit and the unlink leaves *checking* behind with
    # the row already pointing at a newer file, which the redelivery branch
    # above reads as done rather than as a failure (#1078 fix 6).
    await db.commit()
    checking.unlink(missing_ok=True)
    files_service.drop_replaced_map_image(m.campaign_id, m.id, path)
    return None


def picture_still_waiting(m, since) -> bool:
    """Whether a picture for this map was left for the worker after *since*
    (a datetime): it is waiting its turn, not lost. The sweep below goes by
    when the map was made, and a GM may give an old map its picture today.
    Or its import's maps are still being taken in turn (#1077): the task
    that does that has said so since *since* (:func:`import_walk_alive`)."""
    from app.services import files_service

    if import_walk_alive(m.campaign_id, since):
        return True
    for path in (
        files_service.uploaded_map_path(m.campaign_id, m.id),
        files_service.uploaded_map_checking_path(m.campaign_id, m.id),
    ):
        try:
            if path.stat().st_mtime > since.timestamp():
                return True
        except OSError:
            continue
    return False


def fail_lost_imported_map(m) -> None:
    """A map whose picture was never checked, because the task that would
    have checked it was never queued or was lost: say so on its page, and
    remove the file that was waiting. For the hourly sweep
    (``cleanup_tasks.unstick_lost_tasks``), which finds maps "cutting" with
    no image: an import's, or a GM's upload to a map that had none."""
    from app.services import files_service

    uploads = (
        files_service.uploaded_map_path(m.campaign_id, m.id),
        files_service.uploaded_map_checking_path(m.campaign_id, m.id),
    )
    was_uploaded = any(path.exists() for path in uploads)
    for path in (
        *uploads,
        files_service.imported_map_path(m.campaign_id, m.id),
        files_service.imported_map_checking_path(m.campaign_id, m.id),
    ):
        path.unlink(missing_ok=True)
    m.tiles_status = "failed"
    m.tiles_failure_reason = (
        uploaded_words(UPLOADED_CHECK_DIED, had_picture=False)
        if was_uploaded
        else IMPORTED_CHECK_DIED
    )


def clear_stuck_upload(m) -> bool:
    """A replacement upload to a map that **already has** a picture, whose
    worker task was lost between the row's commit and the enqueue (#1078
    fix 3): remove the file that was waiting and leave the map on the picture
    it still has, "ready" if its tiles are whole and "failed" if not. ``True``
    if there was such a file.

    Only for a map that is "cutting" with a picture: one with no picture goes
    to :func:`fail_lost_imported_map` instead, and one that is genuinely
    mid-cut has no waiting upload file and is left alone."""
    from app.services import files_service

    found = False
    for path in (
        files_service.uploaded_map_path(m.campaign_id, m.id),
        files_service.uploaded_map_checking_path(m.campaign_id, m.id),
    ):
        if path.exists():
            path.unlink(missing_ok=True)
            found = True
    if found:
        # "ready" only with its tiles there: its first cut may have failed.
        whole = files_service.map_tiles_whole(m.campaign_id, m.id)
        m.tiles_status = "ready" if whole else "failed"
        m.tiles_failure_reason = (
            None if whole else uploaded_words(UPLOADED_CHECK_DIED, had_picture=True)
        )
    return found


def cut_was_lost(m, since) -> bool:
    """Whether a map with a picture has been "cutting" since before *since*:
    its task was lost with the picture already in, and nothing else would
    ever say so (#1702). By the picture's own time, as a map has no other:
    the cut starts the moment the picture is in."""
    from app.services import files_service

    if m.tiles_status != "cutting" or not m.image_path:
        return False
    picture = files_service.absolute_path(m.campaign_id, m.image_path)
    return _mtime(picture) < since.timestamp()
