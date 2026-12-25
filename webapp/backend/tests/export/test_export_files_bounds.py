"""What an import of files will not be made to do (#991 part 2; the review of
export schema 18).

``test_export_files_maps`` is what an honest export and import carry. These
are the bounds on a file made by hand, and the corners where a crash or a
second actor could lose or overwrite something:

* **How many.** An import brings a picture for at most 200 maps and at most
  5,000 attachments; past that the rows come and the files are left out and
  listed. An archive entry is one file's: named twice, the import is refused.
* **How large.** A map's picture has one frame. A page's picture and an image
  attachment are decoded in the backend, so their pixels are asked of the
  header first; one over the bound is left out and listed, never decoded.
* **Over a cap.** A file larger than this server takes for one file is left
  out and listed, by the export and by the import. It does not refuse the
  import: a stored file can be over the cap its own upload passed.
* **Crashes and races.** A map nobody will ever check stops saying
  "cutting"; a commit that landed is not undone on disk; a picture a GM
  uploaded is not written over by the import's; a picture already saved is
  not reported lost.
* **No audience is not the table's.** A row of the map with no audience
  comes back as the GMs'.
"""

from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from PIL import Image
from sqlalchemy import select

from app.models.lore_entry import LoreAttachment, LoreEntry
from app.models.map import Atlas, Map, MapLink
from app.services import (
    atlas_archive,
    files_archive,
    files_service,
    image_service,
)
from app.tasks import cleanup_tasks, map_tiles
from tests.export.test_export_bin import _export, _ok, _rows
from tests.export.test_export_files_maps import (  # noqa: F401
    _attach,
    _base,
    _busy_png,
    _campaign_dirs,
    _file,
    _files_under,
    _import,
    _marker,
    _new_rows,
    _one_map,
    _page,
    _pdf,
    _png,
    _post,
    _private,
    _upload_map,
)

# ── Builders ─────────────────────────────────────────────────────────────────


