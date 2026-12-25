"""A damaged image is refused, not answered with a 500.

``image_service.validate_and_reencode`` is the one pipeline behind a page's
picture, an attachment and a map's image. It used to guard only
``Image.open`` and ``verify()``, which read a file's header and (for a PNG) its
chunk checksums. The pixels are decoded later, when the image is re-encoded,
and that step was outside the ``try``: a JPEG cut short in transit, or a PNG
whose image data is not a valid stream, got past the checks and raised
``OSError`` from ``convert``/``save``, which the route answered with
``500 Internal server error``.

Every other upload test builds its picture with Pillow, so every picture they
send is a sound one. These are the unsound ones: a header that reads and a
body that does not.
"""

from __future__ import annotations

import io
import struct
import uuid
import zlib

import pytest
from PIL import Image

from app.services import files_service, image_service


def _noisy(fmt: str, size=(96, 64)) -> bytes:
    """A sound picture with enough detail that half of it is not all of it."""
    img = Image.new("RGB", size)
    img.putdata(
        [
            ((x * 7) % 256, (y * 11) % 256, (x * y) % 256)
            for y in range(size[1])
            for x in range(size[0])
        ]
    )
    out = io.BytesIO()
    img.save(out, format=fmt)
    return out.getvalue()


def _chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


def _png_with_image_data(idat: bytes) -> bytes:
    """A PNG whose every chunk has a correct checksum (so ``verify()`` passes)
    and whose image data is *idat*, whatever that is."""
    header = struct.pack(">IIBBBBB", 40, 30, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", idat)
        + _chunk(b"IEND", b"")
    )


def _truncated_jpeg() -> bytes:
    data = _noisy("JPEG")
    return data[: len(data) // 2]


DAMAGED = {
    "a JPEG cut short": _truncated_jpeg,
    "a PNG whose image data is not a zlib stream": lambda: _png_with_image_data(
        b"this is not a zlib stream at all, sorry"
    ),
    "a PNG with no image data": lambda: _png_with_image_data(b""),
}


@pytest.mark.parametrize("name", DAMAGED)
def test_a_damaged_image_is_refused_in_words(name):
    with pytest.raises(image_service.ImageError) as refused:
        image_service.validate_and_reencode(
            DAMAGED[name](), max_pixels=image_service.PICTURE_MAX_PIXELS
        )
    # What the person reads. Not Pillow's own wording, and no server path.
    assert "damaged or incomplete" in str(refused.value)


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP", "GIF"])
def test_a_sound_image_still_goes_through(fmt):
    ext, clean = image_service.validate_and_reencode(
        _noisy(fmt), max_pixels=image_service.PICTURE_MAX_PIXELS
    )
    # A WebP comes out as a JPEG or a PNG (#1074).
    assert ext in {".jpg", ".png", ".gif"}
    with Image.open(io.BytesIO(clean)) as img:
        assert img.size == (96, 64)


def test_a_damaged_map_image_is_refused_and_nothing_is_written(tmp_path, monkeypatch):
    monkeypatch.setattr(files_service.settings, "media_root", str(tmp_path))
    with pytest.raises(files_service.AttachmentError):
        files_service.save_map_image(_truncated_jpeg(), uuid.uuid4(), uuid.uuid4())
    assert list(tmp_path.rglob("*")) == []


def test_a_damaged_attachment_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(files_service.settings, "media_root", str(tmp_path))
    with pytest.raises(files_service.AttachmentError):
        files_service.save_attachment(_truncated_jpeg(), uuid.uuid4())


@pytest.mark.parametrize(
    "read, error",
    [
        (files_service._pdf_page_count, files_service.AttachmentError),
        (
            lambda data: image_service.validate_and_reencode(
                data, max_pixels=image_service.PICTURE_MAX_PIXELS
            ),
            image_service.ImageError,
        ),
    ],
)
def test_the_refusal_does_not_quote_the_library(read, error):
    with pytest.raises(error) as refused:
        # Enough of a PNG to be told apart as one, and no more.
        read(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00")

    assert str(refused.value).startswith("Wayside Table couldn't read this")
    assert "Error" not in str(refused.value)
