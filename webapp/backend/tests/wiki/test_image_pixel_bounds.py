"""A picture's pixels are counted before it is decoded (#1074).

Checking a picture means decoding it, and decoding takes memory by the
picture's pixels, not by the size of its file. A 450 KB PNG of 12000×12000 in
one flat colour is well inside every cap on size, and decoding it ended the
backend, which has 512 MB. Any signed-in person who could upload a picture
could do it.

So the number of pixels is read from the header, which costs nothing, and a
picture over the bound is refused, in words, with nothing decoded. These hold
that in place: on the validator itself, which every upload and import goes
through and which will not run without being told the bound; and on each
route a picture comes in by.

The pictures that "declare" a size here are headers and nothing else. No test
below allocates the picture it describes, which is the point of them.
"""

from __future__ import annotations

import ast
import inspect
import io
import struct
import warnings
import zlib
from pathlib import Path

import pytest
from PIL import ExifTags, Image, PngImagePlugin

from app.models.map import Atlas, Map
from app.services import files_service, image_service
from app.tasks import map_tiles

PICTURE = image_service.PICTURE_MAX_PIXELS
MAP = image_service.MAP_MAX_PIXELS


# ── Builders ─────────────────────────────────────────────────────────────────


def _chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


def _declares(width: int, height: int) -> bytes:
    """A PNG of a few dozen bytes whose header says *width* × *height*. Its
    checksums are right, so it opens and verifies; it has one row of image
    data, so anything that decodes it fails."""
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(b"\x00" * 4))
        + _chunk(b"IEND", b"")
    )


BOMB = _declares(12000, 12000)
BOMB_WORDS = (
    "This picture is 12000 × 12000 pixels, 144 million pixels in all. "
    "The largest picture taken here is 12.53 million pixels."
)
BOMB_MAP_WORDS = (
    "This picture is 12000 × 12000 pixels, 144 million pixels in all. "
    "The largest picture taken here is 50.33 million pixels."
)


def _picture(fmt: str, size=(40, 30), mode="RGB", **kw) -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, (200, 40, 40, 255)[: len(mode)]).save(out, format=fmt, **kw)
    return out.getvalue()


def _frames(fmt: str, count: int, size=(40, 30)) -> bytes:
    frames = [Image.new("RGB", size, (40 * n % 256, 90, 160)) for n in range(count)]
    out = io.BytesIO()
    frames[0].save(out, format=fmt, save_all=True, append_images=frames[1:])
    return out.getvalue()


@pytest.fixture
def never_decoded(monkeypatch):
    """Fail the test if a picture gets as far as being decoded."""
    monkeypatch.setattr(
        image_service,
        "_reencode",
        lambda *a, **k: pytest.fail("the picture was decoded"),
    )


@pytest.fixture
def queued(monkeypatch):
    asked: list[str] = []
    monkeypatch.setattr(map_tiles.restore_imported_map, "delay", asked.append)
    monkeypatch.setattr(map_tiles.cut_map_tiles, "delay", lambda *a: None)
    return asked


# ── The bound ────────────────────────────────────────────────────────────────


def test_the_bounds_are_what_was_measured():
    # A phone's 12 MP photograph at its largest, and an 8K map export.
    assert PICTURE == 4080 * 3072
    assert MAP == 8192 * 6144


@pytest.mark.parametrize("size", [(4000, 3000), (4032, 3024), (4080, 3072)])
def test_a_phones_photograph_is_within_the_bound(size):
    """4032×3024 is what an iPhone takes, and it is over the 4000×3000 the
    import was first bounded at."""
    for width, height in (size, size[::-1]):
        assert image_service.check_pixels(
            io.BytesIO(_declares(width, height)), PICTURE
        ) == (width, height, 1)


def test_a_4032_by_3024_photograph_is_taken_whole():
    """The real thing, decoded: it comes out the size it went in."""
    photo = _picture("JPEG", (4032, 3024))
    ext, clean = image_service.validate_and_reencode(photo, max_pixels=PICTURE)
    assert ext == ".jpg"
    with Image.open(io.BytesIO(clean)) as img:
        assert img.size == (4032, 3024)


def test_one_pixel_over_is_refused_in_words(never_decoded):
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.validate_and_reencode(_declares(4080, 3073), max_pixels=PICTURE)
    # A PNG: nothing but a JPEG can be decoded smaller than it is (#1096),
    # and the sentence now says so.
    assert str(refused.value) == (
        "This picture is 4080 × 3073 pixels, 12.54 million pixels in all. "
        "The largest picture taken here is 12.53 million pixels. "
        "A JPEG of the same picture may be larger, up to 108 million pixels: "
        "it is made smaller as it is stored."
    )


def test_a_small_file_declaring_a_huge_size_is_refused_before_it_is_decoded(
    never_decoded,
):
    assert len(BOMB) < 100
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.validate_and_reencode(BOMB, max_pixels=PICTURE)
    assert str(refused.value) == BOMB_WORDS


