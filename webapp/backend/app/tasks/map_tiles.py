"""Cutting a map image into tiles (lane 8 PR 6, #734, §3.9, IS-080).

Queued by ``app.services.map_service.upload_map_image`` and by an import
through ``await enqueue(restore_imported_map, ...)`` (#850: async code never
publishes to Celery directly), which checks the map's picture here, in the
worker, before its tiles are cut (#991, #1074: the backend has no room to
decode a map). ``cut_map_tiles`` is the tiles alone, kept for a task queued
before an upgrade. Writes a 256 px tile pyramid under the map's own private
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
import fcntl
import logging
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


@contextmanager
def one_map_at_a_time() -> Iterator[None]:
    """Hold the worker to one map's picture at a time, across its processes.

    Decoding a map takes memory by its pixels: checking a 49 MP picture
    peaked at 500 MB, and cutting its tiles decodes it again. The worker has
    1 GB and runs two tasks at once, and an import queues one task per map.
    Five 70 MB maps imported together, two at a time, took the worker to
    806 MB (measured, #991 part 2); two 49 MP ones would not have fitted.
    One at a time, and with what each frees handed back, the same five
    peaked at 562 MB and four 49 MP ones at 702 MB.

    A lock on a file in the media volume, which every worker process shares.
    The kernel lets it go when the process that holds it dies, so a killed
    check does not hold the next one up. Where the volume cannot lock (some
    network filesystems) the work goes ahead unlocked, as it did before.
    """
    from app.config import settings

    try:
        directory = Path(settings.media_root) / "private"
        directory.mkdir(parents=True, exist_ok=True)
        lock = open(directory / ".map-pictures.lock", "w")  # noqa: SIM115
    except OSError:
        yield
        return
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
        except OSError:
            logger.warning("map pictures: the media volume cannot lock; going on")
        yield
    finally:
        # Before the next process takes the lock: what this one freed is
        # the room the next one needs.
        _give_back_memory()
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


@celery_app.task(name="app.tasks.map_tiles.cut_map_tiles")
def cut_map_tiles(map_id: str) -> dict:
    with one_map_at_a_time():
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


@celery_app.task(name="app.tasks.map_tiles.restore_imported_map")
def restore_imported_map(map_id: str) -> dict:
    # An import queues one of these per map. One at a time, the check and
    # the tiles both: see ``one_map_at_a_time``.
    with one_map_at_a_time():
        return asyncio.run(_restore_imported_map_async(map_id))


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
    had_picture = m.image_path is not None

    async def failed(why: str, log: str) -> dict:
        # Only the file that was checked: one uploaded since is waiting for
        # a task of its own.
        checking.unlink(missing_ok=True)
        m.tiles_status = "failed"
        m.tiles_failure_reason = uploaded_words(why, had_picture=had_picture)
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
    when the map was made, and a GM may give an old map its picture today."""
    from app.services import files_service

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
    (``reminder_tasks.unstick_lost_tasks``), which finds maps "cutting" with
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
    it still has, its tiles cut. ``True`` if there was such a file.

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
        m.tiles_status = "ready"
        m.tiles_failure_reason = None
    return found
