"""Nothing a picture carries but its pixels is parsed when it is opened (#1087).

``Image.open`` reads a file's metadata eagerly, and how much work that is is
the file's to choose, not the picture's. A JPEG's EXIF is read in full at open
(for the resolution), following every directory entry to the bytes it points
at; a 70 kB JPEG whose entries all point at the same six megabytes took
``Image.open`` **alone** to +171 MB, a six-megabyte one to +390 MB, and an
APP2 **MPF** directory — followed to decide whether the file is an MPO — took
a 70 kB file to **+1.6 GB**. None of it is bounded by the pixel count the
header check guards, it runs before that check and outside the one-picture
lock, and any signed-in person reaches it on the picture, attachment and map
routes and through an import.

The fix (``image_service._sanitise``) removes every metadata segment from the
bytes before Pillow is handed them, so there is nothing to parse whatever the
file claims — a strip, not a size bound, because the MPF bomb is 70 kB and no
size bound would stop it. These tests build the bombs (small code, never a
committed binary), show the bytes Pillow is given carry none of it and that
opening them costs almost nothing, and that honest files — a phone photo with
a thumbnail and a maker note, an HDR/MPO, an edited PNG with half a megabyte
of XMP and an ICC profile — are still taken and still turned upright (#1079).
"""

from __future__ import annotations

import ast
import io
import struct
import tracemalloc
import zlib
from pathlib import Path

import pytest
from PIL import Image
from PIL import JpegImagePlugin as _Jpeg

import app
from app.services import files_service, image_service
from app.tasks import map_tiles

MB = 1024 * 1024
PICTURE = image_service.PICTURE_MAX_PIXELS
CAP = 8 * MB


# ── Builders (no committed binary; every file is built here) ─────────────────


def _tiff(entries: list[tuple[int, int, int, bytes]], tail: bytes = b"") -> bytes:
    body = b"".join(struct.pack("<HHL4s", *e) for e in entries)
    return (
        b"II*\x00"
        + struct.pack("<L", 8)
        + struct.pack("<H", len(entries))
        + body
        + struct.pack("<L", 0)
        + tail
    )


def _orient_tiff(orientation: int) -> bytes:
    return _tiff([(0x0112, 3, 1, struct.pack("<HH", orientation, 0))])


def _base_jpeg(size=(40, 30), colour=(10, 200, 30), **kw) -> tuple[bytes, bytes]:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "JPEG", **kw)
    raw = out.getvalue()
    length = struct.unpack(">H", raw[4:6])[0]  # the JFIF APP0
    return raw[:2], raw[4 + length :]


def _seg(marker: int, payload: bytes) -> bytes:
    return bytes([0xFF, marker]) + struct.pack(">H", len(payload) + 2) + payload


def jpeg_exif_bomb(entries=60, each=6 * MB, orientation=1) -> bytes:
    at = 8 + 2 + 12 * entries + 4
    block = _tiff(
        [(0x0112, 3, 1, struct.pack("<HH", orientation, 0))]
        + [(0x9000 + n, 1, each, struct.pack("<L", at)) for n in range(entries)],
        b"\x00" * each,
    )
    soi, rest = _base_jpeg()
    segs = b"".join(
        _seg(0xE1, b"Exif\x00\x00" + block[p : p + 65000])
        for p in range(0, len(block), 65000)
    )
    return soi + segs + rest


def jpeg_mpf_bomb(entries=2000) -> bytes:
    room = 65533 - 4
    at = 8 + 2 + 12 * entries + 4
    count = (room - at) // 2
    block = _tiff(
        [(0xB001 + n, 3, count, struct.pack("<L", at)) for n in range(entries)],
        b"\x01\x02" * ((room - at) // 2),
    )
    soi, rest = _base_jpeg()
    return soi + _seg(0xE2, b"MPF\x00" + block) + rest


def jpeg_piece_spam(size=CAP - 4096) -> bytes:
    soi, rest = _base_jpeg()
    n = (size - len(rest) - 2) // 6
    return soi + b"\xff\xdd\x00\x04\x00\x00" * n + rest  # DRI segments


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


def _base_png(size=(40, 30), colour=(10, 200, 30)) -> tuple[bytes, bytes]:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "PNG")
    raw = out.getvalue()
    return raw[:33], raw[33:]


def _png_with(chunks: bytes, size=(40, 30), before=True) -> bytes:
    head, rest = _base_png(size)
    if before:
        return head + chunks + rest
    end = rest.rindex(b"IEND") - 4
    return head + rest[:end] + chunks + rest[end:]


def png_text_bomb(n=64) -> bytes:
    packed = zlib.compress(b"A" * (MB - 16), 9)
    return _png_with(_png_chunk(b"zTXt", b"k\x00\x00" + packed) * n)


def png_iccp_bomb() -> bytes:
    packed = zlib.compress(b"\x00" * (64 * MB), 9)
    return _png_with(_png_chunk(b"iCCP", b"n\x00\x00" + packed))


def png_piece_spam(size=CAP - 4096) -> bytes:
    head, rest = _base_png()
    end = rest.rindex(b"IEND") - 4
    n = (size - len(head) - len(rest)) // 12
    return head + rest[:end] + _png_chunk(b"prVt", b"") * n + rest[end:]


def _webp_chunk(kind: bytes, data: bytes) -> bytes:
    pad = b"\x00" if len(data) & 1 else b""
    return kind + struct.pack("<L", len(data)) + data + pad


def webp_metadata_bomb(pixels=(64, 48)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", pixels, (10, 200, 30)).save(
        out, "WEBP", exif=b"II*\x00\x08\x00\x00\x00\x00\x00"
    )
    raw = out.getvalue()
    assert raw[12:16] == b"VP8X"
    extra = (
        _webp_chunk(b"ICCP", b"\x00" * (3 * MB))
        + _webp_chunk(b"EXIF", _orient_tiff(1) + b"\x00" * (3 * MB))
        + _webp_chunk(b"XMP ", b"\x00" * (3 * MB))
    )
    flags = raw[20] | 0x20 | 0x08 | 0x04
    body = raw[12:20] + bytes([flags]) + raw[21:30] + extra + raw[30:]
    return b"RIFF" + struct.pack("<L", len(body) + 4) + b"WEBP" + body


