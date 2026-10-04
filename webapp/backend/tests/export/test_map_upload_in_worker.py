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
    root = _map_dir(media_root, world, m)
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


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
    assert _names(media_root, world, m) == [
        "original.png",
        "tiles/0/0/0.jpg",
        "tiles/0/0/1.jpg",
        "tiles/0/1/0.jpg",
        "tiles/0/1/1.jpg",
    ]
    body = (await api("dana", "GET", f"{_base(world)}/maps/{m.id}")).json()
    assert (body["has_image"], body["tiles_status"]) == (True, "ready")


async def test_a_second_delivery_only_cuts_the_tiles_again(
    api, world, db, media_root, queued, worker, monkeypatch
):
    m = await _a_map(db, world)
    await _upload(api, world, m, _png())
    assert (await worker(str(m.id)))["status"] == "ready"
    monkeypatch.setattr(
        files_service, "save_map_image", lambda *a: pytest.fail("checked again")
    )
    assert (await worker(str(m.id)))["status"] == "ready"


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
    assert m.image_path.endswith("original.jpg")
    # The old picture and the tiles cut from it are gone; the new one's
    # tiles are the only ones.
    assert _names(media_root, world, m) == ["original.jpg", "tiles/0/0/0.jpg"]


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
    assert m.tiles_status == "failed"
    assert m.tiles_failure_reason == (
        "This image is damaged or incomplete, so it could not be read. "
        "The map keeps the picture it had."
    )
    assert _names(media_root, world, m) == before


async def test_a_second_upload_before_the_first_is_checked_is_the_one_checked(
    api, world, db, media_root, queued, worker
):
    m = await _a_map(db, world)
    await _upload(api, world, m, _png((64, 48)))
    await _upload(api, world, m, _png((80, 60)))
    assert queued == [str(m.id), str(m.id)]
    assert _names(media_root, world, m) == ["uploaded"]
    for _ in queued:
        assert (await worker(str(m.id)))["status"] == "ready"
    await db.refresh(m)
    assert (m.width, m.height) == (80, 60)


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
