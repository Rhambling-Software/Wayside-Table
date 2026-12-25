"""A map's uploaded picture is checked in the worker, not the backend (#1074).

Checking a picture means decoding it. A legitimate 70 MB map took more memory
to decode than the backend has, pixel bound or no: 8192×6144 with
transparency peaked at 515 MB alone, in a container of 512 MB that runs at
340 to 425 MB warm. An import has left a map's picture for the worker since
#991; an upload now does the same.

The route stores the upload in pieces and answers with the map "cutting".
What needs no decoding it refuses at once. The worker checks the picture,
makes it the map's image and cuts its tiles, and if the picture does not
pass, the map's page says why. A map that had a picture keeps it until the
new one has passed.

In this directory for its fixtures: ``queued`` and ``worker`` are the
import's (``conftest.py``), and it is the same task.
"""

from __future__ import annotations

import io
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from PIL import Image

from app.models.map import Atlas, Map
from app.services import files_service, image_service
from app.tasks import map_tiles, reminder_tasks


def _png(size=(64, 48), colour=(10, 20, 30)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, format="PNG")
    return out.getvalue()


def _jpeg(size=(96, 64)) -> bytes:
    img = Image.new("RGB", size)
    img.putdata(
        [
            ((x * 7) % 256, (y * 11) % 256, 90)
            for y in range(size[1])
            for x in range(size[0])
        ]
    )
    out = io.BytesIO()
    img.save(out, format="JPEG")
    return out.getvalue()


def _base(world) -> str:
    return f"/api/campaigns/{world.campaign.id}"


async def _a_map(db, world, **kw) -> Map:
    atlas = Atlas(campaign_id=world.campaign.id, name="The Amber Coast")
    db.add(atlas)
    await db.flush()
    m = Map(
        campaign_id=world.campaign.id, atlas_id=atlas.id, name="The coast road", **kw
    )
    db.add(m)
    await db.commit()
    return m


async def _upload(api, world, m, picture: bytes, name="m.png", who="dana"):
    return await api(
        who,
        "POST",
        f"{_base(world)}/maps/{m.id}/image",
        files={"file": (name, picture, "image/png")},
    )


def _waiting(world, m):
    return files_service.uploaded_map_path(world.campaign.id, m.id)


def _checking(world, m):
    return files_service.uploaded_map_checking_path(world.campaign.id, m.id)


def _map_dir(media_root, world, m):
    return (
        media_root
        / "private"
        / "campaigns"
        / str(world.campaign.id)
        / "maps"
        / str(m.id)
    )


def _names(media_root, world, m) -> list[str]:
    # The stored picture is ``original.<content-hash>.<ext>`` (#1078 fix 6);
    # collapse the hash so a test can name the file without knowing it.
    root = _map_dir(media_root, world, m)
    out = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        rel = str(p.relative_to(root))
        if rel.startswith("original."):
            rel = "original" + p.suffix
        out.append(rel)
    return sorted(out)


@pytest.fixture
def never_decoded(monkeypatch):
    monkeypatch.setattr(
        image_service,
        "_reencode",
        lambda *a, **k: pytest.fail("the picture was decoded in the backend"),
    )


# ── The route stores it and asks the worker ──────────────────────────────────


async def test_an_upload_is_stored_for_the_worker_and_not_decoded(
    api, world, db, media_root, queued, never_decoded
):
    m = await _a_map(db, world)
    picture = _png()
    response = await _upload(api, world, m, picture)
    assert response.status_code == 200, response.text
    body = response.json()
    # Waiting: no picture yet, and the page polls on "cutting".
    assert (body["tiles_status"], body["has_image"]) == ("cutting", False)
    assert (body["width"], body["height"]) == (None, None)
    assert body["tiles_failure_reason"] is None
    assert queued == [str(m.id)]
    # The upload as it came, under no name anything serves.
    assert _names(media_root, world, m) == ["uploaded"]
    assert _waiting(world, m).read_bytes() == picture
    response = await api("dana", "GET", f"{_base(world)}/maps/{m.id}/image")
    assert response.status_code == 404


