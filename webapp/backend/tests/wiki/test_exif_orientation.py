"""A picture is stored the way up its EXIF says it is (#1079).

A phone stores a portrait photograph as landscape pixels and a tag that says
which way to turn them: EXIF ``Orientation``. Every viewer honours the tag.
The check every upload and import goes through re-encodes the picture and
strips its metadata, and until #1079 it stripped the tag without making the
turn, so such a photograph was stored on its side: as a page's picture, as an
attachment, as a map.

Now the turn is made in the pixels first. These hold in place: that each of
the eight orientations comes out upright with no EXIF; that a picture with no
tag, or one that says "upright", is exactly what it was; that the tag is read
by hand, from the header, and a tag that makes no sense is no tag; that the
turn never holds two copies of the picture; and that what is stored and told
about a picture's size is its size upright.
"""

from __future__ import annotations

import io
import struct
import time
import uuid
import zipfile
import zlib
from contextlib import asynccontextmanager

import pytest
from PIL import Image, ImageOps

from app.models.map import Atlas, Map
from app.services import archive_zip, files_archive, files_service, image_service
from app.tasks import map_tiles

PICTURE = image_service.PICTURE_MAX_PIXELS
T = Image.Transpose

#: What a viewer does for each orientation, written out here and not read
#: from the code under test.
TURN = {
    2: T.FLIP_LEFT_RIGHT,
    3: T.ROTATE_180,
    4: T.FLIP_TOP_BOTTOM,
    5: T.TRANSPOSE,
    6: T.ROTATE_270,
    7: T.TRANSVERSE,
    8: T.ROTATE_90,
}
#: And what undoes it: how a camera held that way stores the upright scene.
UNTURN = {**TURN, 6: T.ROTATE_90, 8: T.ROTATE_270}
ALL = [1, 2, 3, 4, 5, 6, 7, 8]


# ── Builders ─────────────────────────────────────────────────────────────────


def _exif(orientation, kind="H", type_code=3, count=1, order="<") -> bytes:
    """A raw EXIF block of one entry: ``Orientation``, as given. *type_code*
    3 is SHORT, which the standard says it is."""
    value = struct.pack(order + kind, orientation).ljust(4, b"\x00")[:4]
    return (
        (b"II*\x00" if order == "<" else b"MM\x00*")
        + struct.pack(order + "L", 8)
        + struct.pack(order + "H", 1)
        + struct.pack(order + "HHL", 0x0112, type_code, count)
        + value
        + struct.pack(order + "L", 0)
    )