def test_the_product_is_checked_and_so_is_each_side():
    """A picture inside the bound by its pixels and absurd by its shape is
    refused for its side, whichever side it is."""
    side = image_service.MAX_SIDE_PIXELS
    assert image_service.check_pixels(io.BytesIO(_declares(side, 700)), PICTURE)
    assert image_service.check_pixels(io.BytesIO(_declares(700, side)), PICTURE)
    for width, height in ((side + 1, 10), (10, side + 1)):
        with pytest.raises(image_service.ImageTooLarge) as refused:
            image_service.check_pixels(io.BytesIO(_declares(width, height)), PICTURE)
        assert str(refused.value) == (
            f"This picture is {width} × {height} pixels. "
            "The longest side taken here is 16,384 pixels."
        )
    # Each side within, the product not.
    with pytest.raises(image_service.ImageTooLarge):
        image_service.check_pixels(io.BytesIO(_declares(side, 800)), PICTURE)


def test_the_bound_counts_frames():
    """Each frame is decoded at the full size, so a picture's pixels are its
    size times its frames."""
    still = _picture("PNG")
    assert image_service.check_pixels(io.BytesIO(still), 40 * 30) == (40, 30, 1)

    film = _frames("PNG", 3)
    assert image_service.check_pixels(io.BytesIO(film), 40 * 30 * 3) == (40, 30, 3)
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.check_pixels(io.BytesIO(film), 40 * 30 * 3 - 1)
    assert str(refused.value) == (
        "This picture is 40 × 30 pixels in 3 frames, 3,600 pixels in all. "
        "The largest picture taken here is 3,599 pixels."
    )


# ── An animated GIF: by what it costs, not by its pixels alone ────────────────


def _declares_gif(width: int, height: int, frames: int) -> bytes:
    """A GIF of a few bytes a frame that says it has *frames* frames of
    *width* × *height*. Each frame is a header and a few bytes that are not
    its pixels, so it is counted and never decoded."""
    size = struct.pack("<HH", width, height)
    frame = b"\x2c\x00\x00\x00\x00" + size + b"\x00" + b"\x02\x02\x4c\x01\x00"
    return (
        b"GIF89a"
        + size
        + b"\x80\x00\x00"
        + b"\x00\x00\x00\xff\xff\xff"
        + frame * frames
        + b"\x3b"
    )


def _gif_taken(width: int, height: int, frames: int, bound: int = PICTURE):
    return image_service.check_pixels(
        io.BytesIO(_declares_gif(width, height, frames)), bound
    )


def _gif_refused(width: int, height: int, frames: int, bound: int = PICTURE) -> str:
    with pytest.raises(image_service.ImageTooLarge) as refused:
        _gif_taken(width, height, frames, bound)
    return str(refused.value)


def test_an_animated_gif_is_counted_by_six_frames_and_a_quarter_of_them_all():
    """Writing one holds up to 26 bytes a pixel of a single frame, while it
    is compared with the one before, and one and a quarter of every frame,
    which the writer keeps to the end. Many small frames are cheap; two
    large ones are not."""
    film = _frames("GIF", 3)
    # 6 × 1,200 + 3,600 ÷ 4 = 8,100
    assert image_service.check_pixels(io.BytesIO(film), 8100) == (40, 30, 3)
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.check_pixels(io.BytesIO(film), 8099)
    assert str(refused.value) == (
        "This picture is 40 × 30 pixels in 3 frames, 3,600 pixels in all. "
        "At 40 × 30 an animated GIF may have 2 frames here."
    )
    # Where two frames of its size are already too many, the size is said.
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.check_pixels(io.BytesIO(film), 7200)
    assert str(refused.value) == (
        "This picture is 40 × 30 pixels in 3 frames. "
        "The largest frame an animated GIF may have here is 1,107 pixels."
    )
    # A GIF of one frame is a still picture, counted once.
    assert image_service.check_pixels(io.BytesIO(_picture("GIF")), 40 * 30)


@pytest.mark.parametrize(
    "width, height, frames",
    [
        (480, 270, 60),  # an ordinary reaction GIF: 7.8 million in all
        (480, 270, 300),
        (480, 270, 362),  # the most frames at that size
        (220, 220, 1000),  # 48 million in all, in small frames
        (1180, 663, 40),
        (1851, 1041, 2),  # the largest two frames
    ],
)
def test_the_animated_gifs_that_are_taken(width, height, frames):
    assert _gif_taken(width, height, frames) == (width, height, frames)


def test_the_animated_gifs_that_are_refused_and_what_each_is_told():
    assert _gif_refused(480, 270, 363) == (
        "This picture is 480 × 270 pixels in 363 frames, 47.04 million pixels in "
        "all. At 480 × 270 an animated GIF may have 362 frames here."
    )
    assert _gif_refused(800, 600, 100) == (
        "This picture is 800 × 600 pixels in 100 frames, 48 million pixels in "
        "all. At 800 × 600 an animated GIF may have 80 frames here."
    )
    assert _gif_refused(1280, 720, 60) == (
        "This picture is 1280 × 720 pixels in 60 frames, 55.3 million pixels in "
        "all. At 1280 × 720 an animated GIF may have 30 frames here."
    )
    for width, height, frames in ((1920, 1080, 30), (1853, 1042, 2)):
        assert _gif_refused(width, height, frames) == (
            f"This picture is {width} × {height} pixels in {frames} frames. The "
            "largest frame an animated GIF may have here is 1.93 million pixels."
        )