def gif_comment_bomb(size=CAP - 4096) -> bytes:
    out = io.BytesIO()
    Image.new("P", (40, 30), 3).save(out, "GIF")
    raw = out.getvalue()
    at = 13 + (3 * (2 << (raw[10] & 7)) if raw[10] & 0x80 else 0)
    n = (size - len(raw)) // 256
    comment = b"\x21\xfe" + (b"\xff" + b"c" * 255) * n + b"\x00"
    return raw[:at] + comment + raw[at:]


def gif_extension_spam(size=CAP - 4096) -> bytes:
    out = io.BytesIO()
    Image.new("P", (40, 30), 3).save(out, "GIF")
    raw = out.getvalue()
    at = 13 + (3 * (2 << (raw[10] & 7)) if raw[10] & 0x80 else 0)
    n = (size - len(raw)) // 3
    return raw[:at] + b"\x21\xff\x00" * n + raw[at:]


# ── Honest files with large but legitimate metadata ──────────────────────────


def honest_phone_jpeg(orientation=6) -> bytes:
    base = Image.frombytes(
        "RGB",
        (504, 378),
        bytes((i * 5) % 256 for i in range(504 * 378 * 3)),
    ).resize((4032, 3024))
    ex = Image.Exif()
    ex[0x010F] = "ACME"
    ex[0x0110] = "ACME Phone 12"
    ex[0x0112] = orientation
    ex[0x0131] = "ACME OS 9.1"
    ex[0x927C] = b"\x07" * 4096  # a maker note
    ex[0x8825] = {1: "N", 2: (51.0, 30.0, 0.0), 3: "W", 4: (0.0, 7.0, 0.0)}
    out = io.BytesIO()
    base.save(out, "JPEG", quality=88, exif=ex.tobytes())
    return out.getvalue()


def honest_mpo(orientation=6) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (400, 300), (30, 120, 60)).save(
        out,
        format="MPO",
        save_all=True,
        append_images=[Image.new("RGB", (200, 150), (9, 9, 9))],
        exif=b"Exif\x00\x00" + _orient_tiff(orientation),
        quality=92,
    )
    return out.getvalue()


def honest_edited_png(orientation=6) -> bytes:
    img = Image.new("RGB", (400, 300), (120, 30, 30))  # stored landscape; o6 → 300×400
    out = io.BytesIO()
    img.save(out, "PNG")
    raw = out.getvalue()
    end = raw.rindex(b"IEND") - 4
    xmp = b"XML:com.adobe.xmp\x00\x00\x00\x00\x00<x>" + b"m" * (500 * 1024) + b"</x>"
    extra = (
        _png_chunk(b"iTXt", xmp)
        + _png_chunk(b"iCCP", b"n\x00\x00" + zlib.compress(b"\x00" * (200 * 1024)))
        + _png_chunk(b"eXIf", _orient_tiff(orientation))
    )
    return raw[:end] + extra + raw[end:]


MEMORY_BOMBS = {
    "jpeg-exif": lambda: jpeg_exif_bomb(60),
    "jpeg-exif-small-file": lambda: jpeg_exif_bomb(1, each=6 * MB),
    "jpeg-mpf": jpeg_mpf_bomb,
    "png-text": png_text_bomb,
    "png-iccp": png_iccp_bomb,
    "webp-metadata": webp_metadata_bomb,
    "gif-comment": gif_comment_bomb,
}

PIECE_SPAM = {
    "jpeg": jpeg_piece_spam,
    "png": png_piece_spam,
    "gif": gif_extension_spam,
}

METADATA_MARKERS = [
    b"Exif\x00\x00",
    b"MPF\x00",
    b"http://ns.adobe.com/xap",
    b"XML:com.adobe.xmp",
    b"zTXt",
    b"iTXt",
    b"tEXt",
    b"iCCP",
    b"eXIf",
    b"\x21\xfe",  # a GIF comment-extension introducer
]


# ── Failing-first: the gateway strips, and opening costs almost nothing ──────


@pytest.mark.parametrize("name", list(MEMORY_BOMBS))
def test_pillow_is_handed_no_metadata(name, monkeypatch):
    """The bytes :func:`Image.open` receives, through the one gateway, carry
    none of the metadata the file was built around. This is the property that
    makes the parse impossible, whatever the file claims; on the code before
    #1087 Pillow was handed the file whole."""
    data = MEMORY_BOMBS[name]()
    seen: list[bytes] = []
    real_open = image_service.Image.open

    def record(fp, *a, **k):
        fp.seek(0)
        seen.append(fp.read())
        fp.seek(0)
        return real_open(fp, *a, **k)

    monkeypatch.setattr(image_service.Image, "open", record)
    try:
        image_service.read_header(io.BytesIO(data))
    except image_service.ImageError:
        pass
    assert seen, "the gateway never opened anything"
    for given in seen:
        assert len(given) < len(data) // 2 + 64 * 1024
        for marker in METADATA_MARKERS:
            assert marker not in given, (name, marker)


@pytest.mark.parametrize("name", list(MEMORY_BOMBS))
def test_opening_a_bomb_allocates_almost_nothing(name):
    """Through the gateway, a header read over a metadata bomb allocates a
    few MB, not the hundreds Pillow's own parse took (measured +171 to
    +1,600 MB). ``tracemalloc`` counts Python allocations, so this is robust
    in CI where resident memory is not."""
    data = MEMORY_BOMBS[name]()
    tracemalloc.start()
    try:
        try:
            image_service.read_header(io.BytesIO(data))
        except image_service.ImageError:
            pass
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    # The file itself is read once; nothing the metadata points at is built.
    assert peak < len(data) + 16 * MB, f"{name}: {peak / 1e6:.0f} MB"


# ── Piece spam is refused, in the app's voice, as a 4xx ──────────────────────


@pytest.mark.parametrize("name", list(PIECE_SPAM))
def test_a_file_of_countless_pieces_is_refused(name):
    data = PIECE_SPAM[name]()
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.check_pixels(io.BytesIO(data), PICTURE)
    assert "far more pieces" in str(refused.value)
    # ImageTooLarge is an ImageError, which every route turns into a 4xx.
    assert isinstance(refused.value, image_service.ImageError)


# ── The bombs are taken when they are not even bombs, stripped clean ─────────


