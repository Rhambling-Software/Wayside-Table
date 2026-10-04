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


# ── Every path opens upload bytes only through the gateway ───────────────────


def test_only_the_gateway_opens_upload_bytes():
    """``Image.open`` on bytes that came from an upload or an import is called
    in exactly one place, :func:`image_service._open_sanitised`, which strips
    first. Two other sites open a picture and are **not** upload bytes: they
    are listed here with why, and a new ``Image.open`` anywhere else in
    ``app/`` fails this test until it is either routed through the gateway or
    added here with its reason."""
    allowed = {
        # The gateway itself: the sanitised bytes.
        ("app/services/image_service.py", "_open_sanitised"),
        # Opens the re-encoded output of save_map_image — our own clean bytes,
        # metadata already gone — only to read its size.
        ("app/services/files_service.py", "save_map_image"),
        # Opens a map file already written and checked by the worker, off disk,
        # to cut its tiles; not upload bytes.
        ("app/tasks/map_tiles.py", "_cut_map_tiles_async"),
    }
    root = Path(app.__file__).parent
    found: set[tuple[str, str]] = set()
    for path in root.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        parents: dict[ast.AST, ast.AST] = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                parents[child] = node
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            is_open = (
                isinstance(fn, ast.Attribute)
                and fn.attr == "open"
                and isinstance(fn.value, ast.Name)
                and fn.value.id == "Image"
            )
            if not is_open:
                continue
            enclosing = "<module>"
            walk = parents.get(node)
            while walk is not None:
                if isinstance(walk, ast.FunctionDef | ast.AsyncFunctionDef):
                    enclosing = walk.name
                    break
                walk = parents.get(walk)
            found.add((str(path.relative_to(root.parent)), enclosing))
    assert found == allowed, f"unexpected Image.open sites: {found ^ allowed}"


def test_the_two_non_gateway_opens_are_on_trusted_bytes():
    """The allowlisted opens read our own re-encoded output or a stored,
    already-validated file — never the raw upload. Named here so the claim in
    the test above is checked against the real source, not just asserted."""
    fs = Path(files_service.__file__).read_text()
    assert "with Image.open(io.BytesIO(clean)) as img:" in fs
    mt = Path(map_tiles.__file__).read_text()
    assert "source = files_service.absolute_path(m.campaign_id, m.image_path)" in mt