def test_an_animated_gif_may_have_a_thousand_frames_and_no_more():
    """Each frame costs a few kilobytes however small it is, and 8 MB of
    file holds hundreds of thousands of frames of a few pixels each."""
    assert image_service.GIF_MAX_FRAMES == 1000
    assert _gif_taken(10, 10, 1000) == (10, 10, 1000)
    assert _gif_refused(10, 10, 1001) == (
        "This picture is 10 × 10 pixels in 1,001 frames, 100,100 pixels in all. "
        "At 10 × 10 an animated GIF may have 1,000 frames here."
    )


def test_a_480_by_270_gif_of_sixty_frames_is_taken_whole():
    """The real thing, decoded and written again: every frame comes out."""
    frames = [Image.new("RGB", (480, 270), (4 * n, 90, 160)) for n in range(60)]
    out = io.BytesIO()
    frames[0].save(
        out, format="GIF", save_all=True, append_images=frames[1:], duration=50
    )
    ext, clean = image_service.validate_and_reencode(out.getvalue(), max_pixels=PICTURE)
    assert ext == ".gif"
    with Image.open(io.BytesIO(clean)) as img:
        assert (img.size, img.n_frames) == ((480, 270), 60)


def test_a_gif_that_would_be_stored_too_large_is_refused_as_it_is_written(monkeypatch):
    """What is stored is written again from the decoded frames, and can come
    out larger than it went in. It is counted as it is written, and stopped
    at twice the upload cap."""
    assert image_service._GIF_OUTPUT_CAPS == 2
    film = _frames("GIF", 3)
    ext, clean = image_service.validate_and_reencode(
        film, max_bytes=len(film), max_pixels=PICTURE
    )
    assert len(clean) <= 2 * len(film)
    monkeypatch.setattr(image_service, "_GIF_OUTPUT_CAPS", 0)
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.validate_and_reencode(film, max_pixels=PICTURE)
    assert str(refused.value) == (
        "This animation would be stored as more than 0 MB. "
        "One with fewer frames, or smaller ones, will fit."
    )


def test_the_counter_has_no_descriptor_for_pillow_to_write_past():
    capped = image_service._Capped(io.BytesIO(), 10)
    assert not hasattr(capped, "fileno")
    assert capped.write(b"12345") == 5
    with pytest.raises(image_service.ImageTooLarge):
        capped.write(b"123456")


def test_a_webp_counts_four_times_and_says_what_would_be_taken():
    """Pillow's WebP decoder holds four copies of the picture while it
    works."""
    webp = _picture("WEBP")
    assert image_service.check_pixels(io.BytesIO(webp), 40 * 30 * 4)
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.check_pixels(io.BytesIO(webp), 40 * 30 * 4 - 4)
    assert str(refused.value) == (
        "This picture is 40 × 30 pixels, 1,200 pixels in all. "
        "The largest WebP picture taken here is 1,199 pixels. "
        "As an RGB JPEG or a PNG it may be 4,796 pixels. "
        "A JPEG of the same picture may be larger, up to 108 million pixels: "
        "it is made smaller as it is stored."
    )


def test_a_cmyk_jpeg_counts_twice():
    """It is held as it came and as RGB."""
    cmyk = _picture("JPEG", mode="CMYK")
    assert image_service.check_pixels(io.BytesIO(cmyk), 40 * 30 * 2) == (40, 30, 1)
    # Over its bound it was refused ("The largest CMYK picture taken here is
    # 1,199 pixels."). Since #1096 a JPEG over its bound is decoded smaller:
    # this one at half size, which is what the check now answers.
    assert image_service.check_pixels(io.BytesIO(cmyk), 40 * 30 * 2 - 2) == (20, 15, 1)
    # What cannot be decoded smaller is refused in the words it was: a map.
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.check_pixels(io.BytesIO(cmyk), 40 * 30 * 2 - 2, generous=True)
    assert "The largest CMYK picture taken here is 1,199 pixels." in str(refused.value)


def test_a_photograph_with_a_second_picture_behind_it_counts_once():
    """A phone's HDR photograph is a JPEG with a small gain map packed after
    it, and says it holds two pictures. Only the first is ever read; counted
    as two frames, every such photograph at 12 MP would be refused."""
    out = io.BytesIO()
    first = Image.new("RGB", (40, 30), (200, 40, 40))
    first.save(
        out, format="MPO", save_all=True, append_images=[Image.new("RGB", (20, 15))]
    )
    photo = out.getvalue()
    with Image.open(io.BytesIO(photo)) as img:
        assert img.n_frames == 2
    assert image_service.check_pixels(io.BytesIO(photo), 40 * 30) == (40, 30, 1)
    ext, clean = image_service.validate_and_reencode(photo, max_pixels=40 * 30)
    assert ext == ".jpg"
    with Image.open(io.BytesIO(clean)) as img:
        assert img.size == (40, 30) and getattr(img, "n_frames", 1) == 1


# ── Pillow's own limit never becomes a 500 ───────────────────────────────────


def test_pillows_warning_is_not_raised_where_warnings_are_errors(never_decoded):
    """Pillow warns past 89 MP. Under ``-W error`` that warning is an
    exception, and outside a ``try`` it would be a 500."""
    assert 12000 * 12000 > Image.MAX_IMAGE_PIXELS
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with pytest.raises(image_service.ImageTooLarge) as refused:
            image_service.validate_and_reencode(BOMB, max_pixels=PICTURE)
    assert str(refused.value) == BOMB_WORDS