def _upright(mode="RGB") -> Image.Image:
    """A 48×32 picture of six flat blocks, no two the same colour, so that no
    turn or mirror of it looks like another. Blocks of sixteen, so that a
    JPEG keeps them nearly exactly."""
    colours = [
        (220, 30, 30),
        (30, 200, 40),
        (30, 60, 220),
        (230, 220, 40),
        (200, 40, 210),
        (40, 210, 220),
    ]
    img = Image.new("RGB", (48, 32))
    for n, colour in enumerate(colours):
        x, y = (n % 3) * 16, (n // 3) * 16
        img.paste(colour, (x, y, x + 16, y + 16))
    if mode == "RGBA":
        # One block half clear: a WebP that is opaque throughout is opened
        # as RGB.
        img.putalpha(255)
        img.paste((220, 30, 30, 120), (0, 0, 16, 16))
        return img
    return img if mode == "RGB" else img.convert(mode)


def _as_stored(upright: Image.Image, orientation: int) -> Image.Image:
    """The pixels a camera writes for *upright* when it tags them
    *orientation*."""
    if orientation == 1:
        return upright
    return upright.transpose(UNTURN[orientation])


def _file(img: Image.Image, fmt: str, exif: bytes | None = None, **kw) -> bytes:
    out = io.BytesIO()
    if exif is not None:
        # A JPEG's EXIF segment begins with its name, and Pillow writes what
        # it is given.
        named = exif.startswith(b"Exif\x00\x00")
        kw["exif"] = b"Exif\x00\x00" + exif if fmt == "JPEG" and not named else exif
    img.save(out, format=fmt, **kw)
    return out.getvalue()


def _tagged(orientation: int, fmt="JPEG", mode="RGB", **kw) -> bytes:
    return _file(_as_stored(_upright(mode), orientation), fmt, _exif(orientation), **kw)


def _check(data: bytes, bound: int = PICTURE) -> tuple[str, Image.Image, bytes]:
    ext, clean = image_service.validate_and_reencode(data, max_pixels=bound)
    img = Image.open(io.BytesIO(clean))
    img.load()
    return ext, img, clean


def _no_exif(img: Image.Image) -> None:
    assert "exif" not in img.info and not img.getexif(), "EXIF survived"
    assert "xmp" not in img.info and "icc_profile" not in img.info


def _close(got: Image.Image, want: Image.Image, within: int = 16) -> None:
    """*got* is *want* to within what two lossy encodes do to flat blocks:
    the middle of each of the six blocks is the colour it should be. A wrong
    turn or a mirror puts another block's colour there, a hundred or more
    away."""
    assert got.size == want.size
    got, want = got.convert("RGB"), want.convert("RGB")
    # Three blocks by two, or two by three for one that lies on its side.
    columns, rows = (3, 2) if got.width > got.height else (2, 3)
    for column in range(columns):
        for row in range(rows):
            at = (
                int((column + 0.5) * got.width / columns),
                int((row + 0.5) * got.height / rows),
            )
            off = max(abs(a - b) for a, b in zip(got.getpixel(at), want.getpixel(at)))
            assert off <= within, (at, got.getpixel(at), want.getpixel(at))


def _noise(mode: str, size=(37, 23)) -> Image.Image:
    """A picture with no two rows or columns alike, in any mode, of a size
    that no strip divides evenly."""
    per = {"1": None, "L": 1, "P": 1, "LA": 2, "RGB": 3, "RGBA": 4, "I;16": 2}[mode]
    if per is None:
        count = ((size[0] + 7) // 8) * size[1]
    else:
        count = size[0] * size[1] * per
    img = Image.frombytes(
        mode, size, bytes((n * 37 + n // 7 * 11 + 5) % 256 for n in range(count))
    )
    if mode == "P":
        img.putpalette(bytes((n * 53 + 17) % 256 for n in range(768)))
        img.info["transparency"] = bytes((n * 29) % 256 for n in range(256))
    return img


def _same(a: Image.Image, b: Image.Image) -> None:
    assert (a.mode, a.size) == (b.mode, b.size)
    if a.mode == "P":
        a, b = a.convert("RGBA"), b.convert("RGBA")
    assert a.tobytes() == b.tobytes()


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


def _declares(width: int, height: int, exif: bytes) -> bytes:
    """A PNG of a few dozen bytes whose header says *width* × *height* and
    which carries *exif*. It has one row of image data: anything that decodes
    it fails."""
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"eXIf", exif)
        + _png_chunk(b"IDAT", zlib.compress(b"\x00" * 4))
        + _png_chunk(b"IEND", b"")
    )


@pytest.fixture
def small_strips(monkeypatch):
    """Turn a picture a few rows at a time, and keep the strips on disk, as
    a photograph is: a test picture is otherwise one strip, in memory."""
    monkeypatch.setattr(image_service, "_UPRIGHT_STRIP_BYTES", 256)


# ── The fault ────────────────────────────────────────────────────────────────


def test_a_photograph_tagged_to_be_turned_is_stored_turned():
    """The reproduction. Pixels of 400×300 and ``Orientation`` 6 is a
    portrait photograph, 300 wide and 400 high, to everything that shows it.
    It was stored as 400×300 with the tag stripped: on its side."""
    photo = _file(Image.new("RGB", (400, 300), (90, 120, 60)), "JPEG", _exif(6))
    with Image.open(io.BytesIO(photo)) as before:
        assert before.size == (400, 300)
        assert ImageOps.exif_transpose(before).size == (300, 400)

    ext, stored, _ = _check(photo)

    assert ext == ".jpg"
    assert stored.size == (300, 400)
    _no_exif(stored)


# ── Each of the eight ────────────────────────────────────────────────────────


@pytest.mark.parametrize("orientation", ALL)
def test_the_builder_makes_what_a_viewer_turns_upright(orientation):
    """The test's own pictures, held against Pillow's reading of the tag."""
    with Image.open(io.BytesIO(_tagged(orientation, "PNG"))) as img:
        _same(ImageOps.exif_transpose(img), _upright())


@pytest.mark.parametrize("orientation", ALL)
def test_a_jpeg_of_each_orientation_comes_out_upright(orientation, small_strips):
    ext, stored, _ = _check(_tagged(orientation, quality=95))
    assert ext == ".jpg"
    assert stored.size == (48, 32)
    _close(stored, _upright())
    _no_exif(stored)


@pytest.mark.parametrize("orientation", ALL)
def test_a_png_of_each_orientation_comes_out_upright_exactly(orientation, small_strips):
    ext, stored, _ = _check(_tagged(orientation, "PNG"))
    assert ext == ".png"
    _same(stored, _upright())
    _no_exif(stored)


@pytest.mark.parametrize("orientation", ALL)
@pytest.mark.parametrize(
    ("kw", "mode", "ext", "exact"),
    [
        (dict(quality=95), "RGB", ".jpg", False),
        (dict(lossless=True), "RGB", ".png", True),
        (dict(lossless=True), "RGBA", ".png", True),
    ],
)
def test_a_webp_of_each_orientation_comes_out_upright(
    orientation, kw, mode, ext, exact, small_strips
):
    got, stored, _ = _check(_tagged(orientation, "WEBP", mode, **kw))
    assert got == ext
    want = _upright(mode)
    if exact:
        _same(stored, want)
    else:
        _close(stored, want)
    _no_exif(stored)


@pytest.mark.parametrize("orientation", [2, 3, 4, 5, 6, 7, 8])
@pytest.mark.parametrize("mode", ["1", "L", "LA", "P", "RGB", "RGBA", "I;16"])
def test_every_kind_of_png_is_turned_exactly_and_keeps_what_it_renders_with(
    orientation, mode, small_strips
):
    """Every mode a PNG opens in, in strips that do not divide it evenly, and
    kept on disk between. A palette, and the transparency of its entries, go
    with the picture."""
    original = _noise(mode)
    ext, stored, _ = _check(_file(original, "PNG", _exif(orientation)))
    assert ext == ".png"
    _same(stored, original.transpose(TURN[orientation]))
    if mode == "P":
        assert stored.info["transparency"] == original.info["transparency"]
    _no_exif(stored)


def test_a_grey_jpeg_and_a_cmyk_one_are_turned_too():
    ext, stored, _ = _check(_tagged(8, mode="L", quality=95))
    assert (stored.mode, stored.size) == ("L", (48, 32))
    _close(stored, _upright("L"))

    # A CMYK one comes out as RGB, as it did, and the way up the same
    # picture comes out when it was stored upright.
    cmyk = _upright().convert("CMYK")
    _, plain, _ = _check(_file(cmyk, "JPEG", quality=95))
    _, stored, _ = _check(_file(_as_stored(cmyk, 6), "JPEG", _exif(6), quality=95))
    assert (stored.mode, stored.size) == ("RGB", (48, 32))
    _close(stored, plain)


def test_big_endian_exif_is_read_as_well():
    photo = _file(_as_stored(_upright(), 6), "PNG", _exif(6, order=">"))
    _same(_check(photo)[1], _upright())


def test_a_phones_hdr_photograph_is_turned_and_only_its_first_picture_kept():
    """A JPEG with a gain map packed behind it (an MPO), tagged as a phone
    held upright tags it."""
    out = io.BytesIO()
    _as_stored(_upright(), 6).save(
        out,
        format="MPO",
        save_all=True,
        append_images=[Image.new("RGB", (16, 24))],
        exif=b"Exif\x00\x00" + _exif(6),
        quality=95,
    )
    photo = out.getvalue()
    with Image.open(io.BytesIO(photo)) as img:
        assert (img.format, img.n_frames, img.size) == ("MPO", 2, (32, 48))
    assert image_service.check_pixels(io.BytesIO(photo), PICTURE) == (48, 32, 1)
    ext, stored, _ = _check(photo)
    assert ext == ".jpg" and getattr(stored, "n_frames", 1) == 1
    _close(stored, _upright())
    _no_exif(stored)


def test_an_animated_png_keeps_its_first_frame_and_that_is_turned():
    """An animated PNG is stored as its first frame, as it was; the frame is
    turned."""
    out = io.BytesIO()
    _as_stored(_upright(), 8).save(
        out,
        format="PNG",
        save_all=True,
        append_images=[Image.new("RGB", (32, 48), (1, 2, 3))],
        exif=_exif(8),
    )
    with Image.open(io.BytesIO(out.getvalue())) as img:
        assert img.n_frames == 2
    ext, stored, _ = _check(out.getvalue())
    assert ext == ".png" and getattr(stored, "n_frames", 1) == 1
    _same(stored, _upright())
    _no_exif(stored)


def test_a_png_whose_exif_follows_its_image_data_is_turned():
    """Pillow reads a trailing chunk when the picture is loaded, and the
    orientation is asked for after that."""
    plain = _file(_as_stored(_upright(), 6), "PNG")
    end = plain.rindex(b"IEND") - 4
    late = plain[:end] + _png_chunk(b"eXIf", _exif(6)) + plain[end:]
    with Image.open(io.BytesIO(late)) as img:
        assert "exif" not in img.info
    _same(_check(late)[1], _upright())


# ── A picture with nothing to turn is what it was ────────────────────────────


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_an_untagged_picture_and_one_tagged_upright_are_untouched(fmt, monkeypatch):
    """Byte for byte what the check gave before #1079: the picture as Pillow
    loads it, saved once. And nothing is cropped, turned or made anew on the
    way: no second copy, no cost."""
    upright = _upright()
    untagged = _file(upright, fmt)
    tagged = _file(upright, fmt, _exif(1))

    with Image.open(io.BytesIO(untagged)) as img:
        img.load()
        for key in image_service._STRIP_INFO:
            img.info.pop(key, None)
        was = io.BytesIO()
        if fmt == "PNG":
            img.save(was, format="PNG")
        else:
            img.save(was, format="JPEG", quality=90, exif=b"")

    def never(*a, **k):
        pytest.fail("an upright picture was copied")

    for name in ("transpose", "crop", "paste", "_copy"):
        monkeypatch.setattr(Image.Image, name, never)
    monkeypatch.setattr(image_service.tempfile, "SpooledTemporaryFile", never)

    for data in (untagged, tagged):
        _ext, clean = image_service.validate_and_reencode(data, max_pixels=PICTURE)
        assert clean == was.getvalue()


def test_upright_is_handed_back_as_it_came():
    img = _upright()
    assert image_service._upright(img, 1) is img


# ── A tag that makes no sense is no tag ──────────────────────────────────────


def _raw_ifd(entries: int, claimed: int | None = None) -> bytes:
    """An EXIF block whose directory has *entries* entries (or says it has
    *claimed*), none of them an orientation."""
    body = b"".join(struct.pack("<HHLL", 0x9000 + n, 1, 4, 0) for n in range(entries))
    count = entries if claimed is None else claimed
    return b"II*\x00" + struct.pack("<LH", 8, count) + body + struct.pack("<L", 0)


NONSENSE = {
    "zero": _exif(0),
    "nine": _exif(9),
    "65535": _exif(65535),
    "a long of 70000": _exif(70000, kind="L", type_code=4),
    "text": _exif(ord("6"), kind="B", type_code=2),
    "a rational": _exif(6, type_code=5),
    "two of them": _exif(6, count=2),
    "four thousand million of them": _exif(6, count=0xFFFFFFFF),
    "an unknown type": _exif(6, type_code=999),
    "empty": b"",
    "cut short": _exif(6)[:13],
    "only the mark": b"II*\x00",
    "not tiff": b"\x00" * 64,
    "a directory past the end": b"II*\x00" + struct.pack("<L", 4_000_000_000),
    "a directory at the last byte": b"MM\x00*" + struct.pack(">L", 9) + b"\x00\x00",
    "a count of 65535 and nothing there": _raw_ifd(0, claimed=65535),
    "the tag past the entries that are read": (
        _raw_ifd(image_service._EXIF_MAX_ENTRIES, claimed=600)[:-4]
        + struct.pack("<HHLHH", 0x0112, 3, 1, 6, 0)
        + b"\x00" * 1200
    ),
}


@pytest.mark.parametrize("name", NONSENSE)
def test_a_tag_that_makes_no_sense_is_read_as_upright(name):
    assert image_service.exif_orientation(NONSENSE[name]) == 1
    assert image_service.exif_orientation(b"Exif\x00\x00" + NONSENSE[name]) == 1


@pytest.mark.parametrize("value", [None, 6, "6", [6], {"Orientation": 6}, object()])
def test_exif_that_is_not_bytes_is_read_as_upright(value):
    assert image_service.exif_orientation(value) == 1


@pytest.mark.parametrize("orientation", ALL)
def test_a_plain_tag_is_read(orientation):
    for order in "<>":
        block = _exif(orientation, order=order)
        assert image_service.exif_orientation(block) == orientation
        assert image_service.exif_orientation(b"Exif\x00\x00" + block) == orientation
    # A BYTE or a LONG of one number, which some writers use.
    assert image_service.exif_orientation(_exif(orientation, "B", 1)) == orientation
    assert image_service.exif_orientation(_exif(orientation, "L", 4)) == orientation


@pytest.mark.parametrize("orientation", ALL)
def test_the_reader_agrees_with_pillows_on_what_pillow_writes(orientation):
    ex = Image.Exif()
    ex[0x010F] = "A maker"
    ex[0x0110] = "A model"
    ex[0x0112] = orientation
    ex[0x0131] = "Software"
    for fmt in ("JPEG", "PNG", "WEBP"):
        data = _file(_upright(), fmt, ex.tobytes())
        with Image.open(io.BytesIO(data)) as img:
            assert img.getexif()[0x0112] == orientation
        # The reader agrees with Pillow, and the gateway carries the value it
        # read while stripping onto the opened image (#1087).
        with image_service._open_sanitised(data) as opened:
            assert image_service._orientation(opened) == orientation


@pytest.mark.parametrize("name", [n for n in NONSENSE if NONSENSE[n]])
@pytest.mark.parametrize("fmt", ["PNG", "WEBP"])
def test_a_picture_with_such_a_tag_is_taken_as_it_lies(name, fmt):
    """Not refused, and not a 500: stored the way its pixels are, with the
    tag gone like the rest."""
    lying = _as_stored(_upright(), 6)
    kw = dict(lossless=True) if fmt == "WEBP" else {}
    ext, stored, _ = _check(_file(lying, fmt, NONSENSE[name], **kw))
    _same(stored, lying)
    _no_exif(stored)


@pytest.mark.parametrize("name", [n for n in NONSENSE if NONSENSE[n]])
def test_a_jpeg_with_such_a_tag_is_taken_as_it_lies(name):
    """A JPEG's EXIF is read by Pillow too, when it opens the file (for the
    picture's resolution). Whatever it makes of the block, the picture is
    taken."""
    lying = _as_stored(_upright(), 6)
    ext, stored, _ = _check(_file(lying, "JPEG", NONSENSE[name], quality=95))
    assert ext == ".jpg"
    _close(stored, lying)
    _no_exif(stored)


def _hostile_exif(orientation=6, entries=5000, each=6 * 1024 * 1024) -> bytes:
    """A directory whose first entry is a real orientation and whose other
    five thousand each say they have the same six megabytes of data. A
    parser that reads each entry's data reads thirty gigabytes."""
    at = 8 + 2 + 12 * entries + 4
    body = struct.pack("<HHLHH", 0x0112, 3, 1, orientation, 0)
    body += b"".join(
        struct.pack("<HHLL", 0x9000 + n, 1, each, at) for n in range(1, entries)
    )
    return (
        b"II*\x00"
        + struct.pack("<LH", 8, entries)
        + body
        + struct.pack("<L", 0)
        + b"\x00" * each
    )


@pytest.mark.parametrize("fmt", ["PNG", "WEBP"])
def test_a_huge_exif_block_costs_nothing_and_pillows_parser_is_never_asked(
    fmt, monkeypatch
):
    """``Image.getexif`` reads the data of every entry in the directory:
    this file ended a 512 MB container when it was asked. The orientation is
    read from the directory's own entries, and nothing they point to."""
    block = _hostile_exif()
    kw = dict(lossless=True) if fmt == "WEBP" else {}
    photo = _file(_as_stored(_upright(), 6), fmt, block, **kw)
    assert len(photo) > 6 * 1024 * 1024

    def never(*a, **k):
        pytest.fail("Pillow's EXIF parser was asked")

    monkeypatch.setattr(Image.Exif, "load", never)
    monkeypatch.setattr(Image.Image, "getexif", never)

    start = time.monotonic()
    assert image_service.exif_orientation(block) == 6
    ext, clean = image_service.validate_and_reencode(photo, max_pixels=PICTURE)
    took = time.monotonic() - start

    monkeypatch.undo()
    with Image.open(io.BytesIO(clean)) as stored:
        _same(stored.copy(), _upright())
        _no_exif(stored)
    assert len(clean) < 2000
    assert took < 5, "seconds; it is a few hundredths"


def test_a_large_honest_exif_block_in_a_jpeg_is_no_trouble():
    """As much EXIF as one JPEG segment holds: a maker's note, a thumbnail."""
    ex = Image.Exif()
    ex[0x0112] = 6
    ex[0x927C] = b"\x07" * 60_000
    photo = _file(_as_stored(_upright(), 6), "JPEG", ex.tobytes(), quality=95)
    ext, stored, _ = _check(photo)
    _close(stored, _upright())
    _no_exif(stored)


def test_the_orientation_is_read_from_the_header_with_nothing_decoded():
    """A file that is a header and no picture: anything that decoded it
    would fail."""
    assert image_service.check_pixels(
        io.BytesIO(_declares(4032, 3024, _exif(6))), PICTURE
    ) == (3024, 4032, 1)
    assert image_service.read_header(io.BytesIO(_declares(4032, 3024, _exif(3))))[
        :2
    ] == (4032, 3024)


# ── Memory: one copy of the picture, never two ───────────────────────────────


@pytest.mark.parametrize("orientation", [2, 3, 4, 5, 6, 7, 8])
def test_the_turn_never_holds_two_copies_of_the_picture(
    orientation, small_strips, monkeypatch
):
    """``transpose`` builds the turned picture beside the original, and at
    the picture bound that is 50 MB more than a warm backend has. So the
    picture is turned a strip at a time, and the original is let go before
    the turned picture is made. Measured in ``docs/OPERATIONS.md``."""
    original = _noise("RGB", (64, 40))
    area = 64 * 40
    turned_sizes: list[int] = []
    real_transpose = Image.Image.transpose
    monkeypatch.setattr(
        Image.Image,
        "transpose",
        lambda self, m: turned_sizes.append(self.width * self.height)
        or real_transpose(self, m),
    )
    order: list[str] = []
    real_close, real_new = Image.Image.close, Image.new

    def close(self):
        if self.width * self.height == area:
            order.append("original let go")
        real_close(self)

    def new(mode, size, *a, **k):
        if size[0] * size[1] == area:
            order.append("turned picture made")
        return real_new(mode, size, *a, **k)

    monkeypatch.setattr(Image.Image, "close", close)
    monkeypatch.setattr(Image, "new", new)

    source = Image.open(io.BytesIO(_file(original, "PNG")))
    source.load()
    out = image_service._upright(source, orientation)

    monkeypatch.undo()
    _same(out, original.transpose(TURN[orientation]))
    assert turned_sizes and max(turned_sizes) <= area // 8
    assert order == ["original let go", "turned picture made"]
    # Let go for whoever else holds it, not only for the function.
    with pytest.raises(ValueError):
        source.getpixel((0, 0))


def test_no_way_of_turning_that_holds_two_copies_is_used():
    """``ImageOps.exif_transpose``, with ``in_place`` or without, and a whole
    ``transpose`` or ``rotate``, each hold the picture twice (measured: +96 MB
    for a picture at the bound, against +58)."""
    import inspect

    source = inspect.getsource(image_service)
    assert "exif_transpose(" not in source
    assert ".rotate(" not in source
    assert source.count(".transpose(") == 1  # a strip's, in ``_upright``
    assert ".getexif(" not in source


# ── What is told and stored about its size ───────────────────────────────────


def test_a_12_megapixel_photograph_held_upright_is_within_the_bound():
    """The commonest upload there is: 4032×3024 with ``Orientation`` 6. It
    costs what any picture of its pixels costs, so it counts once."""
    header = io.BytesIO(_declares(4032, 3024, _exif(6)))
    assert image_service.check_pixels(header, PICTURE) == (3024, 4032, 1)

    photo = _file(Image.new("RGB", (4032, 3024), (90, 120, 60)), "JPEG", _exif(6))
    assert image_service.check_pixels(io.BytesIO(photo), PICTURE) == (3024, 4032, 1)
    ext, stored, _ = _check(photo)
    assert (ext, stored.size) == (".jpg", (3024, 4032))
    _no_exif(stored)


@pytest.mark.parametrize("orientation", ALL)
def test_the_header_tells_the_size_the_picture_will_have(orientation):
    want = (300, 400) if orientation >= 5 else (400, 300)
    for fmt in ("JPEG", "PNG", "WEBP"):
        photo = _file(Image.new("RGB", (400, 300)), fmt, _exif(orientation))
        assert image_service.read_header(io.BytesIO(photo))[:2] == want
        assert files_service.header_pixels(io.BytesIO(photo))[:2] == want


def test_a_refusal_tells_the_size_the_picture_would_have():
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.check_pixels(io.BytesIO(_declares(4080, 3073, _exif(6))), PICTURE)
    assert str(refused.value) == (
        "This picture is 3073 × 4080 pixels, 12.54 million pixels in all. "
        "The largest picture taken here is 12.53 million pixels. "
        # A PNG: since #1096 the sentence says a JPEG may be larger.
        "A JPEG of the same picture may be larger, up to 108 million pixels: "
        "it is made smaller as it is stored."
    )
    # The longest side is the longest side, whichever way up.
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.check_pixels(io.BytesIO(_declares(20000, 300, _exif(8))), PICTURE)
    assert str(refused.value) == (
        "This picture is 300 × 20000 pixels. "
        "The longest side taken here is 16,384 pixels."
    )


def test_a_maps_header_tells_its_size_upright(tmp_path):
    path = tmp_path / "map"
    path.write_bytes(_declares(8192, 6144, _exif(6)))
    assert files_service.map_picture_size(path) == (6144, 8192)


# ── Every way in ─────────────────────────────────────────────────────────────


def test_each_way_in_stores_the_picture_upright(tmp_path, monkeypatch):
    """A page's picture, uploaded or imported; an attachment, uploaded or
    imported; and a map. All of them go through the one check."""
    monkeypatch.setattr(files_service.settings, "media_root", str(tmp_path))
    photo = _tagged(6, quality=95)
    cid = uuid.uuid4()

    def stored_under(directory) -> Image.Image:
        (path,) = [p for p in directory.rglob("*") if p.is_file()]
        img = Image.open(path)
        img.load()
        path.unlink()
        return img

    for save in (
        image_service.save_uploaded_image,
        image_service.restore_exported_image,
    ):
        save(photo, cid, uuid.uuid4())
        stored = stored_under(tmp_path)
        _close(stored, _upright())
        _no_exif(stored)

    kind, _path, _size, _pages = files_service.save_attachment(photo, cid)
    stored = stored_under(tmp_path)
    assert kind == "image"
    _close(stored, _upright())
    _no_exif(stored)

    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as z:
        z.writestr("files/photo.jpg", photo)
    packed.seek(0)
    archive = archive_zip.Archive(packed, 10 * 1024 * 1024)
    kind, _path, _size, _pages = files_archive.restore_attachment(
        archive, "files/photo.jpg", cid
    )
    stored = stored_under(tmp_path)
    assert kind == "image"
    _close(stored, _upright())
    _no_exif(stored)

    _path, width, height, _size = files_service.save_map_image(photo, cid, uuid.uuid4())
    stored = stored_under(tmp_path)
    assert (width, height) == stored.size == (48, 32)
    _close(stored, _upright())
    _no_exif(stored)


def _base(world) -> str:
    return f"/api/campaigns/{world.campaign.id}"


def _stored(media_root) -> list:
    return sorted(p for p in media_root.rglob("*") if p.is_file())


@pytest.mark.parametrize("route", ["image", "attachments"])
async def test_a_turned_photograph_uploaded_to_a_page_is_stored_upright(
    api, world, media_root, monkeypatch, route
):
    monkeypatch.setattr(files_service.settings, "media_root", str(media_root))
    response = await api(
        "dana",
        "POST",
        f"{_base(world)}/lore/{world.article.id}/{route}",
        files={"file": ("p.jpg", _tagged(6, quality=95), "image/jpeg")},
    )
    assert response.status_code in (200, 201), response.text
    (stored,) = _stored(media_root)
    with Image.open(stored) as img:
        _close(img, _upright())
        _no_exif(img)


@pytest.fixture
def worker(db, monkeypatch):
    """Run the worker's check of a map's picture in the test's own session,
    with nothing sent to a broker."""

    @asynccontextmanager
    async def _session():
        yield db

    monkeypatch.setattr(map_tiles, "task_session", _session)
    monkeypatch.setattr(map_tiles.restore_imported_map, "delay", lambda *a: None)
    monkeypatch.setattr(map_tiles.cut_map_tiles, "delay", lambda *a: None)
    return map_tiles._restore_imported_map_async


async def test_a_map_uploaded_on_its_side_is_stored_and_measured_upright(
    api, world, db, media_root, monkeypatch, worker
):
    """The width and height a map's row keeps, and its page is given, are
    what markers are placed by. They are the stored picture's, which is
    upright: 600 wide and 300 high here, from pixels of 300×600."""
    monkeypatch.setattr(files_service.settings, "media_root", str(media_root))
    upright = _upright().resize((600, 300), Image.NEAREST)
    photo = _file(_as_stored(upright, 6), "JPEG", _exif(6), quality=95)
    with Image.open(io.BytesIO(photo)) as img:
        assert img.size == (300, 600)

    atlas = Atlas(campaign_id=world.campaign.id, name="The Amber Coast")
    db.add(atlas)
    await db.flush()
    m = Map(campaign_id=world.campaign.id, atlas_id=atlas.id, name="The coast road")
    db.add(m)
    await db.commit()

    response = await api(
        "dana",
        "POST",
        f"{_base(world)}/maps/{m.id}/image",
        files={"file": ("m.jpg", photo, "image/jpeg")},
    )
    assert response.status_code == 200, response.text
    result = await worker(str(m.id))
    assert result["status"] == "ready", result

    await db.refresh(m)
    assert (m.width, m.height) == (600, 300)
    body = (await api("dana", "GET", f"{_base(world)}/maps/{m.id}")).json()
    assert (body["width"], body["height"], body["has_image"]) == (600, 300, True)

    original = files_service.absolute_path(m.campaign_id, m.image_path)
    with Image.open(original) as img:
        assert img.size == (600, 300)
        _close(img, upright)
        _no_exif(img)
    # Its tiles are cut from the stored picture: three across and two down.
    tiles = files_service.map_tile_dir(m.campaign_id, m.id)
    assert sorted(str(p.relative_to(tiles)) for p in tiles.rglob("*.jpg")) == [
        # The lower levels (#1282): 300 × 150, two across; 150 × 75, one.
        "-1/0/0.jpg",
        "-1/1/0.jpg",
        "-2/0/0.jpg",
        "0/0/0.jpg",
        "0/0/1.jpg",
        "0/1/0.jpg",
        "0/1/1.jpg",
        "0/2/0.jpg",
        "0/2/1.jpg",
    ]


def test_a_picture_already_stored_is_never_opened_to_be_turned():
    """What was stored before #1079 has no EXIF left to say which way up it
    was, and a map's markers are placed on the picture as it is stored. The
    turn is made where a picture comes in, and nowhere else: only the one
    check asks for an orientation."""
    import ast
    import inspect
    from pathlib import Path

    import app

    asks = []
    for path in Path(app.__file__).parent.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                if name in {"_upright", "_orientation", "exif_transpose"}:
                    asks.append(path.name)
    assert set(asks) == {"image_service.py"}
    source = inspect.getsource(image_service)
    assert source.count("_upright(img, orientation)") == 3  # JPEG, WebP, PNG
    assert inspect.getsource(image_service._reencode).count("_upright(") == 3