@pytest.mark.parametrize("name", list(MEMORY_BOMBS))
def test_a_bomb_that_is_a_valid_picture_is_stored_without_its_metadata(name):
    """Several of these are valid pictures wrapped in abusive metadata. The
    picture is taken; nothing it carried survives."""
    data = MEMORY_BOMBS[name]()
    try:
        ext, clean = image_service.validate_and_reencode(data, max_pixels=PICTURE)
    except image_service.ImageError:
        return  # a file that is not a valid picture is refused; that is fine
    with Image.open(io.BytesIO(clean)) as img:
        img.load()
        assert "exif" not in img.info and not img.getexif()
        assert "xmp" not in img.info and "icc_profile" not in img.info
        assert "comment" not in img.info


# ── Honest files are still taken, and still turned upright (#1079) ───────────


@pytest.mark.parametrize(
    ("build", "fmt", "out_ext"),
    [
        (honest_phone_jpeg, "JPEG", ".jpg"),
        (honest_mpo, "JPEG", ".jpg"),
        (honest_edited_png, "PNG", ".png"),
    ],
)
def test_an_honest_file_with_large_metadata_is_taken_and_turned(build, fmt, out_ext):
    data = build(orientation=6)
    w, h, frames, read_fmt, _mode = image_service.read_header(io.BytesIO(data))
    assert read_fmt == fmt and frames == 1
    assert w < h, "a portrait photo reads as taller than it is wide"
    ext, clean = image_service.validate_and_reencode(data, max_pixels=PICTURE)
    assert ext == out_ext
    with Image.open(io.BytesIO(clean)) as img:
        img.load()
        assert img.size == (w, h)  # upright
        assert not img.getexif() and "exif" not in img.info
        assert "icc_profile" not in img.info and "xmp" not in img.info


def test_the_orientation_survives_a_dropped_exif():
    """The whole of #1079 depends on the orientation surviving the strip that
    #1087 adds: it is read from the metadata as it is dropped, not from
    Pillow's parse of it."""
    for orientation in range(1, 9):
        data = honest_phone_jpeg(orientation)
        clean_bytes, read = image_service._sanitise(data)
        assert read == orientation
        assert b"Exif\x00\x00" not in clean_bytes


# ── The JPEG marker walk agrees with Pillow's table (finding 1) ──────────────


def test_the_marker_table_matches_pillow():
    """The stripper classifies every JPEG marker exactly as Pillow's
    ``MARKER`` table does: the markers it reads a length for are the ones
    Pillow reads a length for (SOS aside), and every marker it keeps as a
    standalone (no length) is one Pillow gives a None handler. A Pillow
    upgrade that moves a marker between classes breaks this, which is the
    point — the two must not drift (#1088)."""
    reads_length = {
        i
        for i in range(256)
        if (0xFF00 | i) in _Jpeg.MARKER and _Jpeg.MARKER[0xFF00 | i][2] is not None
    }
    # Every length-carrying marker the stripper knows, plus SOS, is exactly
    # the set Pillow reads a length for.
    assert image_service._JPEG_LENGTH_MARKERS | {0xDA} == reads_length
    none_handler = {
        i
        for i in range(256)
        if (0xFF00 | i) in _Jpeg.MARKER and _Jpeg.MARKER[0xFF00 | i][2] is None
    }
    # Every standalone the stripper keeps is a None-handler marker in Pillow.
    assert image_service._JPEG_STANDALONE_MARKERS <= none_handler
    # The drop set is wholly inside the length set (you cannot drop a marker
    # whose length you did not read).
    assert image_service._JPEG_DROP_MARKERS <= image_service._JPEG_LENGTH_MARKERS


def _jpeg_with_exif_behind(marker: int) -> bytes:
    """A JPEG with an EXIF ``APP1`` placed where *marker*'s payload would be:
    the reviewer's bypass shape (t1.py). If the stripper mis-classifies
    *marker* as length-carrying, the APP1 rides along inside the 'payload'
    and Pillow, resuming its scan after *marker*, parses it."""
    base = _base_jpeg_full()
    ex = Image.Exif()
    ex[0x0112] = 6
    exb = b"Exif\x00\x00" + ex.tobytes()
    app1 = b"\xff\xe1" + (len(exb) + 2).to_bytes(2, "big") + exb
    seg = bytes([0xFF, marker]) + (len(app1) + 2).to_bytes(2, "big") + app1
    return base[:2] + seg + base[2:]


def _base_jpeg_full() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 48), (9, 150, 30)).save(out, "JPEG")
    return out.getvalue()


@pytest.mark.parametrize("marker", list(range(0x01, 0xFF)))
def test_no_marker_lets_an_exif_segment_reach_pillow(marker):
    """For every marker byte, a file with an EXIF ``APP1`` hidden behind that
    marker is either refused or, if Pillow can open it, carries no EXIF in
    ``info`` — so ``getexif`` never runs, whichever marker is used to try to
    smuggle it (finding 1). This is the regression the reviewer found for
    FFC8 and FFF0-FFFD."""
    data = _jpeg_with_exif_behind(marker)
    try:
        clean, _o = image_service._sanitise(data)
    except image_service.ImageError:
        return  # refused: the segment never reaches Pillow
    try:
        with Image.open(io.BytesIO(clean)) as img:
            assert "exif" not in img.info, f"marker 0x{marker:02X} let EXIF through"
            assert "dpi" not in img.info or img.info.get("dpi") == (72, 72)
    except Exception:
        return  # Pillow refused the stripped bytes: also fine


# ── After the strip, Pillow's info holds no metadata, every format ───────────

_METADATA_INFO = ("exif", "icc_profile", "comment", "xmp", "photoshop", "adobe", "mp")


def _reopen(clean: bytes):
    img = Image.open(io.BytesIO(clean))
    img.load()
    return img


