"""An import takes the pictures an upload takes (#1096).

An upload of a JPEG over the picture bound is no longer refused: it is
decoded smaller and stored at that size. An import asks the upload's own
header check of each picture before it restores it
(``files_service.check_imported_image``), and leaves out and lists (reason
``pixels``) the ones that check refuses. So a JPEG the upload would make
smaller must come over, made smaller, and not be listed; and only what an
upload would refuse is left out.
"""

from __future__ import annotations

import io

from PIL import Image

from app.models.lore_entry import LoreEntry
from app.services import files_service, image_service
from tests.export.test_export_bin import _rows
from tests.export.test_export_files_bounds import (
    _archive,
    _attachments,
    _flat_png,
)
from tests.export.test_export_files_maps import (
    _file,
    _files_under,
    _import,
    _private,
)
from tests.wiki.test_shrink_large_pictures import _declares, _jpeg, _no_metadata

PICTURE = image_service.PICTURE_MAX_PIXELS


async def test_a_jpeg_over_the_bound_comes_over_smaller_and_is_not_listed(
    api, world, db, media_root
):
    """A 24 MP photograph as a page's picture and as a file on the page:
    both were left out and listed. Now both are restored at half size,
    upright, with no metadata."""
    photo = _jpeg((5712, 4284), orientation=6, comment=b"where it was taken")
    assert 5712 * 4284 > PICTURE
    file = _file()
    file["lore_entries"][0].update(
        image_asset_path="media/lore/p.jpg", image_url="/api/campaigns/x/lore/y/image"
    )
    file["lore_entries"][0]["attachments"] = [{"asset_path": "media/files/a.jpg"}]

    new_id, answer = await _import(
        api, _archive(file, **{"media/lore/p.jpg": photo, "media/files/a.jpg": photo})
    )

    assert answer["files_left_out"] == []
    (page,) = await _rows(db, LoreEntry, new_id)
    assert page.image_url and "/image?v=" in page.image_url
    (attachment,) = await _attachments(db, new_id)
    assert attachment.kind == "image"
    stored = _files_under(_private(media_root, new_id))
    assert len(stored) == 2
    for path in stored:
        with Image.open(path) as img:
            assert img.size == (2142, 2856)
            assert img.size[0] * img.size[1] <= PICTURE
        _no_metadata(path.read_bytes())
    # What the row says the file is, is the file that was stored.
    assert (
        attachment.bytes
        == files_service.absolute_path(new_id, attachment.path).stat().st_size
    )


async def test_what_an_upload_would_refuse_is_left_out_and_listed(
    api, world, db, media_root, monkeypatch
):
    """A PNG over the bound cannot be decoded smaller, and a progressive JPEG
    past its ceiling does not fit even at half size. Neither is decoded."""
    png = _flat_png((5712, 4284))
    progressive = _declares(_jpeg((40, 30), progressive=True), 3456, 2591)
    past_the_ceiling = _declares(_jpeg((40, 30)), 12000, 9001)
    monkeypatch.setattr(
        image_service,
        "_reencode",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("decoded")),
    )
    file = _file()
    file["lore_entries"][0].update(
        image_asset_path="media/lore/p.png", image_url="/api/campaigns/x/lore/y/image"
    )
    file["lore_entries"][0]["attachments"] = [
        {"asset_path": "media/files/a.jpg"},
        {"asset_path": "media/files/b.jpg"},
        {"asset_path": "media/files/ok.txt"},
    ]

    new_id, answer = await _import(
        api,
        _archive(
            file,
            **{
                "media/lore/p.png": png,
                "media/files/a.jpg": progressive,
                "media/files/b.jpg": past_the_ceiling,
                "media/files/ok.txt": b"fine\n",
            },
        ),
    )

    assert answer["files_left_out"] == [
        {
            "kind": "picture",
            "name": "A page",
            "reason": "pixels",
            "size_bytes": len(png),
        },
        {
            "kind": "attachment",
            "name": "A page",
            "reason": "pixels",
            "size_bytes": len(progressive),
        },
        {
            "kind": "attachment",
            "name": "A page",
            "reason": "pixels",
            "size_bytes": len(past_the_ceiling),
        },
    ]
    (page,) = await _rows(db, LoreEntry, new_id)
    assert page.image_url is None
    assert [a.kind for a in await _attachments(db, new_id)] == ["text"]


async def test_the_size_cap_on_one_file_is_asked_before_the_pixels(
    api, world, db, media_root, monkeypatch
):
    """A picture an upload would make smaller is still held to the bytes one
    file may have: the entry is read within the cap before its header is."""
    asked: list[int] = []
    real = files_service.check_imported_image
    monkeypatch.setattr(
        files_service,
        "check_imported_image",
        lambda data: asked.append(len(data)) or real(data),
    )
    photo = _jpeg((640, 480), quality=95)
    monkeypatch.setattr(image_service, "PICTURE_MAX_PIXELS", 320 * 240)
    monkeypatch.setattr(
        files_service.settings, "media_max_upload_bytes", len(photo) - 1
    )
    file = _file()
    file["lore_entries"][0]["attachments"] = [{"asset_path": "media/files/a.jpg"}]
    _id, answer = await _import(api, _archive(file, **{"media/files/a.jpg": photo}))
    # Over the cap for one file: left out for its size, and never read as a
    # picture at all.
    assert asked == []
    assert [row["reason"] for row in answer["files_left_out"]] == ["too_large"]

    # Inside the cap it comes over, smaller.
    monkeypatch.setattr(files_service.settings, "media_max_upload_bytes", len(photo))
    new_id, answer = await _import(api, _archive(file, **{"media/files/a.jpg": photo}))
    assert asked == [len(photo)]
    assert answer["files_left_out"] == []
    (stored,) = _files_under(_private(media_root, new_id))
    with Image.open(io.BytesIO(stored.read_bytes())) as img:
        assert img.size == (320, 240)