def _archive(data: dict, **entries: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("data.json", json.dumps(data))
        for name, body in entries.items():
            zf.writestr(name, body)
    return buf.getvalue()


def _flat_png(size: tuple[int, int]) -> bytes:
    """One flat colour in one bit: a few kilobytes of file, however many
    pixels."""
    out = io.BytesIO()
    Image.new("1", size).save(out, format="PNG")
    return out.getvalue()


def _frames(size: tuple[int, int], count: int, fmt: str) -> bytes:
    frames = [Image.new("RGB", size, (40 * n % 256, 90, 160)) for n in range(count)]
    out = io.BytesIO()
    frames[0].save(out, format=fmt, save_all=True, append_images=frames[1:])
    return out.getvalue()


def _never_decoded(monkeypatch) -> None:
    """Fail the test if anything is decoded: the check is of the header."""
    monkeypatch.setattr(
        image_service,
        "validate_and_reencode",
        lambda *a, **k: pytest.fail("the picture was decoded"),
    )


async def _attachments(db, new_id) -> list[LoreAttachment]:
    pages = [p.id for p in await _rows(db, LoreEntry, new_id)]
    return list(
        (
            await db.scalars(
                select(LoreAttachment).where(LoreAttachment.lore_entry_id.in_(pages))
            )
        ).all()
    )


# ── 1. How many, and an entry is one file's ──────────────────────────────────


async def test_an_import_brings_a_picture_for_200_maps_and_lists_the_rest(
    api, world, db, media_root, queued, walks
):
    """A file can name tens of thousands of maps. Each picture is a check
    for the worker and hundreds of tiles: 200 come, and the maps past that
    come without their picture, each listed. And the 200 are **one** task
    (#1077): a task each took both of the worker's slots until the last."""
    assert getattr(atlas_archive, "MAX_MAP_PICTURES", None) == 200
    picture = _png((8, 8))
    file = _file()
    file["atlas"]["maps"] = [
        {
            "key": str(n),
            "atlas_key": "a",
            "name": f"Map {n:03}",
            "image_asset_path": f"media/maps/{n}.png",
        }
        for n in range(205)
    ]
    content = _archive(file, **{f"media/maps/{n}.png": picture for n in range(205)})

    new_id, answer = await _import(api, content)
    maps = (await _new_rows(db, new_id))["maps"]
    assert len(maps) == 205
    assert walks == [str(new_id)] and queued == []
    assert answer["files_left_out"] == [
        {"kind": "map", "name": f"Map {n}", "reason": "count", "size_bytes": None}
        for n in range(200, 205)
    ]
    assert {m.tiles_status for name, m in maps.items() if name >= "Map 200"} == {"none"}
    assert sum(p.name == "imported" for p in _files_under(media_root)) == 200


async def test_an_import_brings_so_many_attachments_and_lists_the_rest(
    api, world, db, media_root, queued, monkeypatch
):
    assert getattr(files_archive, "MAX_ATTACHMENTS", None) == 5000
    monkeypatch.setattr(files_archive, "MAX_ATTACHMENTS", 3, raising=False)
    file = _file()
    file["lore_entries"] = [
        {
            "key": str(p),
            "title": f"Page {p}",
            "entry_type": "document",
            "body": "",
            "attachments": [
                {"asset_path": f"media/files/{p}_{n}.txt", "bytes": 6} for n in range(2)
            ],
        }
        for p in range(3)
    ]
    content = _archive(
        file,
        **{f"media/files/{p}_{n}.txt": b"hello\n" for p in range(3) for n in range(2)},
    )
    new_id, answer = await _import(api, content)
    assert len(await _attachments(db, new_id)) == 3
    assert answer["files_left_out"] == [
        {"kind": "attachment", "name": "Page 1", "reason": "count", "size_bytes": 6},
        {"kind": "attachment", "name": "Page 2", "reason": "count", "size_bytes": 6},
        {"kind": "attachment", "name": "Page 2", "reason": "count", "size_bytes": 6},
    ]


@pytest.mark.parametrize("shared", ["two maps", "two attachments", "a map and a file"])
async def test_an_entry_named_as_two_files_refuses_the_import(
    api, world, db, media_root, queued, walks, shared
):
    """An export gives every file an entry of its own. One small entry named
    45,000 times is 45,000 files to store and check for the price of one,
    and passes every bound on size."""
    file = _file()
    one = {"key": "m2", "atlas_key": "a", "name": "A second map"}
    if shared != "two attachments":
        file["atlas"]["maps"][0]["image_asset_path"] = "media/x.png"
    if shared == "two maps":
        file["atlas"]["maps"].append({**one, "image_asset_path": "media/x.png"})
    if shared == "two attachments":
        file["lore_entries"][0]["attachments"] = [{"asset_path": "media/x.png"}] * 2
    if shared == "a map and a file":
        file["lore_entries"][0]["attachments"] = [{"asset_path": "media/x.png"}]
    before = _campaign_dirs(media_root)

    response = await _post(api, _archive(file, **{"media/x.png": _png()}))
    assert response.status_code == 422, response.text
    assert response.json() == {
        "detail": (
            "This archive names 'media/x.png' as more than one file. "
            "A Wayside Table export never does. Nothing was imported."
        )
    }
    assert _campaign_dirs(media_root) == before and queued == [] and walks == []


@pytest.mark.parametrize("fmt", ["PNG", "GIF"])
async def test_a_map_picture_with_more_than_one_frame_is_left_out(
    api, world, db, media_root, queued, walks, fmt
):
    """A map is one picture. An animated one is decoded a frame at a time,
    each the full size: its frames are counted from the header, and none of
    them is decoded to find out."""
    picture = _frames((40, 30), 3, fmt)
    new_id, m, answer = await _one_map(api, db, picture)
    assert answer["files_left_out"] == [
        {"kind": "map", "name": "A map", "reason": "pixels", "size_bytes": len(picture)}
    ]
    assert (m.image_path, m.tiles_status) == (None, "none")
    assert walks == [] and _files_under(_private(media_root, new_id)) == []


def test_a_maps_pixels_are_its_frames_times_its_size(tmp_path):
    one = tmp_path / "one.png"
    one.write_bytes(_png((40, 30)))
    assert files_service.map_picture_size(one) == (40, 30)
    for fmt in ("PNG", "GIF"):
        many = tmp_path / f"many.{fmt.lower()}"
        many.write_bytes(_frames((40, 30), 2, fmt))
        with pytest.raises(files_service.MapTooLarge):
            files_service.map_picture_size(many)


async def test_the_worker_asks_the_frames_again_before_it_decodes(
    api, world, db, media_root, queued, worker, monkeypatch
):
    """The file the worker opens is the one on disk now, not the one the
    import looked at."""
    new_id, m, _answer = await _one_map(api, db, _png((40, 40)))
    files_service.imported_map_path(new_id, m.id).write_bytes(
        _frames((40, 40), 4, "PNG")
    )
    monkeypatch.setattr(
        files_service, "save_map_image", lambda *a: pytest.fail("it was decoded")
    )
    result = await worker(str(m.id))
    assert result["status"] == "failed"
    await db.refresh(m)
    assert m.tiles_failure_reason == map_tiles.IMPORTED_TOO_LARGE
    assert m.image_path is None and _files_under(_private(media_root, new_id)) == []


# ── 2. A file over its cap is left out, by the export and by the import ──────


async def test_a_stored_file_over_the_cap_is_left_out_and_listed_not_refused(
    api, world, db, media_root, queued, walks, monkeypatch, tiny_png_bytes
):
    """What is stored is the upload re-encoded, and can be larger than the
    upload was: a 60 MB JPEG saved again at quality 90 came to more than the
    75 MB cap. An export carried it, and the server that made the export
    then refused its own archive. Now the export leaves such a file out and
    says so, and an import that meets one leaves it out and says so."""
    base = _base(world.campaign.id)
    page = await _page(db, world, "The harbourmaster's letter", audience_kind="table")
    await _attach(api, db, world, page, "letter.pdf", _pdf(3))
    await _attach(api, db, world, page, "hours.txt", b"Open at the second bell.\n")
    await _ok(
        await api(
            "dana",
            "POST",
            f"{base}/lore/{world.article.id}/image",
            files={"file": ("p.png", tiny_png_bytes, "image/png")},
        )
    )
    atlas = Atlas(campaign_id=world.campaign.id, name="The Amber Coast")
    db.add(atlas)
    await db.flush()
    region = Map(
        campaign_id=world.campaign.id, atlas_id=atlas.id, name="The coast road"
    )
    db.add(region)
    await db.flush()
    await _upload_map(api, db, region, _busy_png((120, 120)), queued)
    whole, archive, _data = await _export(api, world)
    sizes = {
        n: archive.getinfo(n).file_size
        for n in archive.namelist()
        if n.startswith("media/")
    }
    pdf = next(n for n in sizes if n.endswith(".pdf"))
    text = next(n for n in sizes if n.endswith(".txt"))
    # The caps come down to just under the PDF and the map: the stored files
    # are now over them, as a re-encoded one can be.
    assert sizes[text] < sizes[pdf] - 1
    monkeypatch.setattr(
        files_service.settings, "media_max_upload_bytes", sizes[pdf] - 1
    )
    monkeypatch.setattr(
        files_service.settings, "map_max_upload_bytes", sizes["media/maps/0.png"] - 1
    )
    queued.clear()

    # ── The import of the archive made before: nothing refused ───────────
    new_id, answer = await _import(api, whole)
    assert answer["files_left_out"] == [
        {
            "kind": "attachment",
            "name": "The harbourmaster's letter",
            "reason": "too_large",
            "size_bytes": sizes[pdf],
        },
        {
            "kind": "map",
            "name": "The coast road",
            "reason": "too_large",
            "size_bytes": sizes["media/maps/0.png"],
        },
    ]
    assert [a.kind for a in await _attachments(db, new_id)] == ["text"]
    assert queued == [] and walks == []
    assert (await _new_rows(db, new_id))["maps"][
        "The coast road"
    ].tiles_status == "none"

    # ── The export made now: left out there, and said in the README ──────
    content, archive, data = await _export(api, world)
    names = archive.namelist()
    assert pdf not in names and "media/maps/0.png" not in names and text in names
    page_out = next(p for p in data["lore_entries"] if p["title"] == page.title)
    assert [
        (a["asset_path"], a.get("left_out"), a.get("left_out_reason"))
        for a in page_out["attachments"]
    ] == [(None, True, "too_large"), (text, None, None)]
    (map_out,) = data["atlas"]["maps"]
    assert (map_out["image_asset_path"], map_out["image_left_out_reason"]) == (
        None,
        "too_large",
    )
    readme = archive.read("README.md").decode()
    assert "larger than this server takes for one file of their kind" in readme
    assert '- A file on the wiki page "The harbourmaster\'s letter" (pdf, ' in readme
    assert '- The picture of the map "The coast road" (' in readme
    assert "would be larger than that" not in readme  # nothing was short of room

    new_id, answer = await _import(api, content)
    assert [(r["kind"], r["reason"]) for r in answer["files_left_out"]] == [
        ("attachment", "too_large"),
        ("map", "too_large"),
    ]


async def test_a_picture_over_the_cap_is_left_out_of_a_schema_18_file(
    api, world, db, media_root, monkeypatch
):
    """And in an older file it refuses the import, as it always did."""
    monkeypatch.setattr(files_service.settings, "media_max_upload_bytes", 5000)
    file = _file()
    file["lore_entries"][0]["image_asset_path"] = "media/lore/p.png"
    entries = {"media/lore/p.png": b"\0" * 6000}
    new_id, answer = await _import(api, _archive(file, **entries))
    assert answer["files_left_out"] == [
        {"kind": "picture", "name": "A page", "reason": "too_large", "size_bytes": 6000}
    ]
    file["schema_version"] = "17"
    response = await _post(api, _archive(file, **entries))
    assert response.status_code == 422
    assert "larger than an import takes" in response.json()["detail"]


async def test_an_entry_that_lies_about_its_size_under_the_cap_still_refuses(
    api, world, db, media_root, queued, monkeypatch
):
    """Left out is for a file that says honestly how large it is."""
    from tests.export.test_archive_zip import _patch

    file = _file()
    file["lore_entries"][0]["attachments"] = [{"asset_path": "media/files/a.txt"}]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("data.json", json.dumps(file))
        zf.writestr("media/files/a.txt", b"x" * 6000)
    monkeypatch.setattr(files_service.settings, "media_max_upload_bytes", 5000)
    response = await _post(api, _patch(buf.getvalue(), "media/files/a.txt", size=10))
    assert response.status_code == 422, response.text
    assert "has an invalid bundled file" in response.json()["detail"]


# ── 3. Pixels are asked of the header before the backend decodes ─────────────


async def test_an_attachment_with_too_many_pixels_is_left_out_and_never_decoded(
    api, world, db, media_root, queued, monkeypatch
):
    """12000×12000 of one flat colour is a few kilobytes, inside every cap
    on size, and decoding it took the backend past its memory mid-import,
    leaving the new campaign's directory behind with no row."""
    assert image_service.PICTURE_MAX_PIXELS == 4080 * 3072
    bomb = _flat_png((12000, 12000))
    assert len(bomb) < 64 * 1024
    file = _file()
    file["lore_entries"][0]["attachments"] = [
        {"asset_path": "media/files/bomb.png"},
        {"asset_path": "media/files/film.gif"},
        {"asset_path": "media/files/ok.txt"},
    ]
    film = _frames((2000, 2000), 4, "GIF")  # 16 MP over its frames
    _never_decoded(monkeypatch)
    new_id, answer = await _import(
        api,
        _archive(
            file,
            **{
                "media/files/bomb.png": bomb,
                "media/files/film.gif": film,
                "media/files/ok.txt": b"fine\n",
            },
        ),
    )
    assert answer["files_left_out"] == [
        {
            "kind": "attachment",
            "name": "A page",
            "reason": "pixels",
            "size_bytes": len(bomb),
        },
        {
            "kind": "attachment",
            "name": "A page",
            "reason": "pixels",
            "size_bytes": len(film),
        },
    ]
    assert [a.kind for a in await _attachments(db, new_id)] == ["text"]


@pytest.mark.parametrize("version", ["17", "18"])
async def test_a_page_picture_with_too_many_pixels_is_left_out_and_never_decoded(
    api, world, db, media_root, monkeypatch, version
):
    """In a file of any version: the picture does the same to the backend
    whatever the file says it is."""
    bomb = _flat_png((12000, 12000))
    file = _file()
    file["schema_version"] = version
    file["lore_entries"][0].update(
        image_asset_path="media/lore/p.png", image_url="/api/campaigns/x/lore/y/image"
    )
    _never_decoded(monkeypatch)
    new_id, answer = await _import(api, _archive(file, **{"media/lore/p.png": bomb}))
    assert answer["files_left_out"] == [
        {
            "kind": "picture",
            "name": "A page",
            "reason": "pixels",
            "size_bytes": len(bomb),
        }
    ]
    (page,) = await _rows(db, LoreEntry, new_id)
    assert page.image_url is None
    assert _files_under(_private(media_root, new_id)) == []


async def test_a_picture_at_the_bound_still_comes(api, world, db, media_root):
    picture = _flat_png((4000, 3000))
    file = _file()
    file["lore_entries"][0]["image_asset_path"] = "media/lore/p.png"
    file["lore_entries"][0]["attachments"] = [{"asset_path": "media/files/a.png"}]
    new_id, answer = await _import(
        api,
        _archive(file, **{"media/lore/p.png": picture, "media/files/a.png": picture}),
    )
    assert answer["files_left_out"] == []
    assert len(_files_under(_private(media_root, new_id))) == 2


# ── 4. A map nobody will check stops saying "cutting" ────────────────────────


async def test_the_hourly_sweep_fails_a_map_whose_check_was_lost(
    api, world, db, media_root, queued, same_task_session
):
    """The import commits, then asks the worker. If the process dies between
    the two, the map says "cutting" for good, with a file waiting that
    nothing will read."""
    new_id, lost, _answer = await _one_map(api, db, _png((40, 40)))
    lost.created_at = datetime.now(timezone.utc) - timedelta(hours=9)
    waiting = files_service.imported_map_path(new_id, lost.id)
    assert waiting.is_file()
    # One still waiting its turn, and one a GM uploaded whose tiles are old.
    _id, fresh, _answer = await _one_map(api, db, _png((40, 40)))
    atlas = Atlas(campaign_id=world.campaign.id, name="An atlas")
    db.add(atlas)
    await db.flush()
    uploaded = Map(
        campaign_id=world.campaign.id,
        atlas_id=atlas.id,
        name="Uploaded",
        tiles_status="cutting",
        image_path=f"campaigns/{world.campaign.id}/maps/y/original.png",
        created_at=datetime.now(timezone.utc) - timedelta(hours=9),
    )
    db.add(uploaded)
    await db.flush()
    picture = files_service.absolute_path(world.campaign.id, uploaded.image_path)
    picture.parent.mkdir(parents=True)
    picture.write_bytes(_png((40, 40)))

    counts = await cleanup_tasks._unstick_lost_tasks_async()
    assert counts.get("map") == 1
    for m in (lost, fresh, uploaded):
        await db.refresh(m)
    assert lost.tiles_status == "failed"
    assert lost.tiles_failure_reason == map_tiles.IMPORTED_CHECK_DIED
    assert not waiting.exists()
    assert fresh.tiles_status == "cutting"
    assert files_service.imported_map_path(_id, fresh.id).is_file()
    assert uploaded.tiles_status == "cutting"


# ── 5. A commit that landed is not undone on disk ────────────────────────────


@pytest.mark.parametrize(
    "landed, kept",
    [(True, True), (False, False), (None, True)],
    ids=["it landed", "it did not", "nobody can say"],
)
async def test_a_commit_that_did_not_return_is_looked_up_before_files_are_removed(
    api, world, db, media_root, queued, discarded, monkeypatch, landed, kept
):
    """The commit was sent and the wait for it raised. If it landed, the
    files are a live campaign's handouts and maps.

    Since #1054 the worker's task makes that commit, and what says whether
    it landed is the job's own row: "done" is written in the import's
    transaction, so a job that reads "working" has no campaign."""
    from sqlalchemy import delete, update

    from app.models.campaign import Campaign
    from app.models.import_job import ImportJob
    from app.tasks import import_jobs as import_tasks

    real = db.commit
    real_end = import_tasks._end_unfinished
    seen = []

    async def lost_reply():
        await real()
        # The commit that follows the job's "done" is the import's.
        job = (await db.execute(select(ImportJob))).scalars().first()
        if job is not None and job.status == "done" and not seen:
            seen.append(job.id)
            if landed is False:
                # It never reached the database: the job is as it was, and
                # there is no campaign.
                made = job.campaign_id
                await db.execute(
                    update(ImportJob)
                    .where(ImportJob.id == job.id)
                    .values(status="working", result=None, campaign_id=None)
                )
                await db.execute(delete(Campaign).where(Campaign.id == made))
            raise ConnectionError("the connection dropped as the commit returned")

    async def end(job_id, words, planned=None):
        if landed is None:
            # The look itself cannot be had: nothing is assumed, nothing removed.
            raise ConnectionError("the database is not answering")
        return await real_end(job_id, words, planned)

    monkeypatch.setattr(db, "commit", lost_reply)
    monkeypatch.setattr(import_tasks, "_end_unfinished", end)
    file = _file()
    file["lore_entries"][0]["attachments"] = [{"asset_path": "media/files/a.txt"}]
    content = _archive(file, **{"media/files/a.txt": b"kept?\n"})
    if landed is None:
        # Nobody could look: the task raised, the job is as the database
        # has it (the hourly sweep comes to one left "working"), and
        # nothing of it was touched.
        response = await api(
            "dana",
            "POST",
            "/api/campaigns/import",
            files={"file": ("export.zip", content, "application/zip")},
        )
        assert response.status_code == 202
    else:
        response = await _post(api, content)
        assert response.status_code == (201 if landed else 500)
    assert bool(discarded) is not kept
    stored = [p for p in _files_under(media_root) if p.suffix == ".txt"]
    assert len(stored) == (1 if kept else 0)


# ── 6 and 7. The picture a map already has is the one it keeps ───────────────


async def test_the_worker_does_not_write_over_a_picture_the_gm_uploaded(
    api, world, db, media_root, queued, worker, monkeypatch
):
    """The check was queued; before its turn came a GM gave the map a
    picture. Theirs stays, and the import's is dropped."""
    new_id, m, _answer = await _one_map(api, db, _png((40, 40), (1, 1, 1)))
    waiting = files_service.imported_map_path(new_id, m.id)
    theirs = _png((64, 48), (200, 10, 10))
    # As it stood when the task was picked up: the map has the GM's picture,
    # and the import's file is still there.
    path, width, height, size = files_service.save_map_image(theirs, new_id, m.id)
    m.image_path, m.width, m.height, m.bytes = path, width, height, size
    await db.flush()
    assert waiting.is_file()
    monkeypatch.setattr(
        files_service, "save_map_image", lambda *a: pytest.fail("written over")
    )

    result = await worker(str(m.id))
    assert result["status"] == "ready"
    await db.refresh(m)
    assert (m.width, m.height) == (64, 48)
    assert files_service.absolute_path(new_id, m.image_path).read_bytes() == theirs
    assert not waiting.exists()


async def test_an_upload_removes_the_imports_waiting_picture(
    api, world, db, media_root, queued, walks, worker, walker
):
    """And the upload is the one the worker checks (#1074): the upload's
    task finds it, and the import's walk finds nothing left of its own."""
    new_id, m, _answer = await _one_map(api, db, _png((40, 40)))
    waiting = files_service.imported_map_path(new_id, m.id)
    assert waiting.is_file()
    await _ok(
        await api(
            "dana",
            "POST",
            f"{_base(new_id)}/maps/{m.id}/image",
            files={"file": ("m.png", _png((64, 48)), "image/png")},
        )
    )
    assert not waiting.exists()
    assert walks == [str(new_id)] and queued == [str(m.id)]
    # The walk has no map to take; the upload's task checks it and cuts.
    walked = await walker(str(new_id))
    assert (walked["status"], walked["maps"]) == ("done", [])
    await db.refresh(m)
    assert m.tiles_status == "cutting" and m.image_path is None
    assert (await worker(str(m.id)))["status"] == "ready"
    assert (await worker(str(m.id)))["status"] == "nothing"
    await db.refresh(m)
    assert (m.width, m.height) == (64, 48)


async def test_a_crash_after_the_picture_was_saved_does_not_report_it_lost(
    api, world, db, media_root, queued, worker
):
    """The picture was saved and committed; the worker died before it
    removed the file it had checked. The next delivery finds that file. The
    map has its picture: only the tiles are left to cut."""
    new_id, m, _answer = await _one_map(api, db, _png((40, 40)))
    waiting = files_service.imported_map_path(new_id, m.id)
    checking = files_service.imported_map_checking_path(new_id, m.id)
    path, width, height, size = files_service.save_map_image(
        waiting.read_bytes(), new_id, m.id
    )
    m.image_path, m.width, m.height, m.bytes = path, width, height, size
    await db.flush()
    waiting.rename(checking)

    result = await worker(str(m.id))
    assert result["status"] == "ready"
    await db.refresh(m)
    assert m.image_path == path and m.tiles_status == "ready"
    assert m.tiles_failure_reason is None and not checking.exists()


# ── 8. No audience is not the table's ────────────────────────────────────────


@pytest.mark.parametrize("how", ["no key", "null"])
async def test_a_row_of_the_map_with_no_audience_is_the_gms(
    api, world, db, media_root, how
):
    """The export writes an audience on every row of the map. A row without
    one was made by hand, and is not shown to the table on its say-so."""
    extra = {} if how == "no key" else {"audience": None}
    file = _file(
        markers=[{**_marker(), **extra}, {**_marker(key="k2", label="There"), **extra}],
        links=[{"from_marker_key": "k", "to_marker_key": "k2", **extra}],
    )
    file["atlas"]["atlases"][0].update(extra)
    file["atlas"]["maps"][0].update(extra)
    new_id, _ = await _import(api, _archive(file))
    new = await _new_rows(db, new_id)
    marker = new["markers"]["Here"]
    (link,) = (
        await db.scalars(select(MapLink).where(MapLink.from_marker_id == marker.id))
    ).all()
    assert {
        new["atlases"]["An atlas"].audience_kind,
        new["maps"]["A map"].audience_kind,
        marker.audience_kind,
        link.audience_kind,
    } == {"gm"}