@pytest.mark.parametrize(
    "build",
    [
        lambda: _rgb_jpeg(exif=_exif6(), icc=True, comment=b"hi"),
        lambda: _rgb_jpeg(exif=_exif6(), progressive=True),
        lambda: _png_full(text=True, icc=True, exif=True),
        lambda: _png_full(mode="RGBA"),
        lambda: _webp_full(),
        lambda: _webp_full(lossless=True, mode="RGBA"),
        lambda: _gif_full(),
    ],
)
def test_sanitise_leaves_pillow_no_metadata(build):
    """After ``_sanitise``, Pillow parses none of EXIF, ICC, comment, XMP,
    Photoshop, Adobe or MPF, nor any text chunk, and takes no DPI from EXIF
    (the generalisation of the reviewer's t2.py)."""
    data = build()
    clean, _o = image_service._sanitise(data)
    img = _reopen(clean)
    for key in _METADATA_INFO:
        assert key not in img.info, key
    assert not getattr(img, "text", {})
    assert not img.getexif()


# ── An Adobe APP14 is kept so colours are unchanged (finding 2) ──────────────


def test_a_ycck_jpeg_keeps_its_colours():
    """libjpeg reads the Adobe ``APP14`` transform byte to tell YCCK from
    plain CMYK; dropping it stores a Photoshop CMYK JPEG with wrong colours.
    The 12-byte Adobe segment is kept, so the pixels are identical before and
    after the strip."""
    cmyk = _cmyk_jpeg()
    i = cmyk.index(b"Adobe")
    ycck = bytearray(cmyk)
    ycck[i + 11] = 2  # transform 2 = YCCK
    for name, data in [("cmyk", cmyk), ("ycck", bytes(ycck))]:
        clean, _o = image_service._sanitise(data)
        assert b"Adobe" in clean, name
        before = _reopen(data).convert("CMYK").tobytes()
        after = _reopen(clean).convert("CMYK").tobytes()
        assert before == after, f"{name}: colours changed when APP14 was dropped"


def test_an_rgb_jpeg_with_app14_transform_0_keeps_its_colours():
    """A three-component JPEG written as RGB (Adobe transform 0, ``keep_rgb``)
    decodes as YCbCr without its APP14. The segment is kept, so the pixels do
    not change."""
    data = _rgb_jpeg(keep_rgb=True)
    assert b"Adobe" in data
    clean, _o = image_service._sanitise(data)
    assert b"Adobe" in clean
    before = _reopen(data).tobytes()
    after = _reopen(clean).tobytes()
    assert before == after


def test_a_non_adobe_app14_is_dropped():
    """Only the 12-byte ``Adobe`` APP14 is kept; any other APP14 is metadata
    and goes."""
    base = _base_jpeg_full()
    junk = b"\xff\xee" + (2 + 40).to_bytes(2, "big") + b"NotAdobe" + b"\x00" * 32
    data = base[:2] + junk + base[2:]
    clean, _o = image_service._sanitise(data)
    assert b"NotAdobe" not in clean


# ── Honest large files of many data chunks are taken (finding 3) ─────────────


def test_an_honest_png_of_many_small_idats_is_taken():
    """libpng and Java ImageIO write the pixels as thousands of 8 KB
    ``IDAT`` chunks; counting them towards the piece cap refused honest large
    PNGs. Image data is no longer counted."""
    noise = Image.effect_noise((900, 900), 90).convert("RGB")
    raw = io.BytesIO()
    noise.save(raw, "PNG")
    raw = raw.getvalue()
    idat = b"".join(
        raw[a + 8 : a + 8 + int.from_bytes(raw[a : a + 4], "big")]
        for a, k in _png_chunk_spans(raw)
        if k == b"IDAT"
    )
    rebuilt = raw[:8]
    for a, k in _png_chunk_spans(raw):
        if k == b"IDAT":
            continue
        n = int.from_bytes(raw[a : a + 4], "big")
        rebuilt += raw[a : a + 12 + n]
        if k == b"IHDR":
            rebuilt += b"".join(
                _png_chunk(b"IDAT", idat[o : o + 256]) for o in range(0, len(idat), 256)
            )
    n_chunks = sum(1 for _ in _png_chunk_spans(rebuilt))
    assert n_chunks > image_service._MAX_PIECES, n_chunks
    clean, _o = image_service._sanitise(rebuilt)
    assert _reopen(clean).size == (900, 900)


def test_an_honest_thousand_frame_gif_is_taken():
    """A GIF at the frame cap has a graphic-control extension per frame —
    1,000 extensions — which must stay under the piece cap (#1088). Built by
    hand so Pillow's writer cannot dedupe identical frames away."""
    n = image_service.GIF_MAX_FRAMES
    header = b"GIF89a" + (1).to_bytes(2, "little") + (1).to_bytes(2, "little")
    header += b"\x80\x00\x00" + b"\x00\x00\x00\xff\xff\xff"  # flags + 2-colour GCT
    frame = (
        b"\x21\xf9\x04\x00\x0a\x00\x00\x00"  # graphic-control extension
        b"\x2c\x00\x00\x00\x00\x01\x00\x01\x00\x00"  # 1x1 image descriptor
        b"\x02\x02\x4c\x01\x00"  # LZW min code size + one sub-block + terminator
    )
    data = header + frame * n + b"\x3b"
    assert image_service._gif_screen_and_frames(data)[2] >= n
    clean, _o = image_service._sanitise(data)  # must not raise ImageTooLarge
    assert clean.count(b"\x21\xf9") == n, "every graphic-control extension kept"
    assert clean.count(b"\x2c") >= n, "every frame kept"


# ── Only the first EXIF block sets the orientation (finding 5) ───────────────


@pytest.mark.parametrize("fmt", ["jpeg", "png", "webp"])
def test_only_the_first_exif_block_counts(fmt):
    """A second EXIF block is never consulted, even if the first says upright:
    browsers and Pillow honour the first, so a file whose first EXIF is
    Orientation 1 and whose second is 6 must be stored upright, not turned."""
    if fmt == "jpeg":
        base = _base_jpeg_full()
        data = base[:2] + _exif_app1(1) + _exif_app1(6) + base[2:]
    elif fmt == "png":
        data = _png_with_exif_chunks([1, 6])
    else:
        data = _webp_with_exif_chunks([1, 6])
    _clean, orientation = image_service._sanitise(data)
    assert orientation == 1, f"{fmt}: a later EXIF block overrode the first"


# ── Helpers for the tests above ──────────────────────────────────────────────


def _exif6() -> bytes:
    ex = Image.Exif()
    ex[0x0112] = 6
    return ex.tobytes()