def test_a_picture_pillow_will_not_open_is_refused_in_words(never_decoded):
    """Past 178 MP Pillow raises instead of warning, before the size can be
    asked. The refusal is the app's, with no size it does not know."""
    huge = _declares(16000, 16000)
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.validate_and_reencode(huge, max_pixels=PICTURE)
    assert str(refused.value) == (
        "This picture has more than 178.96 million pixels, "
        "which is more than this server opens."
    )


# ── No caller can skip it ────────────────────────────────────────────────────


def test_the_validator_will_not_run_without_a_bound():
    bound = inspect.signature(image_service.validate_and_reencode).parameters[
        "max_pixels"
    ]
    assert bound.kind is inspect.Parameter.KEYWORD_ONLY
    assert bound.default is inspect.Parameter.empty
    with pytest.raises(TypeError):
        image_service.validate_and_reencode(_picture("PNG"))


def test_every_caller_names_its_bound_and_none_reaches_past_the_check():
    """Read from the source: every call of the validator in the app passes
    ``max_pixels``, and nothing but the validator calls the decode."""
    app_dir = Path(image_service.__file__).resolve().parents[1]
    callers: dict[str, list[str]] = {}
    for path in sorted(app_dir.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        if "_reencode" not in source:
            continue  # neither name can be called here
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            where = f"{path.relative_to(app_dir)}:{node.lineno}"
            if name == "_reencode":
                assert path.name == "image_service.py", where
            if name == "validate_and_reencode":
                given = [k.arg for k in node.keywords]
                assert "max_pixels" in given, where
                bound = next(k.value for k in node.keywords if k.arg == "max_pixels")
                callers.setdefault(ast.unparse(bound), []).append(where)
    # A page's picture and a Foundry portrait share ``stage_picture`` (#1428,
    # #1598), and an attachment is checked by the same bound; a map by the
    # map's, in the worker.
    assert sorted(callers) == [
        "PICTURE_MAX_PIXELS",
        "image_service.MAP_MAX_PIXELS",
        "image_service.PICTURE_MAX_PIXELS",
    ]
    assert sum(len(v) for v in callers.values()) == 3, callers
    assert len(callers["PICTURE_MAX_PIXELS"]) == 1, callers


def test_each_way_in_is_bounded_before_it_decodes(tmp_path, monkeypatch, never_decoded):
    """A page's picture (uploaded, fetched from a web address or imported:
    all three end in ``_validate_and_save``), an attachment, and a map."""
    monkeypatch.setattr(files_service.settings, "media_root", str(tmp_path))
    import uuid

    cid, eid = uuid.uuid4(), uuid.uuid4()
    for save in (
        image_service.save_uploaded_image,
        image_service.restore_exported_image,
        image_service._validate_and_save,
    ):
        with pytest.raises(image_service.ImageTooLarge):
            save(BOMB, cid, eid)
    with pytest.raises(files_service.MapTooLarge) as refused:
        files_service.save_attachment(BOMB, cid)
    assert str(refused.value) == BOMB_WORDS
    with pytest.raises(files_service.MapTooLarge) as refused:
        files_service.save_map_image(BOMB, cid, eid)
    assert str(refused.value) == BOMB_MAP_WORDS
    with pytest.raises(files_service.MapTooLarge):
        files_service.check_imported_image(BOMB)
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []


def test_a_map_may_be_larger_than_a_picture_and_no_larger_than_a_map(tmp_path):
    fits = tmp_path / "fits"
    fits.write_bytes(_declares(8192, 6144))
    assert files_service.map_picture_size(fits) == (8192, 6144)
    over = tmp_path / "over"
    over.write_bytes(_declares(8192, 6145))
    with pytest.raises(files_service.MapTooLarge) as refused:
        files_service.map_picture_size(over)
    assert str(refused.value) == (
        "This picture is 8192 × 6145 pixels, 50.34 million pixels in all. "
        "The largest picture taken here is 50.33 million pixels."
    )


# ── What comes out ───────────────────────────────────────────────────────────


def test_one_decoded_copy_is_held_not_two(monkeypatch):
    """``save`` copies a picture it has not loaded: Pillow counts one as
    read-only until it is. Loaded first, it is not copied, and a second copy
    is the difference between fitting beside a warm backend and not."""
    copies = []
    real = Image.Image._copy
    monkeypatch.setattr(
        Image.Image, "_copy", lambda self: copies.append(self.size) or real(self)
    )
    converts = []
    real_convert = Image.Image.convert
    monkeypatch.setattr(
        Image.Image,
        "convert",
        lambda self, *a, **k: converts.append(self.mode) or real_convert(self, *a, **k),
    )
    for fmt in ("PNG", "JPEG", "WEBP"):
        image_service.validate_and_reencode(_picture(fmt), max_pixels=PICTURE)
    assert copies == []
    # An RGB JPEG is not converted to RGB, which made a second copy.
    assert converts == []


def test_a_cmyk_jpeg_still_comes_out_as_rgb():
    ext, clean = image_service.validate_and_reencode(
        _picture("JPEG", mode="CMYK"), max_pixels=PICTURE
    )
    with Image.open(io.BytesIO(clean)) as img:
        assert (ext, img.mode, img.size) == (".jpg", "RGB", (40, 30))


def test_a_grey_jpeg_stays_grey():
    ext, clean = image_service.validate_and_reencode(
        _picture("JPEG", mode="L"), max_pixels=PICTURE
    )
    with Image.open(io.BytesIO(clean)) as img:
        assert (ext, img.mode) == (".jpg", "L")


def test_an_animation_keeps_its_frames_and_their_timing():
    frames = [Image.new("RGB", (40, 30), (60 * n, 90, 160)) for n in range(4)]
    out = io.BytesIO()
    frames[0].save(
        out, format="GIF", save_all=True, append_images=frames[1:], duration=120
    )
    ext, clean = image_service.validate_and_reencode(out.getvalue(), max_pixels=PICTURE)
    assert ext == ".gif"
    with Image.open(io.BytesIO(clean)) as img:
        assert img.n_frames == 4 and img.size == (40, 30)
        assert img.info["duration"] == 120 and img.info.get("loop") == 0


@pytest.mark.parametrize(
    "name, kw, mode, ext, fmt",
    [
        ("a photograph", {"quality": 80}, "RGB", ".jpg", "JPEG"),
        ("one stored without loss", {"lossless": True}, "RGB", ".png", "PNG"),
        ("one with transparency", {"quality": 80}, "RGBA", ".png", "PNG"),
    ],
)
def test_a_webp_comes_out_as_a_jpeg_or_a_png(name, kw, mode, ext, fmt):
    """Encoding a WebP took up to 35 bytes a pixel, and how much depended on
    what was in the picture. The JPEG and PNG encoders take nothing to speak
    of. A photograph becomes a JPEG; one stored without loss, or with
    transparency, becomes a PNG and loses nothing."""
    out = io.BytesIO()
    Image.new(mode, (40, 30), (200, 40, 40, 90)[: len(mode)]).save(
        out, format="WEBP", **kw
    )
    got, clean = image_service.validate_and_reencode(out.getvalue(), max_pixels=PICTURE)
    assert got == ext
    with Image.open(io.BytesIO(clean)) as img:
        assert (img.format, img.mode, img.size) == (fmt, mode, (40, 30))
        if mode == "RGBA":
            assert img.getpixel((5, 5))[3] == 90


def test_pillows_webp_decoder_is_still_the_one_that_was_measured():
    """The WebP weight is what Pillow 12's decoder costs. If this fails after
    an upgrade, measure it again before changing the number."""
    assert image_service._WEBP_WEIGHT == 4
    with Image.open(io.BytesIO(_picture("WEBP"))) as img:
        assert type(img).__name__ == "WebPImageFile"


# ── Each route ───────────────────────────────────────────────────────────────


def _base(world) -> str:
    return f"/api/campaigns/{world.campaign.id}"


async def _a_map(db, world) -> Map:
    atlas = Atlas(campaign_id=world.campaign.id, name="The Amber Coast")
    db.add(atlas)
    await db.flush()
    m = Map(campaign_id=world.campaign.id, atlas_id=atlas.id, name="The coast road")
    db.add(m)
    await db.commit()
    return m


def _stored(media_root: Path) -> list[Path]:
    return sorted(p for p in media_root.rglob("*") if p.is_file())


async def test_a_page_picture_declaring_a_huge_size_is_a_422(
    api, world, media_root, never_decoded
):
    response = await api(
        "dana",
        "POST",
        f"{_base(world)}/lore/{world.article.id}/image",
        files={"file": ("p.png", BOMB, "image/png")},
    )
    assert response.status_code == 422, response.text
    assert response.json() == {"detail": BOMB_WORDS}
    assert _stored(media_root) == []


async def test_an_attachment_declaring_a_huge_size_is_a_422(
    api, world, media_root, never_decoded
):
    response = await api(
        "dana",
        "POST",
        f"{_base(world)}/lore/{world.article.id}/attachments",
        files={"file": ("p.png", BOMB, "image/png")},
    )
    assert response.status_code == 422, response.text
    assert response.json() == {"detail": BOMB_WORDS}
    assert _stored(media_root) == []


async def test_a_map_picture_declaring_a_huge_size_is_a_422(
    api, world, db, media_root, queued, never_decoded
):
    m = await _a_map(db, world)
    response = await api(
        "dana",
        "POST",
        f"{_base(world)}/maps/{m.id}/image",
        files={"file": ("m.png", BOMB, "image/png")},
    )
    assert response.status_code == 422, response.text
    assert response.json() == {"detail": BOMB_MAP_WORDS}
    # Nothing was left for the worker, and the worker was not asked.
    assert _stored(media_root) == [] and queued == []
    after = (await api("dana", "GET", f"{_base(world)}/maps/{m.id}")).json()
    assert (after["has_image"], after["tiles_status"]) == (False, "none")


async def test_a_picture_from_a_web_address_declaring_a_huge_size_is_a_422(
    api, world, media_root, never_decoded, monkeypatch
):
    """The fetch is the server's; the bytes go through the same check."""

    async def fetched(url, campaign_id, entry_id):
        return image_service._validate_and_save(BOMB, campaign_id, entry_id)

    monkeypatch.setattr(image_service, "import_image_from_url", fetched)
    response = await api(
        "dana",
        "POST",
        f"{_base(world)}/lore/{world.article.id}/image/from-url",
        json={"url": "https://example.test/p.png"},
    )
    assert response.status_code == 422, response.text
    assert response.json() == {"detail": BOMB_WORDS}


async def test_a_4032_by_3024_photograph_is_accepted_as_a_pages_picture(
    api, world, media_root
):
    response = await api(
        "dana",
        "POST",
        f"{_base(world)}/lore/{world.article.id}/image",
        files={"file": ("p.jpg", _picture("JPEG", (4032, 3024)), "image/jpeg")},
    )
    assert response.status_code == 200, response.text
    (stored,) = _stored(media_root)
    with Image.open(stored) as img:
        assert img.size == (4032, 3024)


@pytest.mark.parametrize("route", ["image", "attachments"])
async def test_an_upload_over_the_size_cap_is_refused_before_it_is_read(
    api, world, media_root, monkeypatch, route
):
    """The proxy lets 110 MB through to every route, for a map's sake. A
    route that read all of it to find it was over 8 MB had held all of it."""
    from starlette.datastructures import UploadFile

    monkeypatch.setattr(files_service.settings, "media_max_upload_bytes", 100)

    async def read(self, size=-1):
        pytest.fail("the upload was read into memory")

    monkeypatch.setattr(UploadFile, "read", read)
    response = await api(
        "dana",
        "POST",
        f"{_base(world)}/lore/{world.article.id}/{route}",
        files={"file": ("p.png", _picture("PNG", (200, 200)), "image/png")},
    )
    assert response.status_code == 422, response.text
    assert "exceeds maximum size of 0 MB" in response.json()["detail"]


# ── A GIF frame larger than the screen (#1078 fix 1, HIGH) ───────────────────
#
# Pillow sizes a GIF from its logical screen at open, but grows the image to a
# frame that reaches past the screen and allocates at that larger size on
# decode. A 48 KB file whose screen is 1x1 and whose later frame is 8000x8000
# reported (1, 1, 2) to the header check and peaked over 1 GB on decode. The
# frame extents are now walked in the raw bytes before anything is decoded.


def _gif_with_frames(screen, frames) -> bytes:
    """A GIF of *screen* ``(w, h)`` whose image descriptors are *frames*, each
    ``(x, y, w, h)``, with a few bytes of LZW data that is never a picture of
    the frame's size. Hand-built so a frame can be made to reach past the
    screen, which Pillow itself will not write."""
    out = (
        b"GIF89a"
        + struct.pack("<HHBBB", screen[0], screen[1], 0x80, 0, 0)
        + b"\x00\x00\x00\xff\xff\xff"
    )
    for x, y, w, h in frames:
        out += b"\x2c" + struct.pack("<HHHHB", x, y, w, h, 0) + b"\x02\x02\x44\x01\x00"
    return out + b"\x3b"


HOSTILE_GIFS = {
    "a later frame far larger than the screen": _gif_with_frames(
        (1, 1), [(0, 0, 1, 1), (0, 0, 8000, 8000)]
    ),
    "a later frame of 13000x13000": _gif_with_frames(
        (1, 1), [(0, 0, 1, 1), (0, 0, 13000, 13000)]
    ),
    "a first frame past the screen": _gif_with_frames((1, 1), [(0, 0, 13000, 13000)]),
    "a frame placed past the screen edge": _gif_with_frames(
        (10, 10), [(0, 0, 10, 10), (5, 5, 10, 10)]
    ),
}


@pytest.mark.parametrize("name", HOSTILE_GIFS)
def test_a_gif_frame_past_the_screen_is_refused_before_any_decode(name, never_decoded):
    data = HOSTILE_GIFS[name]
    assert len(data) < 64 * 1024
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.check_pixels(io.BytesIO(data), PICTURE)
    assert "frame larger than the picture itself" in str(refused.value)
    # The whole pipeline refuses it too, and never reaches the decode.
    with pytest.raises(image_service.ImageTooLarge):
        image_service.validate_and_reencode(data, max_pixels=PICTURE)


@pytest.mark.parametrize("name", HOSTILE_GIFS)
def test_a_gif_frame_past_the_screen_is_refused_in_the_import(name):
    # ``check_imported_image`` guards a page's picture and an attachment in an
    # import; it must refuse the same files, as ``MapTooLarge``.
    with pytest.raises(files_service.MapTooLarge):
        files_service.check_imported_image(HOSTILE_GIFS[name])


def test_an_honest_optimised_gif_with_small_later_frames_is_taken():
    """The common optimised case: a full first frame, then small frames that
    change only part of the screen. Every frame is within the screen."""
    first = Image.new("P", (400, 300), 5)
    small = [Image.new("P", (120, 90), i + 1) for i in range(8)]
    out = io.BytesIO()
    first.save(out, format="GIF", save_all=True, append_images=small, duration=50)
    ext, clean = image_service.validate_and_reencode(out.getvalue(), max_pixels=PICTURE)
    assert ext == ".gif"
    with Image.open(io.BytesIO(clean)) as img:
        assert img.size == (400, 300)


def test_the_gif_frame_walk_is_bounded_by_the_frame_cap(never_decoded):
    """A file claiming a vast number of frames is walked no further than the
    cap: it is refused for its frame count, not walked to the end."""
    data = _gif_with_frames((1, 1), [(0, 0, 1, 1)] * 5000)
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.check_pixels(io.BytesIO(data), PICTURE)
    assert "may have 1,000 frames here" in str(refused.value)


# ── A progressive JPEG costs more (#1078 fix 2, MEDIUM) ──────────────────────


def _jpeg(size, *, progressive=False, subsampling=0, mode="RGB", colour=(10, 200, 30)):
    out = io.BytesIO()
    Image.new(mode, size, colour[: len(mode)]).save(
        out, format="JPEG", quality=95, progressive=progressive, subsampling=subsampling
    )
    return out.getvalue()


def test_a_progressive_jpeg_counts_twice_in_the_backend():
    """It holds the whole image as coefficients and decodes in passes, about
    2.4x a baseline. Weighted so the worst accepted fits beside a warm
    backend; a baseline of the same size is still taken."""
    assert image_service._JPEG_PROGRESSIVE_WEIGHT == 2
    big = (3200, 2400)  # 7.68 million: inside the bound as a baseline
    assert image_service.check_pixels(io.BytesIO(_jpeg(big)), PICTURE) == (*big, 1)
    # It was refused ("The largest progressive JPEG taken here is 6.27
    # million pixels. As a baseline JPEG it may be 12.53 million pixels.").
    # Since #1096 one over its bound is decoded at half size, up to a ceiling
    # of its own (5/7 of the bound), and past that it is refused.
    assert image_service.check_pixels(
        io.BytesIO(_jpeg(big, progressive=True)), PICTURE
    ) == (1600, 1200, 1)
    huge = (3600, 2700)  # 9.72 million: past the ceiling, inside the bound
    assert image_service.check_pixels(io.BytesIO(_jpeg(huge)), PICTURE) == (*huge, 1)
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.check_pixels(io.BytesIO(_jpeg(huge, progressive=True)), PICTURE)
    assert str(refused.value) == (
        "This picture is 3600 x 2700 pixels, 9.72 million pixels in all. "
        "The largest progressive JPEG taken here is 8.95 million pixels. "
        "As a baseline JPEG it may be 108 million pixels."
    ).replace(" x ", " × ")


def test_a_progressive_jpeg_is_not_weighted_for_a_map():
    """A map is decoded in the worker (1 GB), where a progressive 4:4:4 at the
    map bound fits, so it is taken."""
    big = (6000, 4000)  # 24 million: over the picture bound, inside the map's
    assert image_service.check_pixels(
        io.BytesIO(_jpeg(big, progressive=True)), MAP, generous=True
    ) == (*big, 1)


def test_a_4032_by_3024_baseline_photo_is_still_taken():
    photo = _jpeg((4032, 3024))
    assert image_service.check_pixels(io.BytesIO(photo), PICTURE) == (4032, 3024, 1)
    ext, _ = image_service.validate_and_reencode(photo, max_pixels=PICTURE)
    assert ext == ".jpg"


def test_a_jpeg_with_too_many_scans_is_refused(never_decoded):
    """A crafted JPEG with hundreds of scans is slow however few its pixels.
    The scans are counted from the raw bytes and capped."""
    assert image_service._JPEG_MAX_SCANS == 32
    base = bytearray(_jpeg((40, 30), progressive=True))
    # Splice extra SOS marker segments (FF DA, length 2) before the EOI.
    extra = b"\xff\xda\x00\x02"
    hostile = bytes(base[:-2]) + extra * 40 + b"\xff\xd9"
    _prog, scans = image_service._jpeg_profile(hostile)
    assert scans > image_service._JPEG_MAX_SCANS
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.check_pixels(io.BytesIO(hostile), PICTURE)
    assert "more than 32 scans" in str(refused.value)


def test_a_normal_progressive_jpeg_has_few_scans():
    prog, scans = image_service._jpeg_profile(_jpeg((400, 300), progressive=True))
    assert prog is True and 1 < scans <= image_service._JPEG_MAX_SCANS
    prog, scans = image_service._jpeg_profile(_jpeg((400, 300)))
    assert prog is False and scans == 1


def _jpeg_markers(frame: int, components: int, scans: list[int]) -> bytes:
    """A JPEG's markers alone: one frame of *components*, then a scan for
    each entry of *scans* carrying that many components. Enough for the
    walk, which decodes nothing."""
    out = b"\xff\xd8"
    sof = b"\x08" + struct.pack(">HH", 30, 40) + bytes([components])
    sof += b"".join(bytes([i + 1, 0x11, 0]) for i in range(components))
    out += bytes([0xFF, frame]) + struct.pack(">H", len(sof) + 2) + sof
    for carried in scans:
        sos = bytes([carried]) + b"".join(bytes([i + 1, 0]) for i in range(carried))
        sos += b"\x00\x3f\x00"
        out += b"\xff\xda" + struct.pack(">H", len(sos) + 2) + sos + b"\x12\x34"
    return out + b"\xff\xd9"


@pytest.mark.parametrize(
    "frame, components, scans, heavy",
    [
        (0xC0, 3, [3], False),  # baseline, one scan of everything
        (0xC0, 1, [1], False),  # baseline greyscale
        (0xC1, 3, [3], False),  # extended sequential
        (0xC2, 3, [3], True),  # progressive
        (0xC6, 3, [3], True),  # differential progressive
        (0xCA, 3, [3], True),  # progressive, arithmetic-coded
        (0xCE, 3, [3], True),  # differential progressive, arithmetic-coded
        (0xC0, 3, [1], True),  # sequential, but its one scan is one component
        (0xC0, 3, [1, 1, 1], True),  # sequential, a scan for each component
        (0xC9, 3, [3, 3], True),  # more than one scan of any kind
    ],
)
def test_every_jpeg_libjpeg_buffers_whole_counts_as_progressive(
    frame, components, scans, heavy
):
    """What costs the memory is libjpeg holding the whole picture's
    coefficients, and it does that for more than the SOF2 frame: for every
    progressive frame type, and for a sequential file whose scans do not
    each carry every component."""
    prog, counted = image_service._jpeg_profile(_jpeg_markers(frame, components, scans))
    assert counted == len(scans)
    assert prog is heavy


# ── Metadata is stripped on every path (#1078) ───────────────────────────────


def _exif_with_gps():
    ex = Image.Exif()
    ex[0x010E] = "SECRET DESCRIPTION"
    ex[ExifTags.IFD.GPSInfo] = {
        1: "N",
        2: (51.0, 30.0, 0.0),
        3: "W",
        4: (0.0, 7.0, 0.0),
    }
    return ex


def _no_metadata(clean: bytes):
    with Image.open(io.BytesIO(clean)) as img:
        info = img.info
        exif = img.getexif()
        gps = exif.get_ifd(ExifTags.IFD.GPSInfo) if exif else {}
    assert not gps, "GPS survived"
    assert not exif, "EXIF survived"
    assert "xmp" not in info, "XMP survived"
    assert "icc_profile" not in info, "ICC survived"
    assert not info.get("comment"), "a comment survived"
    assert not any(
        isinstance(v, str) and "HIDDEN" in v for v in info.values()
    ), "a text chunk survived"


def test_a_jpeg_keeps_no_gps_comment_or_other_metadata():
    out = io.BytesIO()
    Image.new("RGB", (64, 48), (3, 4, 5)).save(
        out, "JPEG", exif=_exif_with_gps(), comment=b"HIDDEN", xmp=b"<x>HIDDEN</x>"
    )
    _, clean = image_service.validate_and_reencode(out.getvalue(), max_pixels=PICTURE)
    _no_metadata(clean)


def test_a_png_keeps_no_gps_text_or_other_metadata():
    meta = PngImagePlugin.PngInfo()
    meta.add_text("Author", "HIDDEN PERSON")
    out = io.BytesIO()
    Image.new("RGB", (64, 48), (3, 4, 5)).save(
        out, "PNG", pnginfo=meta, exif=_exif_with_gps()
    )
    _, clean = image_service.validate_and_reencode(out.getvalue(), max_pixels=PICTURE)
    _no_metadata(clean)


def test_a_gif_keeps_no_comment():
    out = io.BytesIO()
    Image.new("P", (64, 48), 3).save(out, "GIF", comment=b"HIDDEN GIF COMMENT")
    _, clean = image_service.validate_and_reencode(out.getvalue(), max_pixels=PICTURE)
    _no_metadata(clean)


@pytest.mark.parametrize("mode, kw", [("RGB", {}), ("RGBA", {"lossless": True})])
def test_a_webp_keeps_no_gps_when_turned_into_a_jpeg_or_png(mode, kw):
    out = io.BytesIO()
    Image.new(mode, (64, 48), (3, 4, 5, 200)[: len(mode)]).save(
        out, "WEBP", exif=_exif_with_gps(), xmp=b"<x>HIDDEN</x>", **kw
    )
    _, clean = image_service.validate_and_reencode(out.getvalue(), max_pixels=PICTURE)
    _no_metadata(clean)


# ── The decode is off the event loop (#1078 fix 5) ───────────────────────────


async def test_the_event_loop_keeps_serving_while_a_decode_is_in_flight(
    api, world, monkeypatch
):
    """A page picture is decoded on a dedicated thread, so the loop answers
    other requests meanwhile. Before #1078 the decode ran on the loop and a
    held lock froze the whole process, health checks included."""
    import asyncio
    import threading

    release = threading.Event()
    started = threading.Event()
    real = image_service._reencode

    def blocking(data, mime, limit):
        started.set()
        release.wait(10)
        return real(data, mime, limit)

    monkeypatch.setattr(image_service, "_reencode", blocking)
    upload = asyncio.create_task(
        api(
            "dana",
            "POST",
            f"{_base(world)}/lore/{world.article.id}/image",
            files={"file": ("p.png", _picture("PNG"), "image/png")},
        )
    )
    try:
        for _ in range(200):
            if started.is_set():
                break
            await asyncio.sleep(0.02)
        assert started.is_set(), "the decode never started on its thread"
        # The loop must still answer while the decode blocks.
        quick = await asyncio.wait_for(api("dana", "GET", "/api/me"), timeout=3)
        assert quick.status_code == 200
    finally:
        release.set()
    done = await asyncio.wait_for(upload, timeout=10)
    assert done.status_code == 200


async def test_decodes_share_one_reused_thread():
    """One dedicated worker, not a pool: PR 1072 found a pooled thread keeps
    about 17 MB in its arena, so a pool ratchets RSS up per thread."""
    import threading

    assert image_service._pictures_pool()._max_workers == 1
    names = set()

    def who():
        return threading.current_thread().name

    for _ in range(3):
        names.add(await image_service.run_off_loop(who))
    assert len(names) == 1 and next(iter(names)).startswith("qb-image")