async def test_the_upload_is_copied_in_pieces_and_never_read_whole(
    api, world, db, media_root, queued, monkeypatch
):
    from starlette.datastructures import UploadFile

    async def read(self, size=-1):
        pytest.fail("the upload was read into memory")

    monkeypatch.setattr(UploadFile, "read", read)
    m = await _a_map(db, world)
    picture = _jpeg((900, 700))
    assert len(picture) > 2 * 65536  # more than one piece
    response = await _upload(api, world, m, picture)
    assert response.status_code == 200, response.text
    assert _waiting(world, m).read_bytes() == picture


async def test_the_worker_checks_it_and_the_map_has_its_picture(
    api, world, db, media_root, queued, worker
):
    m = await _a_map(db, world)
    await _upload(api, world, m, _png((300, 280)))

    result = await worker(str(m.id))
    assert result["status"] == "ready", result
    await db.refresh(m)
    assert (m.width, m.height, m.tiles_status) == (300, 280, "ready")
    assert m.tiles_failure_reason is None
    # Zoom 0, and the level below it (#1282): 300 × 280 halves to fit one tile.
    assert _names(media_root, world, m) == [
        "original.png",
        "thumb.jpg",
        "tiles/-1/0/0.jpg",
        "tiles/0/0/0.jpg",
        "tiles/0/0/1.jpg",
        "tiles/0/1/0.jpg",
        "tiles/0/1/1.jpg",
        "tiles/levels.json",
    ]
    body = (await api("dana", "GET", f"{_base(world)}/maps/{m.id}")).json()
    assert (body["has_image"], body["tiles_status"]) == (True, "ready")


async def test_a_second_delivery_of_a_ready_map_does_nothing(
    api, world, db, media_root, queued, worker, monkeypatch
):
    """A redelivery after the map is ready, with no file left, neither
    re-checks the picture nor re-cuts the tiles: it leaves the row alone
    (#1078 fix 4)."""
    m = await _a_map(db, world)
    await _upload(api, world, m, _png())
    assert (await worker(str(m.id)))["status"] == "ready"
    monkeypatch.setattr(
        files_service, "save_map_image", lambda *a: pytest.fail("checked again")
    )
    # "nothing" returns before any tile cut, so a cut here would be a bug.
    result = await worker(str(m.id))
    assert result["status"] == "nothing"
    await db.refresh(m)
    assert m.tiles_status == "ready"


# ── What needs no decoding is refused at once ────────────────────────────────


async def test_what_is_not_a_picture_is_a_422_and_nothing_is_left(
    api, world, db, media_root, queued
):
    m = await _a_map(db, world)
    response = await _upload(api, world, m, b"%PDF-1.4 not a picture at all\n")
    assert response.status_code == 422, response.text
    assert "Unsupported image type" in response.json()["detail"]
    assert queued == [] and not _map_dir(media_root, world, m).exists()

    response = await _upload(api, world, m, b"")
    assert response.status_code == 422, response.text


async def test_a_map_over_the_size_cap_is_a_422_and_nothing_is_left(
    api, world, db, media_root, queued, monkeypatch
):
    monkeypatch.setattr(files_service.settings, "map_max_upload_bytes", 100)
    m = await _a_map(db, world)
    response = await _upload(api, world, m, _png((200, 200)))
    assert response.status_code == 422, response.text
    assert response.json() == {"detail": "Image exceeds maximum size of 0 MB"}
    assert queued == [] and not _map_dir(media_root, world, m).exists()


async def test_the_size_cap_holds_when_no_size_was_declared(tmp_path, monkeypatch):
    """Counted as it is copied, so a body that did not say how long it was
    is cut off at the cap all the same."""
    import uuid

    monkeypatch.setattr(files_service.settings, "media_root", str(tmp_path))
    monkeypatch.setattr(files_service.settings, "map_max_upload_bytes", 70_000)
    picture = _jpeg((900, 700))
    with pytest.raises(files_service.AttachmentError):
        files_service.store_uploaded_map(
            io.BytesIO(picture), None, uuid.uuid4(), uuid.uuid4()
        )
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []


@pytest.mark.parametrize("fmt", ["PNG", "GIF"])
async def test_an_animated_map_is_a_422(api, world, db, media_root, queued, fmt):
    frames = [Image.new("RGB", (40, 30), (60 * n, 90, 160)) for n in range(3)]
    out = io.BytesIO()
    frames[0].save(out, format=fmt, save_all=True, append_images=frames[1:])
    m = await _a_map(db, world)
    response = await _upload(api, world, m, out.getvalue())
    assert response.status_code == 422, response.text
    assert response.json() == {
        "detail": (
            "A map is one picture, and this one has 3 frames. "
            "Save it as a still picture and add that."
        )
    }
    assert queued == [] and not _map_dir(media_root, world, m).exists()


async def test_a_player_cannot_upload_and_nothing_is_stored(
    api, world, db, media_root, queued
):
    m = await _a_map(db, world)
    response = await _upload(api, world, m, _png(), who="priya")
    assert response.status_code == 403
    assert queued == [] and not _map_dir(media_root, world, m).exists()


# ── A picture that does not pass says so on the map's page ───────────────────


async def test_a_damaged_picture_fails_in_the_worker_in_words(
    api, world, db, media_root, queued, worker
):
    """Its header reads, so the route took it. Its pixels do not."""
    whole = _jpeg()
    m = await _a_map(db, world)
    response = await _upload(api, world, m, whole[: len(whole) // 2])
    assert response.status_code == 200, response.text

    result = await worker(str(m.id))
    assert result["status"] == "failed"
    body = (await api("dana", "GET", f"{_base(world)}/maps/{m.id}")).json()
    assert (body["has_image"], body["tiles_status"]) == (False, "failed")
    assert body["tiles_failure_reason"] == (
        "This image is damaged or incomplete, so it could not be read. "
        "The map has no picture. Add its picture again."
    )
    assert _names(media_root, world, m) == []


async def test_the_worker_asks_the_pixels_again_before_it_decodes(
    api, world, db, media_root, queued, worker, monkeypatch
):
    """The file the worker opens is the one on disk now, not the one the
    route looked at."""
    m = await _a_map(db, world)
    await _upload(api, world, m, _png())
    monkeypatch.setattr(image_service, "MAP_MAX_PIXELS", 100)
    monkeypatch.setattr(
        image_service, "_reencode", lambda *a, **k: pytest.fail("it was decoded")
    )
    result = await worker(str(m.id))
    assert result["status"] == "failed"
    await db.refresh(m)
    assert m.tiles_failure_reason == (
        "This picture is 64 × 48 pixels, 3,072 pixels in all. "
        "The largest picture taken here is 100 pixels. "
        "The map has no picture. Add its picture again."
    )
    assert _names(media_root, world, m) == []


async def test_a_check_that_killed_its_worker_is_not_tried_again(
    api, world, db, media_root, queued, worker, monkeypatch
):
    """The task is redelivered when its worker dies. The file was renamed
    before it was opened, so the next delivery knows, and does not open it."""
    m = await _a_map(db, world)
    await _upload(api, world, m, _png())
    _waiting(world, m).rename(_checking(world, m))
    monkeypatch.setattr(
        files_service, "save_map_image", lambda *a: pytest.fail("opened again")
    )
    result = await worker(str(m.id))
    assert result["status"] == "failed"
    await db.refresh(m)
    assert m.tiles_failure_reason == (
        "The server couldn't finish checking that picture. "
        "The map has no picture. Add its picture again."
    )
    assert _names(media_root, world, m) == []


async def test_if_the_worker_cannot_be_asked_the_map_says_so(
    api, world, db, media_root, monkeypatch
):
    def refused(*a):
        raise ConnectionError("broker down")

    monkeypatch.setattr(map_tiles.restore_imported_map, "delay", refused)
    m = await _a_map(db, world)
    response = await _upload(api, world, m, _png())
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["has_image"], body["tiles_status"]) == (False, "failed")
    assert body["tiles_failure_reason"] == (
        "The server couldn't start checking that picture. "
        "The map has no picture. Add its picture again."
    )
    assert _names(media_root, world, m) == []


# ── Replacing a picture keeps the old one until the new one passes ───────────


async def _with_picture(api, world, db, worker, picture: bytes) -> Map:
    m = await _a_map(db, world)
    await _upload(api, world, m, picture)
    assert (await worker(str(m.id)))["status"] == "ready"
    await db.refresh(m)
    return m


async def test_the_old_picture_is_served_until_the_new_one_has_passed(
    api, world, db, media_root, queued, worker
):
    old = _png((300, 280), (200, 10, 10))
    m = await _with_picture(api, world, db, worker, old)
    old_path = m.image_path
    stored = files_service.absolute_path(world.campaign.id, old_path).read_bytes()

    response = await _upload(api, world, m, _jpeg((96, 64)))
    assert response.status_code == 200, response.text
    body = response.json()
    # Still the old picture, at the old size, while the new one waits.
    assert (body["has_image"], body["tiles_status"]) == (True, "cutting")
    assert (body["width"], body["height"]) == (300, 280)
    image = await api("dana", "GET", f"{_base(world)}/maps/{m.id}/image")
    assert image.headers["X-Accel-Redirect"].endswith(old_path)
    assert (
        files_service.absolute_path(world.campaign.id, old_path).read_bytes() == stored
    )
    assert "tiles/0/1/1.jpg" in _names(media_root, world, m)

    assert (await worker(str(m.id)))["status"] == "ready"
    await db.refresh(m)
    assert (m.width, m.height, m.tiles_status) == (96, 64, "ready")
    assert m.image_path.startswith(
        f"campaigns/{world.campaign.id}/maps/{m.id}/original."
    )
    assert m.image_path.endswith(".jpg")
    # The old picture and the tiles cut from it are gone; the new one's
    # tiles are the only ones.
    assert _names(media_root, world, m) == [
        "original.jpg",
        "thumb.jpg",
        "tiles/0/0/0.jpg",
        "tiles/levels.json",
    ]


async def test_a_new_picture_that_fails_leaves_the_old_one(
    api, world, db, media_root, queued, worker
):
    m = await _with_picture(api, world, db, worker, _png((300, 280)))
    before = _names(media_root, world, m)
    old_path = m.image_path
    whole = _jpeg()

    await _upload(api, world, m, whole[: len(whole) // 2])
    result = await worker(str(m.id))
    assert result["status"] == "failed"
    await db.refresh(m)
    assert (m.image_path, m.width, m.height) == (old_path, 300, 280)
    # Its tiles are as whole as they were, so it is still served in them.
    assert m.tiles_status == "ready"
    assert m.tiles_failure_reason == (
        "This image is damaged or incomplete, so it could not be read. "
        "The map keeps the picture it had."
    )
    assert _names(media_root, world, m) == before
    url = f"{_base(world)}/maps/{m.id}"
    assert (await api("priya", "GET", f"{url}/tiles/0/0/0")).status_code == 200
    assert (await api("priya", "GET", f"{url}/thumb")).status_code == 200
    # The GM has read it.
    r = await api("dana", "PATCH", url, json={"picture_refusal_seen": True})
    assert r.status_code == 200, r.text
    assert (r.json()["tiles_status"], r.json()["tiles_failure_reason"]) == (
        "ready",
        None,
    )


async def test_a_refused_picture_leaves_a_map_without_tiles_failed(
    api, world, db, media_root, queued, worker
):
    m = await _with_picture(api, world, db, worker, _png((300, 280)))
    files_service.remove_map_cuts(world.campaign.id, m.id)
    whole = _jpeg()
    await _upload(api, world, m, whole[: len(whole) // 2])
    assert (await worker(str(m.id)))["status"] == "failed"
    await db.refresh(m)
    assert m.tiles_status == "failed"
    # And that is not something to wave away.
    r = await api(
        "dana",
        "PATCH",
        f"{_base(world)}/maps/{m.id}",
        json={"picture_refusal_seen": True},
    )
    assert r.json()["tiles_failure_reason"]


async def test_a_second_upload_before_the_first_is_checked_is_the_one_checked(
    api, world, db, media_root, queued, worker
):
    m = await _a_map(db, world)
    await _upload(api, world, m, _png((64, 48)))
    await _upload(api, world, m, _png((80, 60)))
    assert queued == [str(m.id), str(m.id)]
    # The second upload overwrote the first's file, so there is one to check.
    assert _names(media_root, world, m) == ["uploaded"]
    results = [(await worker(str(m.id)))["status"] for _ in queued]
    # One delivery checks and cuts; the other finds nothing left to do.
    assert sorted(results) == ["nothing", "ready"]
    await db.refresh(m)
    assert (m.width, m.height) == (80, 60) and m.tiles_status == "ready"


async def test_an_upload_takes_the_place_of_an_imports_waiting_picture(
    api, world, db, media_root, queued, worker
):
    m = await _a_map(db, world, tiles_status="cutting")
    imported = files_service.imported_map_path(world.campaign.id, m.id)
    imported.parent.mkdir(parents=True)
    imported.write_bytes(_png((40, 40)))
    await _upload(api, world, m, _png((64, 48)))
    assert not imported.exists()
    assert (await worker(str(m.id)))["status"] == "ready"
    await db.refresh(m)
    assert (m.width, m.height) == (64, 48)


# ── A map nobody will check stops saying "cutting" ───────────────────────────


async def test_the_hourly_sweep_leaves_an_upload_that_is_waiting_its_turn(
    api, world, db, media_root, queued, same_task_session
):
    """The sweep goes by when the map was made, and a GM may give a map made
    long ago its picture today. One whose task was lost is failed in the
    upload's words."""
    long_ago = datetime.now(timezone.utc) - timedelta(days=30)
    waiting_its_turn = await _a_map(db, world, created_at=long_ago)
    lost = await _a_map(db, world, created_at=long_ago)
    await _upload(api, world, waiting_its_turn, _png())
    await _upload(api, world, lost, _png())
    stale = (datetime.now(timezone.utc) - timedelta(hours=9)).timestamp()
    os.utime(_waiting(world, lost), (stale, stale))

    counts = await reminder_tasks._unstick_lost_tasks_async()
    assert counts.get("map") == 1
    for m in (waiting_its_turn, lost):
        await db.refresh(m)
    assert waiting_its_turn.tiles_status == "cutting"
    assert _waiting(world, waiting_its_turn).is_file()
    assert lost.tiles_status == "failed"
    assert lost.tiles_failure_reason == (
        "The server couldn't finish checking that picture. "
        "The map has no picture. Add its picture again."
    )
    assert _names(media_root, world, lost) == []


# ── Redelivery and lost tasks (#1078 fixes 3, 4, 6, 8) ───────────────────────


async def test_a_redelivery_after_a_successful_upload_is_not_marked_failed(
    api, world, db, media_root, queued, worker
):
    """A worker that committed the new picture and died before removing the
    file it checked would, on redelivery, have found the renamed file and
    marked the finished map failed (#1078 fix 6b). The row now points at a
    file newer than the leftover, so the redelivery reads it as done."""
    m = await _a_map(db, world)
    await _upload(api, world, m, _png((300, 280)))
    assert (await worker(str(m.id)))["status"] == "ready"
    await db.refresh(m)
    kept = m.image_path

    # Recreate the crash: the checked file is back, older than the saved
    # picture, and the row is mid-"cutting" as it was just after the commit.
    checking = _checking(world, m)
    checking.write_bytes(_png((300, 280)))
    saved = files_service.absolute_path(world.campaign.id, kept)
    old = saved.stat().st_mtime - 10
    os.utime(checking, (old, old))
    m.tiles_status = "cutting"
    await db.flush()

    result = await worker(str(m.id))
    assert result["status"] == "ready"
    await db.refresh(m)
    assert m.image_path == kept and m.tiles_status == "ready"
    assert not checking.exists()


async def test_a_redelivery_after_a_failed_first_upload_does_not_rewrite_it(
    api, world, db, media_root, queued, worker
):
    """The first upload (no earlier picture) failed and left no file. A
    redelivery finds nothing and must leave the failure exactly as it is,
    not write an import's reason over it (#1078 fix 4)."""
    whole = _jpeg()
    m = await _a_map(db, world)
    await _upload(api, world, m, whole[: len(whole) // 2])
    assert (await worker(str(m.id)))["status"] == "failed"
    await db.refresh(m)
    reason = m.tiles_failure_reason
    assert "The map has no picture" in reason

    result = await worker(str(m.id))
    assert result["status"] == "nothing"
    await db.refresh(m)
    assert m.tiles_status == "failed" and m.tiles_failure_reason == reason


async def test_two_versions_in_a_row_do_not_collide_on_disk(
    api, world, db, media_root, queued, worker
):
    """A replacement is written under a name of its own, so the old file is
    whole until the row switches (#1078 fix 6a); afterwards only the new one
    is left."""
    m = await _a_map(db, world)
    await _upload(api, world, m, _png((300, 280), (1, 2, 3)))
    assert (await worker(str(m.id)))["status"] == "ready"
    await _upload(api, world, m, _png((300, 280), (9, 8, 7)))
    assert (await worker(str(m.id)))["status"] == "ready"
    await db.refresh(m)
    # Exactly one original.* remains, and it is the one the row names.
    originals = [n for n in _names(media_root, world, m) if n.startswith("original")]
    assert originals == ["original.png"]


async def test_the_sweep_keeps_the_old_picture_when_a_replacement_is_lost(
    api, world, db, media_root, queued, worker, same_task_session
):
    """A replacement upload to a map that already has a picture, whose task
    was lost between the commit and the enqueue: the map stayed "cutting"
    forever, because the sweep only looked at maps with no picture (#1078
    fix 3). Now its stale file is removed and it goes back to "ready" on the
    picture it still has."""
    long_ago = datetime.now(timezone.utc) - timedelta(days=30)
    m = await _a_map(db, world, created_at=long_ago)
    await _upload(api, world, m, _png((300, 280)))
    assert (await worker(str(m.id)))["status"] == "ready"
    await db.refresh(m)
    kept = m.image_path

    # A replacement upload arrives and the task is lost: the row is "cutting"
    # and a stale `uploaded` file waits.
    m.tiles_status = "cutting"
    await db.flush()
    waiting = _waiting(world, m)
    waiting.write_bytes(_png((64, 48)))
    stale = (datetime.now(timezone.utc) - timedelta(hours=9)).timestamp()
    os.utime(waiting, (stale, stale))

    counts = await reminder_tasks._unstick_lost_tasks_async()
    assert counts.get("map") == 1
    await db.refresh(m)
    assert m.tiles_status == "ready"
    assert m.image_path == kept  # the picture it still has
    assert m.tiles_failure_reason is None
    assert not waiting.exists()


async def test_the_sweep_leaves_a_mid_cut_map_with_a_picture_alone(
    api, world, db, media_root, queued, worker, same_task_session
):
    """A map that is genuinely mid-tile-cut has a picture and no waiting
    upload file; the sweep must not disturb it."""
    long_ago = datetime.now(timezone.utc) - timedelta(days=30)
    m = await _a_map(db, world, created_at=long_ago)
    await _upload(api, world, m, _png((300, 280)))
    assert (await worker(str(m.id)))["status"] == "ready"
    await db.refresh(m)
    m.tiles_status = "cutting"  # as if a cut were still running
    await db.flush()

    counts = await reminder_tasks._unstick_lost_tasks_async()
    assert counts.get("map", 0) == 0
    await db.refresh(m)
    assert m.tiles_status == "cutting"


async def test_a_cancelled_upload_removes_the_file_it_left(
    api, world, db, media_root, monkeypatch
):
    """If the client goes away while the copy runs, the thread still finishes
    and renames the file into place; the route notices the cancellation and
    removes it (#1078 fix 8)."""
    from app.services import map_service

    atlas = Atlas(campaign_id=world.campaign.id, name="A")
    db.add(atlas)
    await db.flush()
    m = Map(campaign_id=world.campaign.id, atlas_id=atlas.id, name="M")
    db.add(m)
    await db.commit()

    real = files_service.store_uploaded_map

    def copy_then_cancel(source, declared, cid, mid):
        real(source, declared, cid, mid)  # the file is now in place
        raise __import__("asyncio").CancelledError()

    async def to_thread(fn, *a):
        return fn(*a)

    monkeypatch.setattr(files_service, "store_uploaded_map", copy_then_cancel)
    monkeypatch.setattr(map_service.asyncio, "to_thread", to_thread)

    import io as _io

    from starlette.datastructures import UploadFile

    upload = UploadFile(filename="m.png", file=_io.BytesIO(_png()))
    with pytest.raises(__import__("asyncio").CancelledError):
        await map_service.upload_map_image(db, m, upload)
    assert not _waiting(world, m).exists()


async def test_a_picture_removed_while_it_is_cut_leaves_nothing(
    api, world, db, media_root, queued, worker, monkeypatch
):
    from app.tasks import map_tiles

    m = await _with_picture(api, world, db, worker, _png((300, 280)))
    map_id = str(m.id)

    async def gone(db_, *a):
        # What Files → Remove commits while the task is at work.
        m.image_path = None
        m.tiles_status = "none"
        await db.commit()
        return await real(db_, *a)

    real = map_tiles._still_its_picture
    monkeypatch.setattr(map_tiles, "_still_its_picture", gone)
    out = await map_tiles._cut_map_tiles_async(map_id)
    assert out["status"] == "replaced"
    m = await db.get(Map, uuid.UUID(map_id), populate_existing=True)
    assert (m.tiles_status, m.tiles_failure_reason) == ("none", None)
    assert not files_service.map_tile_dir(world.campaign.id, m.id).exists()
    assert not files_service.map_thumb_path(world.campaign.id, m.id).exists()


async def test_a_cut_that_fails_after_its_picture_went_says_nothing_on_the_map(
    api, world, db, media_root, queued, worker, monkeypatch
):
    """The files went from under it: that is not a picture that can't be read."""
    from app.tasks import map_tiles

    m = await _with_picture(api, world, db, worker, _png((300, 280)))
    map_id = str(m.id)
    real = map_tiles._still_its_picture

    async def gone(db_, *a):
        m = await db_.get(Map, uuid.UUID(map_id), populate_existing=True)
        m.image_path = None
        m.tiles_status = "none"
        await db_.commit()
        return await real(db_, *a)

    def broken(*_a):
        raise OSError("gone")

    async def kept():
        """The test's own rows are in the transaction a real one would undo."""

    monkeypatch.setattr(db, "rollback", kept)
    monkeypatch.setattr(map_tiles, "_still_its_picture", gone)
    monkeypatch.setattr(map_tiles, "write_thumbnail", broken)
    assert (await map_tiles._cut_map_tiles_async(map_id))["status"] == "failed"
    m = await db.get(Map, uuid.UUID(map_id), populate_existing=True)
    assert (m.tiles_status, m.tiles_failure_reason) == ("none", None)
    assert not files_service.map_tile_dir(world.campaign.id, m.id).exists()


async def test_a_map_purged_while_it_is_cut_leaves_no_folder(
    api, world, db, media_root, queued, worker, monkeypatch
):
    from app.tasks import map_tiles

    m = await _with_picture(api, world, db, worker, _png((300, 280)))
    map_id, folder = str(m.id), _map_dir(media_root, world, m)
    real = map_tiles._still_its_picture

    async def gone(db_, *a):
        await db.delete(m)
        await db.commit()
        return await real(db_, *a)

    monkeypatch.setattr(map_tiles, "_still_its_picture", gone)
    out = await map_tiles._cut_map_tiles_async(map_id)
    assert out["status"] == "replaced"
    assert not folder.exists()


async def test_the_sweep_cuts_again_a_map_whose_cut_was_lost(
    api, world, db, media_root, queued, worker, same_task_session, monkeypatch
):
    import os

    from app.tasks import map_tiles

    long_ago = datetime.now(timezone.utc) - timedelta(days=30)
    m = await _a_map(db, world, created_at=long_ago)
    await _upload(api, world, m, _png((300, 280)))
    assert (await worker(str(m.id)))["status"] == "ready"
    await db.refresh(m)
    m.tiles_status = "cutting"
    await db.flush()
    picture = files_service.absolute_path(world.campaign.id, m.image_path)
    os.utime(picture, (long_ago.timestamp(), long_ago.timestamp()))
    now = datetime.now(timezone.utc)
    assert map_tiles.cut_was_lost(m, now)
    m.tiles_status = "ready"
    assert not map_tiles.cut_was_lost(m, now)
    m.tiles_status = "cutting"
    asked = []

    async def ask(task, *args):
        asked.append((task.name, *args))

    monkeypatch.setattr("app.enqueue.enqueue", ask)
    counts = await reminder_tasks._unstick_lost_tasks_async()
    assert counts.get("map") == 1
    assert (map_tiles.cut_map_tiles.name, str(m.id)) in asked


async def test_the_sweep_does_not_call_a_map_with_no_tiles_ready(
    api, world, db, media_root, queued, worker
):
    from app.tasks import map_tiles

    m = await _with_picture(api, world, db, worker, _png((300, 280)))
    files_service.remove_map_cuts(world.campaign.id, m.id)
    await _upload(api, world, m, _png((64, 48)))
    assert map_tiles.clear_stuck_upload(m) is True
    assert m.tiles_status == "failed"
    assert m.tiles_failure_reason.endswith("The map keeps the picture it had.")


async def test_files_small_copy_goes_with_the_map_and_a_binned_one_is_unused(
    api, world, db, media_root, queued, worker
):
    from app.services import stored_files

    m = await _with_picture(api, world, db, worker, _png((300, 280)))

    async def listed():
        rows = await stored_files.gather(db, world.campaign.id)
        return next(f for f in rows if f.map_id == m.id)

    f = await listed()
    assert (f.in_use, f.reason) == (True, None)
    assert await stored_files.thumbnail_relative(f)
    copies = stored_files._thumb_dir(world.campaign.id)
    assert list(copies.glob("m-*"))
    atlas = await db.get(Atlas, m.atlas_id)
    for row in (m, atlas):
        row.deleted_at = datetime.now(timezone.utc)
        await db.flush()
        f = await listed()
        assert (f.in_use, f.reason) == (False, "map_deleted")
        row.deleted_at = None
        await db.flush()
    files_service.remove_map_files(world.campaign.id, m.id)
    assert not list(copies.glob("m-*"))


async def test_a_new_picture_or_a_removed_page_picture_drops_the_small_copy(media_root):
    from app.services import stored_files

    campaign, one, two = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    copies = stored_files._thumb_dir(campaign)
    copies.mkdir(parents=True)
    for name in (f"m-{one}-1.jpg", f"m-{two}-1.jpg", f"p-{one}-1.jpg"):
        (copies / name).write_bytes(b"x")
    files_service.drop_replaced_map_image(campaign, one, "a/original.png")
    assert sorted(p.name for p in copies.iterdir()) == sorted(
        [f"m-{two}-1.jpg", f"p-{one}-1.jpg"]
    )
    files_service.drop_small_copies(campaign, f"p-{one}")
    assert [p.name for p in copies.iterdir()] == [f"m-{two}-1.jpg"]