def _rgb_jpeg(exif=None, icc=False, comment=None, progressive=False, keep_rgb=False):
    g = Image.radial_gradient("L").resize((64, 48))
    rgb = Image.merge("RGB", [g, Image.linear_gradient("L").resize((64, 48)), g])
    kw = {}
    if exif is not None:
        kw["exif"] = exif
    if comment is not None:
        kw["comment"] = comment
    if progressive:
        kw["progressive"] = True
    if keep_rgb:
        kw["keep_rgb"] = True
    if icc:
        from PIL import ImageCms

        kw["icc_profile"] = ImageCms.ImageCmsProfile(
            ImageCms.createProfile("sRGB")
        ).tobytes()
    out = io.BytesIO()
    rgb.save(out, "JPEG", **kw)
    return out.getvalue()


def _cmyk_jpeg() -> bytes:
    g = Image.radial_gradient("L").resize((64, 48))
    rgb = Image.merge("RGB", [g, Image.linear_gradient("L").resize((64, 48)), g])
    out = io.BytesIO()
    rgb.convert("CMYK").save(out, "JPEG")
    return out.getvalue()


def _png_full(mode="RGB", text=False, icc=False, exif=False):
    from PIL import PngImagePlugin

    g = Image.radial_gradient("L").resize((64, 48))
    img = Image.merge("RGB", [g, Image.linear_gradient("L").resize((64, 48)), g])
    if mode != "RGB":
        img = img.convert(mode)
    kw = {}
    if text:
        pi = PngImagePlugin.PngInfo()
        pi.add_text("k", "v")
        pi.add_itxt("a", "b")
        pi.add_text("z", "q" * 2000, zip=True)
        kw["pnginfo"] = pi
    if icc:
        from PIL import ImageCms

        kw["icc_profile"] = ImageCms.ImageCmsProfile(
            ImageCms.createProfile("sRGB")
        ).tobytes()
    if exif:
        kw["exif"] = _exif6()
    out = io.BytesIO()
    img.save(out, "PNG", **kw)
    return out.getvalue()


def _webp_full(mode="RGB", lossless=False):
    g = Image.radial_gradient("L").resize((64, 48))
    img = Image.merge("RGB", [g, Image.linear_gradient("L").resize((64, 48)), g])
    if mode != "RGB":
        img = img.convert(mode)
    from PIL import ImageCms

    out = io.BytesIO()
    img.save(
        out,
        "WEBP",
        lossless=lossless,
        exif=_exif6(),
        icc_profile=ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes(),
    )
    return out.getvalue()


def _gif_full():
    g = Image.radial_gradient("L").resize((64, 48))
    img = Image.merge("RGB", [g, Image.linear_gradient("L").resize((64, 48)), g])
    p = img.convert("P", palette=Image.ADAPTIVE)
    out = io.BytesIO()
    p.save(
        out, "GIF", comment=b"a comment", save_all=True, append_images=[p], duration=40
    )
    return out.getvalue()


def _png_chunk_spans(raw: bytes):
    at = 8
    while at + 12 <= len(raw):
        n = int.from_bytes(raw[at : at + 4], "big")
        yield at, raw[at + 4 : at + 8]
        at += 12 + n


def _exif_app1(orientation: int) -> bytes:
    ex = Image.Exif()
    ex[0x0112] = orientation
    body = b"Exif\x00\x00" + ex.tobytes()
    return b"\xff\xe1" + (len(body) + 2).to_bytes(2, "big") + body


def _png_with_exif_chunks(orientations):
    base = _png_full()
    end = base.rindex(b"IEND") - 4
    chunks = b""
    for o in orientations:
        ex = Image.Exif()
        ex[0x0112] = o
        chunks += _png_chunk(b"eXIf", ex.tobytes())
    return base[:end] + chunks + base[end:]


def _webp_chunk(kind: bytes, blk: bytes) -> bytes:
    return (
        kind + len(blk).to_bytes(4, "little") + blk + (b"\x00" if len(blk) & 1 else b"")
    )


def _webp_with_exif_chunks(orientations):
    """A VP8X WebP whose first EXIF chunk is ``orientations[0]`` and whose
    second is ``orientations[1]``. Pillow writes a VP8X + EXIF when given
    ``exif=``; the first orientation goes there, the rest are appended."""
    g = Image.radial_gradient("L").resize((64, 48))
    img = Image.merge("RGB", [g, Image.linear_gradient("L").resize((64, 48)), g])
    first = Image.Exif()
    first[0x0112] = orientations[0]
    out = io.BytesIO()
    img.save(out, "WEBP", exif=first.tobytes())
    data = out.getvalue()
    assert data[12:16] == b"VP8X"
    extra = b""
    for o in orientations[1:]:
        ex = Image.Exif()
        ex[0x0112] = o
        extra += _webp_chunk(b"EXIF", ex.tobytes())
    body = data[12:] + extra
    return b"RIFF" + (len(body) + 4).to_bytes(4, "little") + b"WEBP" + body


# ── Every path opens upload bytes only through the gateway ───────────────────


#: Every site in the tree that opens a picture with Pillow, with how many
#: opens it holds and why each is not raw upload bytes (#1088). A PIL open
#: that is not here, or a changed count, fails the test — so a new raw open is
#: caught whether or not it is in an already-listed function.
_PIL_OPEN_SITES = {
    # The gateway: sanitised bytes, the one door upload/import bytes go
    # through (read_header opens here).
    ("webapp/backend/app/services/image_service.py", "_open_sanitised", 1),
    # The re-encode: two opens (one to verify, one after) on the *sanitised*
    # ``clean`` bytes, never the raw upload (#1087/#1088).
    ("webapp/backend/app/services/image_service.py", "_reencode", 2),
    # Reads the size of save_map_image's own re-encoded output (clean bytes).
    ("webapp/backend/app/services/files_service.py", "save_map_image", 1),
    # Cuts tiles from a map file already written and validated by the worker,
    # off disk — not upload bytes.
    ("webapp/backend/app/tasks/map_tiles.py", "_cut_map_tiles_async", 1),
    # The thumbnail backfill (#1263): the stored original of a map that has
    # already passed the worker's check, as the cutting above reads it.
    ("webapp/backend/app/tasks/map_tiles.py", "_backfill_map_thumbs", 1),
    # The Files page's thumbnails (#1181): a picture this app already stored
    # (re-encoded at upload, pixel-bounded) and a map's own tiles, off disk;
    # never upload bytes.
    ("webapp/backend/app/services/stored_files.py", "_picture_thumbnail", 1),
    ("webapp/backend/app/services/stored_files.py", "_map_thumbnail", 1),
    # Dev-only demo seed; opens a map picture it drew itself (_draw_map),
    # never a user upload. Exempt.
    ("webapp/backend/demo/engine_wiki.py", "_maps", 1),
}


def _pil_open_names(tree: ast.Module) -> set[str]:
    """The local names that resolve to PIL's ``Image.open``/``open`` or
    ``ImageFile.Parser``, however they were imported (``from PIL import Image``,
    ``import PIL.Image as I``, ``from PIL.Image import open as o``)."""
    image_aliases, parser_aliases, open_aliases = set(), set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("PIL"):
            for alias in node.names:
                name = alias.asname or alias.name
                if node.module == "PIL" and alias.name == "Image":
                    image_aliases.add(name)
                elif node.module == "PIL" and alias.name == "ImageFile":
                    parser_aliases.add(name)
                elif node.module == "PIL.Image" and alias.name == "open":
                    open_aliases.add(name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "PIL.Image":
                    image_aliases.add(alias.asname or "PIL.Image")
    return image_aliases, parser_aliases, open_aliases


def test_pil_is_opened_only_at_known_sites():
    """Finds every call that resolves to PIL's ``Image.open`` or
    ``ImageFile.Parser`` through the module's own imports — not just the
    literal ``Image.open`` — counts them per enclosing function, and checks
    the set against :data:`_PIL_OPEN_SITES`. A second raw open inside an
    already-listed function changes its count and fails; an alias or a
    ``from PIL.Image import open`` is matched; ``demo/`` is scanned too."""
    backend = Path(app.__file__).parent.parent
    found: dict[tuple[str, str], int] = {}
    for sub in ("app", "demo"):
        for path in (backend / sub).rglob("*.py"):
            source = path.read_text(encoding="utf-8")
            if "PIL" not in source:
                continue  # every import of it says so
            tree = ast.parse(source)
            image_aliases, parser_aliases, open_aliases = _pil_open_names(tree)
            parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                fn = node.func
                hit = False
                if isinstance(fn, ast.Attribute) and fn.attr in ("open", "Parser"):
                    base = fn.value
                    dotted = (
                        f"{base.value.id}.{base.attr}"
                        if isinstance(base, ast.Attribute)
                        and isinstance(base.value, ast.Name)
                        else None
                    )
                    if fn.attr == "open" and isinstance(base, ast.Name):
                        hit = base.id in image_aliases
                    elif fn.attr == "open" and dotted in image_aliases:
                        hit = True
                    elif fn.attr == "Parser" and isinstance(base, ast.Name):
                        hit = base.id in parser_aliases
                elif isinstance(fn, ast.Name):
                    hit = fn.id in open_aliases
                if not hit:
                    continue
                enclosing = "<module>"
                walk = parents.get(node)
                while walk is not None:
                    if isinstance(walk, ast.FunctionDef | ast.AsyncFunctionDef):
                        enclosing = walk.name
                        break
                    walk = parents.get(walk)
                key = (str(path.relative_to(backend.parent.parent)), enclosing)
                found[key] = found.get(key, 0) + 1
    found_set = {(f, fn, n) for (f, fn), n in found.items()}
    assert found_set == _PIL_OPEN_SITES, (
        f"unexpected: {found_set - _PIL_OPEN_SITES}, "
        f"missing: {_PIL_OPEN_SITES - found_set}"
    )


def test_the_non_gateway_opens_are_on_trusted_bytes():
    """The allowlisted opens outside the gateway read our own re-encoded
    output or a stored, already-validated file — never the raw upload. Checked
    against the real source so the reasons above are not just asserted."""
    fs = Path(files_service.__file__).read_text()
    assert "with Image.open(io.BytesIO(clean)) as img:" in fs
    mt = Path(map_tiles.__file__).read_text()
    assert "source = files_service.absolute_path(m.campaign_id, m.image_path)" in mt


# ── The strip never hands back a file it stopped in (#1096, finding 1) ───────
#
# ``_strip_jpeg`` stopped where it met something it did not expect before the
# scan (an end-of-image, a segment whose length is under two, a marker with
# no length bytes) and handed back what it had: when it had removed nothing
# yet, that was the file as it came. Pillow does not stop at those places. It
# gives end-of-image and start-of-image no handler and reads on, and for a
# length under two it reads the two length bytes and reads on, so the EXIF
# and MPF segments behind them reached it whole: ``FF D8 FF D9`` in front of
# the MPF bomb above took the header read from 0 MB to 1,650 MB.
#
# What holds now: the strip ends at a scan or it raises. Everything below is
# a file built to make it stop early, and for every one the answer must be
# "refused", or "opened, with no metadata".


def _stopped(data: bytes) -> dict[str, bytes]:
    """*data*, a JPEG, with each thing the strip once stopped at put where
    its metadata would be behind it."""
    soi, rest = data[:2], data[2:]
    made = {
        # Found by the reviewer: a whole (empty) JPEG, then the real one.
        "SOI EOI in front": b"\xff\xd8\xff\xd9" + data,
        "EOI after SOI": soi + b"\xff\xd9" + rest,
        "SOI after SOI": soi + b"\xff\xd8" + rest,
        "EOI SOI after SOI": soi + b"\xff\xd9\xff\xd8" + rest,
        "JPG after SOI": soi + b"\xff\xc8" + rest,
        "JPG7 after SOI": soi + b"\xff\xf7" + rest,
    }
    for name, marker in (
        ("DRI", 0xDD),
        ("DQT", 0xDB),
        ("DHT", 0xC4),
        ("APP0", 0xE0),
        ("APP1", 0xE1),
        ("APP14", 0xEE),
        ("COM", 0xFE),
        ("DNL", 0xDC),
    ):
        for length in (0, 1):
            made[f"{name} of length {length}"] = (
                soi + bytes([0xFF, marker, 0, length]) + rest
            )
    return made


_JPEG_BOMBS = {
    "exif": lambda: jpeg_exif_bomb(20),
    "mpf": jpeg_mpf_bomb,
}
_STOPS = sorted(_stopped(b"\xff\xd8\xff\xd9"))


@pytest.mark.parametrize("bomb", list(_JPEG_BOMBS))
@pytest.mark.parametrize("stop", _STOPS)
def test_a_bomb_behind_what_the_strip_stopped_at_allocates_almost_nothing(
    bomb, stop, monkeypatch
):
    """The two JPEG bombs, each behind each thing the strip stopped at. The
    header read allocates the file and little more, Pillow is handed no
    metadata if it is handed anything, and its EXIF parser is never asked."""
    data = _stopped(_JPEG_BOMBS[bomb]())[stop]
    monkeypatch.setattr(
        Image.Image,
        "getexif",
        lambda self: pytest.fail("Pillow's EXIF parser was asked"),
    )
    seen: list[bytes] = []
    real_open = image_service.Image.open

    def record(fp, *a, **k):
        seen.append(fp.getvalue())
        return real_open(fp, *a, **k)

    monkeypatch.setattr(image_service.Image, "open", record)
    tracemalloc.start()
    try:
        try:
            image_service.read_header(io.BytesIO(data))
        except image_service.ImageError:
            pass
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 2 * len(data) + 4 * MB, f"{bomb}, {stop}: {peak / 1e6:.0f} MB"
    for given in seen:
        for marker in (b"Exif\x00\x00", b"MPF\x00"):
            assert marker not in given, (bomb, stop)


def _exif_app1_6() -> bytes:
    ex = Image.Exif()
    ex[0x0112] = 6
    exb = b"Exif\x00\x00" + ex.tobytes()
    return b"\xff\xe1" + (len(exb) + 2).to_bytes(2, "big") + exb


def _no_metadata_reaches_pillow(data: bytes) -> str:
    """ "refused", or "clean" if the stripped bytes open with none of the
    metadata keys; fails the test for anything else."""
    try:
        clean, _orientation = image_service._sanitise(data)
    except image_service.ImageError:
        return "refused"
    try:
        img = Image.open(io.BytesIO(clean))
    except Exception:  # noqa: BLE001 — Pillow refused the stripped bytes
        return "refused"
    with img:
        for key in _METADATA_INFO:
            assert key not in img.info, (key, data[:40].hex())
        assert not getattr(img, "applist", None) or all(
            name in ("APP0", "APP14") for name, _payload in img.applist
        ), [name for name, _payload in img.applist]
    return "clean"


def _before_an_exif_segment() -> dict[str, bytes]:
    """Every short sequence an EXIF segment is tried behind: ``SOI EOI``, a
    doubled ``SOI``, and a segment of length 0 and of length 1 for every
    marker that carries a length."""
    before = {
        "SOI EOI": b"\xff\xd8\xff\xd9",  # after the file's own SOI: EOI SOI...
        "EOI": b"\xff\xd9",
        "SOI": b"\xff\xd8",
        "EOI SOI": b"\xff\xd9\xff\xd8",
    }
    for marker in sorted(image_service._JPEG_LENGTH_MARKERS | {0xDA}):
        for length in (0, 1):
            before[f"0x{marker:02X} of length {length}"] = bytes(
                [0xFF, marker, 0, length]
            )
    return before


@pytest.mark.parametrize("name", list(_before_an_exif_segment()))
@pytest.mark.parametrize("whole_file_in_front", [False, True])
def test_nothing_before_an_exif_segment_lets_it_reach_pillow(
    name, whole_file_in_front, monkeypatch
):
    """The property of ``test_no_marker_lets_an_exif_segment_reach_pillow``,
    for the sequences that test did not try: the EXIF is put *after* each
    thing Pillow steps past and the strip once stopped at."""
    monkeypatch.setattr(
        Image.Image,
        "getexif",
        lambda self: pytest.fail("Pillow's EXIF parser was asked"),
    )
    base = _base_jpeg_full()
    before = _before_an_exif_segment()[name]
    if whole_file_in_front:
        data = base[:2] + before + base[:2] + _exif_app1_6() + base[2:]
    else:
        data = base[:2] + before + _exif_app1_6() + base[2:]
    _no_metadata_reaches_pillow(data)
    # And through the header read, which is where an upload meets it.
    try:
        image_service.read_header(io.BytesIO(data))
    except image_service.ImageError:
        pass


def test_a_jpeg_with_no_scan_is_refused_by_the_strip():
    """The only way out of the strip is a scan."""
    base = _base_jpeg_full()
    sos = base.index(b"\xff\xda")
    for name, data in {
        "cut before the scan": base[:sos],
        "the marker and no length": base[:sos] + b"\xff\xdb",
        "a length past the end": base[:sos] + b"\xff\xdb\x40\x00",
        "0xFF and the end": base[:sos] + b"\xff",
        "nothing after the SOI": base[:2],
        "junk and no marker": base[:2] + b"abc",
        "an EOI and no more": base[:2] + b"\xff\xd9",
    }.items():
        with pytest.raises(image_service.ImageError):
            image_service._sanitise(data)
        with pytest.raises(image_service.ImageError):
            image_service.read_header(io.BytesIO(data))
        assert name
    # A file cut short *in* its scan still reads its header, and fails in the
    # decode with the sentence it always had.
    assert image_service.read_header(io.BytesIO(base[: sos + 40]))[:2] == (64, 48)
    with pytest.raises(image_service.ImageError) as refused:
        image_service.validate_and_reencode(base[: sos + 40], max_pixels=PICTURE)
    assert "damaged or incomplete" in str(refused.value)


def test_the_strip_and_pillow_agree_on_ten_thousand_spoiled_headers():
    """A differential test with a fixed seed. A small JPEG has short
    sequences from the alphabet of things that are not ordinary segments put
    into its header at random places, with an EXIF segment after them. For
    every one: the strip refuses it, or the bytes it hands on open in Pillow
    with none of the metadata keys. Not one may open with its EXIF."""
    import random

    rng = random.Random(1096)
    seeds = [_base_jpeg_full()]
    out = io.BytesIO()
    Image.new("RGB", (33, 17), (9, 150, 30)).save(out, "JPEG", progressive=True)
    seeds.append(out.getvalue())
    out = io.BytesIO()
    Image.new("L", (16, 16), 90).save(out, "JPEG", comment=b"note")
    seeds.append(out.getvalue())
    app1 = _exif_app1_6()
    alphabet = [b"\xff\xd8", b"\xff\xd9", b"\xff\x00", b"\xff\xff", b"\xff", b"\x00"]
    alphabet += [
        b"\xff\xd0",
        b"\xff\xc8",
        b"\xff\xf3",
        b"\xff\x01",
        b"\xff\xd9\xff\xd8",
    ]
    for marker in (0xDD, 0xDB, 0xC4, 0xE0, 0xE1, 0xE2, 0xED, 0xEE, 0xFE, 0xDC):
        for length in (0, 1, 2, 3):
            alphabet.append(bytes([0xFF, marker, 0, length]))
        # And a correct one, with a payload.
        alphabet.append(bytes([0xFF, marker, 0, 6]) + b"MPF\x00")
    tally = {"refused": 0, "clean": 0}
    for _ in range(10_000):
        data = bytearray(rng.choice(seeds))
        header = bytes(data).index(b"\xff\xda")
        # The segment boundaries of the honest header, to put things between
        # segments as well as inside them.
        for _n in range(rng.randint(1, 4)):
            at = rng.randint(2, header)
            data[at:at] = rng.choice(alphabet)
            header = bytes(data).index(b"\xff\xda")
        at = rng.randint(2, bytes(data).index(b"\xff\xda"))
        data[at:at] = app1
        if rng.random() < 0.3:
            data[0:0] = b"\xff\xd8\xff\xd9"
        tally[_no_metadata_reaches_pillow(bytes(data))] += 1
    # Both happen, or the test is not looking at what it thinks it is.
    assert tally["refused"] > 1000 and tally["clean"] > 100, tally


# ── The other three strips, exit by exit (#1096) ─────────────────────────────


@pytest.mark.parametrize("kind", [b"tEXt", b"zTXt", b"iTXt", b"iCCP", b"eXIf", b"prVt"])
@pytest.mark.parametrize("where", ["before the image", "after the image"])
@pytest.mark.parametrize("left", [0, 3, 40])
def test_a_png_cut_short_in_a_metadata_chunk_hands_pillow_none_of_it(kind, where, left):
    """A PNG whose last chunk runs past the end of the file is cut short, and
    the strip hands the tail on so that it fails in the decode as it always
    did. Only a tail that is a chunk it keeps, though: a cut-short text,
    profile or EXIF chunk is dropped like a whole one."""
    raw = _png_full()
    idat = raw.index(b"IDAT") - 4
    iend = raw.index(b"IEND") - 4
    at = idat if where == "before the image" else iend
    payload = b"Comment\x00" + b"x" * 200
    # It says it is 5,000 bytes long, and the file ends *left* bytes into it.
    cut = (5000).to_bytes(4, "big") + kind + payload[:left]
    data = raw[:at] + cut
    clean, _orientation = image_service._sanitise(data)
    assert kind not in clean
    assert clean == raw[:at]
    try:
        img = Image.open(io.BytesIO(clean))
    except Exception:  # noqa: BLE001 — with no image data left, Pillow refuses it
        assert where == "before the image"
        return
    with img:
        for key in ("Comment", "icc_profile", "exif", "xmp"):
            assert key not in img.info


def test_a_png_cut_short_in_its_image_data_is_still_handed_on_whole():
    raw = _png_full()
    idat = raw.index(b"IDAT")
    data = raw[: idat + 20]
    clean, _orientation = image_service._sanitise(data)
    assert clean == data
    assert (
        image_service.read_header(io.BytesIO(data))[:2]
        == Image.open(io.BytesIO(raw)).size
    )


def test_eleven_bytes_of_text_at_the_end_of_a_png_are_dropped():
    """Under twelve bytes cannot be a whole chunk, and could still be an
    eight-byte header and three bytes of text."""
    raw = _png_full()
    iend = raw.index(b"IEND") - 4
    data = raw[:iend] + (3).to_bytes(4, "big") + b"tEXt" + b"a\x00b"
    clean, _orientation = image_service._sanitise(data)
    assert clean == raw[:iend]
    # The start of a chunk that is kept, or too little to say, is handed on.
    for tail in (b"\x00\x00", (0).to_bytes(4, "big") + b"IEND"):
        data = raw[:iend] + tail
        assert image_service._sanitise(data)[0] is data


@pytest.mark.parametrize("junk", [b"\x00", b"\x01", b"\x3a", b"\xff"])
def test_a_gif_with_a_byte_that_is_no_block_is_refused_by_the_strip(junk):
    """Pillow steps over a byte that is no block and reads on, to the comment
    behind it. The strip stopped there and handed back the file as it came.
    The frame walk in the header read refused such a file first, so nothing
    reached Pillow; now the strip refuses it itself."""
    raw = _gif_full()
    at = 13 + 3 * (2 << (raw[10] & 7)) if raw[10] & 0x80 else 13
    comment = b"\x21\xfe\x05hello\x00"
    data = raw[:at] + junk + comment + raw[at:]
    with Image.open(io.BytesIO(data)) as img:
        assert b"hello" in img.info.get("comment", b"")  # Pillow does read on
    with pytest.raises(image_service.ImageError):
        image_service._sanitise(data)
    with pytest.raises(image_service.ImageError):
        image_service.read_header(io.BytesIO(data))


def test_the_first_vp8x_chunk_of_a_webp_is_the_one_whose_flags_are_cleared():
    """The decoder reads the first. A second one later in the file used to be
    the one cleared; nothing followed from it, since the chunks the flags
    name are dropped wherever they are."""
    raw = webp_metadata_bomb()
    assert raw[12:16] == b"VP8X" and raw[20] & 0x2C
    second = _webp_chunk(b"VP8X", bytes([0x2C]) + raw[21:30])
    data = bytearray(raw + second)
    data[4:8] = (len(data) - 8).to_bytes(4, "little")
    clean, _orientation = image_service._sanitise(bytes(data))
    assert clean[12:16] == b"VP8X" and clean[20] & 0x2C == 0
    for marker in (b"EXIF", b"XMP ", b"ICCP"):
        assert marker not in clean
