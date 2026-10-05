"""A JPEG too large for the server is made smaller on the way in (#1096).

Until #1096 a page's picture or an image attachment over the bound
(4080×3072) was refused, which is what a phone's 24 or 48 MP photograph is.
libjpeg can decode a JPEG at a half, a quarter or an eighth of its size while
it reads it, so such a picture never has to be held at full size: it is
decoded at the largest of those scales that is within the bound, and that is
stored.

These hold in place what makes that safe:

* the full-size picture is never decoded, and a file is refused, not decoded
  at full size, if the scaled decode does not take;
* each kind of JPEG has a ceiling in header pixels, asked before anything is
  decoded: a baseline one costs what it comes out as, a progressive one is
  held whole as coefficients whatever the scale;
* only a frame libjpeg scales is asked to be scaled. Pillow does not check
  the rows libjpeg hands it against the size it expects, and libjpeg does not
  scale a lossless JPEG;
* a picture within the bound is stored byte for byte as it was before;
* nothing but a JPEG is made smaller, and a map never is.

Most of the pictures here are small ones held against a small bound: the
arithmetic is the same, and one 24 MP photograph below is the real thing.
"""

from __future__ import annotations

import io
import struct

import pytest
from PIL import Image, JpegImagePlugin

from app.services import files_service, image_service

PICTURE = image_service.PICTURE_MAX_PIXELS
NOT_SMALLER = (
    "This picture is larger than this server keeps, and it could not be made "
    "smaller on the way in. A smaller copy of it will be taken."
)
MAP = image_service.MAP_MAX_PIXELS
CEILING = image_service.JPEG_SHRINK_MAX_PIXELS


# ── Builders ─────────────────────────────────────────────────────────────────


def _jpeg(size, *, mode="RGB", orientation=None, comment=None, **kw) -> bytes:
    """A JPEG whose four quarters are four colours, so that which way up it
    is can be read back from its corners."""
    width, height = size
    img = Image.new("RGB", size, (220, 30, 30))  # top left: red
    img.paste((30, 200, 30), (width // 2, 0, width, height // 2))  # top right
    img.paste((30, 30, 220), (0, height // 2, width // 2, height))  # bottom left
    img.paste((230, 230, 40), (width // 2, height // 2, width, height))
    if mode != "RGB":
        img = img.convert(mode)
    if orientation is not None:
        exif = Image.Exif()
        exif[0x0112] = orientation
        exif[0x010F] = "A camera maker"
        kw["exif"] = exif.tobytes()
    if comment is not None:
        kw["comment"] = comment
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=kw.pop("quality", 85), **kw)
    return out.getvalue()


def _declares(data: bytes, width: int, height: int) -> bytes:
    """The JPEG *data* with the size in its frame header changed to *width* ×
    *height*: a few hundred bytes that say they are a picture of any size.
    Its scan is the small picture's, so anything that decodes it fails."""
    at = 2
    while at < len(data):
        assert data[at] == 0xFF
        marker = data[at + 1]
        length = (data[at + 2] << 8) | data[at + 3]
        if marker in image_service._JPEG_FRAMES:
            return data[: at + 5] + struct.pack(">HH", height, width) + data[at + 9 :]
        at += 2 + length
    raise AssertionError("no frame")


def _markers(frame: int, components: int, scans: list[int], size=(40, 30)) -> bytes:
    """A JPEG's markers alone: one frame of *components*, then a scan for
    each entry of *scans* carrying that many. Enough for the header to read
    and for the walk, which decodes nothing."""
    out = b"\xff\xd8"
    sof = b"\x08" + struct.pack(">HH", size[1], size[0]) + bytes([components])
    sof += b"".join(bytes([i + 1, 0x11, 0]) for i in range(components))
    out += bytes([0xFF, frame]) + struct.pack(">H", len(sof) + 2) + sof
    for carried in scans:
        sos = bytes([carried]) + b"".join(bytes([i + 1, 0]) for i in range(carried))
        sos += b"\x00\x3f\x00"
        out += b"\xff\xda" + struct.pack(">H", len(sos) + 2) + sos + b"\x12\x34"
    return out + b"\xff\xd9"


def _corners(img) -> list[str]:
    """Top left, top right, bottom left, bottom right, by name."""
    rgb = img.convert("RGB")
    width, height = rgb.size

    def name(x, y):
        r, g, b = rgb.getpixel((x, y))
        if r > 150 and g > 150:
            return "yellow"
        return "red" if r > 150 else "green" if g > 150 else "blue"

    edge_x, edge_y = width // 8, height // 8
    return [
        name(edge_x, edge_y),
        name(width - edge_x, edge_y),
        name(edge_x, height - edge_y),
        name(width - edge_x, height - edge_y),
    ]


def _no_metadata(clean: bytes) -> None:
    with Image.open(io.BytesIO(clean)) as img:
        info = dict(img.info)
        assert not img.getexif()
    for key in ("exif", "comment", "icc_profile", "xmp", "photoshop", "dpi"):
        assert key not in info, key
    assert b"Exif" not in clean and b"A camera maker" not in clean


@pytest.fixture
def never_decoded(monkeypatch):
    """Fail the test if a picture gets as far as being decoded."""
    monkeypatch.setattr(
        image_service,
        "_reencode",
        lambda *a, **k: pytest.fail("the picture was decoded"),
    )


@pytest.fixture
def loads(monkeypatch):
    """The size each JPEG had at the moment its pixels were decoded."""
    seen: list[tuple[int, int]] = []
    real = JpegImagePlugin.JpegImageFile.load

    def load(self, *a, **k):
        if self._im is None:
            seen.append(self.size)
        return real(self, *a, **k)

    monkeypatch.setattr(JpegImagePlugin.JpegImageFile, "load", load)
    return seen


# ── The real thing ───────────────────────────────────────────────────────────


def test_a_24_megapixel_photograph_is_stored_smaller_upright_and_bare(loads):
    """A phone's 24 MP photograph, held landscape with the tag that says
    "turn me" (Orientation 6): it was refused, and now it is stored at half
    its size each way, turned, with nothing of its metadata."""
    size = (5712, 4284)
    assert size[0] * size[1] > PICTURE
    photo = _jpeg(size, orientation=6, comment=b"where it was taken")
    # What it is told at the header: the size it will be stored at, turned.
    assert image_service.check_pixels(io.BytesIO(photo), PICTURE) == (2142, 2856, 1)

    ext, clean = image_service.validate_and_reencode(photo, max_pixels=PICTURE)

    assert ext == ".jpg"
    with Image.open(io.BytesIO(clean)) as img:
        assert img.format == "JPEG" and img.mode == "RGB"
        assert img.size == (2142, 2856)
        assert img.size[0] * img.size[1] <= PICTURE
        # Orientation 6 is a quarter turn clockwise: what was the top left
        # (red) is the top right, and the bottom left (blue) the top left.
        assert _corners(img) == ["blue", "red", "yellow", "green"]
    _no_metadata(clean)
    # The 24 MP picture itself was never decoded: only the half-size one.
    assert loads and all(w * h <= PICTURE for w, h in loads), loads
    assert (2856, 2142) in loads and size not in loads


# ── The size it comes out at ─────────────────────────────────────────────────


@pytest.mark.parametrize(
    "size, bound, scale",
    [
        ((80, 60), 40 * 30, 2),  # exactly four times the bound: a half
        ((81, 61), 41 * 31, 2),  # odd sides round up, as libjpeg rounds
        ((81, 61), 41 * 31 - 1, 4),  # a half is a pixel over: a quarter
        ((160, 120), 40 * 30, 4),
        ((163, 121), 21 * 16, 8),
        ((320, 240), 40 * 30, 8),
        ((61, 81), 41 * 31, 2),  # portrait
    ],
)
def test_the_largest_scale_within_the_bound_is_the_one_used(size, bound, scale, loads):
    photo = _jpeg(size)
    want = (-(-size[0] // scale), -(-size[1] // scale))
    assert image_service._plan(io.BytesIO(photo), bound, False) == (*want, 1, scale)

    _ext, clean = image_service.validate_and_reencode(photo, max_pixels=bound)
    assert loads == [want]

    with Image.open(io.BytesIO(clean)) as img:
        assert img.size == want
        # Never over the bound, never larger than it came (no upscale), and
        # the shape kept to within a pixel.
        assert img.size[0] * img.size[1] <= bound
        assert img.size[0] < size[0] and img.size[1] < size[1]
        assert abs(img.size[0] - size[0] / scale) < 1
        assert abs(img.size[1] - size[1] / scale) < 1
        assert _corners(img) == ["red", "green", "blue", "yellow"]


def test_a_picture_too_large_for_an_eighth_is_refused(never_decoded):
    photo = _jpeg((328, 240))
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.validate_and_reencode(photo, max_pixels=40 * 30)
    assert "The largest picture taken here is 1,200 pixels." in str(refused.value)


@pytest.mark.parametrize("orientation", [1, 2, 3, 4, 5, 6, 7, 8])
def test_the_turn_is_made_after_the_shrink(orientation, monkeypatch):
    """So the turn costs what a picture within the bound costs: it is the
    small picture that is turned, never the large one."""
    turned: list[tuple[int, int]] = []
    real = image_service._upright
    monkeypatch.setattr(
        image_service,
        "_upright",
        lambda img, o: turned.append(img.size) or real(img, o),
    )
    photo = _jpeg((160, 120), orientation=orientation)
    _ext, clean = image_service.validate_and_reencode(photo, max_pixels=80 * 60)
    assert turned == [(80, 60)]
    with Image.open(io.BytesIO(clean)) as img:
        assert img.size == ((60, 80) if orientation >= 5 else (80, 60))
        # The same as turning the whole picture first would have given.
        with Image.open(io.BytesIO(_jpeg((160, 120)))) as whole:
            method = image_service._UPRIGHT_METHOD.get(orientation)
            want = whole.transpose(method) if method is not None else whole
            assert _corners(img) == _corners(want)
    _no_metadata(clean)


# ── The full-size picture is never decoded ───────────────────────────────────


def test_a_scaled_decode_that_does_not_take_is_refused_not_decoded_whole(
    monkeypatch, loads
):
    """``draft`` answers ``None`` whether or not it did anything. If it did
    not (a Pillow that changed, a decoder already configured), the picture is
    over the bound and must not be loaded as it is."""
    monkeypatch.setattr(
        JpegImagePlugin.JpegImageFile, "draft", lambda self, mode, size: None
    )
    with pytest.raises(image_service.ImageError) as refused:
        image_service.validate_and_reencode(_jpeg((80, 60)), max_pixels=40 * 30)
    assert str(refused.value) == NOT_SMALLER
    assert not isinstance(refused.value, image_service.ImageTooLarge)
    assert loads == []


def test_a_scaled_decode_at_another_scale_is_refused(monkeypatch, loads):
    real = JpegImagePlugin.JpegImageFile.draft
    monkeypatch.setattr(
        JpegImagePlugin.JpegImageFile,
        "draft",
        # Asked for a quarter, given a half.
        lambda self, mode, size: real(self, mode, (size[0] * 2, size[1] * 2)),
    )
    with pytest.raises(image_service.ImageError) as refused:
        image_service.validate_and_reencode(_jpeg((160, 120)), max_pixels=40 * 30)
    assert str(refused.value) == NOT_SMALLER
    assert loads == []


@pytest.mark.parametrize("left", [(1, 0), (), (4, 0), (2, 1)])
def test_a_scaled_decode_whose_decoder_was_not_set_is_refused(left, monkeypatch, loads):
    """The size Pillow reports is the size it *expects*. What libjpeg is
    told is the decoder's own setting, and Pillow does not hold the two
    together: an image whose size says "half" and whose decoder says "whole"
    would be handed whole rows for a half-size buffer. So the setting is
    checked as well as the size, and this is the test that fails if it is
    not: ``draft`` does everything it should, and then the setting is
    spoiled."""
    real = JpegImagePlugin.JpegImageFile.draft

    def draft(self, mode, size):
        real(self, mode, size)
        self.decoderconfig = left

    monkeypatch.setattr(JpegImagePlugin.JpegImageFile, "draft", draft)
    with pytest.raises(image_service.ImageError) as refused:
        image_service.validate_and_reencode(_jpeg((80, 60)), max_pixels=40 * 30)
    assert str(refused.value) == NOT_SMALLER
    assert loads == []


def test_only_a_jpeg_is_ever_asked_to_decode_smaller():
    out = io.BytesIO()
    Image.new("RGB", (80, 60)).save(out, format="PNG")
    with pytest.raises(image_service.ImageError) as refused:
        image_service._reencode(out.getvalue(), "image/png", 1 << 20, 2)
    assert str(refused.value) == NOT_SMALLER
    with Image.open(out) as png, pytest.raises(image_service.ImageError):
        image_service._decode_smaller(png, 2)
    with Image.open(io.BytesIO(_jpeg((80, 60)))) as jpeg:
        with pytest.raises(image_service.ImageError):
            image_service._decode_smaller(jpeg, 3)  # not a scale libjpeg has


def test_draft_reads_nothing_the_strip_removed(monkeypatch):
    """The scaled decode is of the stripped bytes: what Pillow is handed at
    every open has no EXIF and no comment, shrunk or not (#1087)."""
    opened: list[bytes] = []
    real = image_service.Image.open
    monkeypatch.setattr(
        image_service.Image,
        "open",
        lambda fp, *a, **k: opened.append(fp.getvalue()) or real(fp, *a, **k),
    )
    photo = _jpeg((80, 60), orientation=6, comment=b"a secret")
    assert b"A camera maker" in photo and b"a secret" in photo
    _ext, clean = image_service.validate_and_reencode(photo, max_pixels=40 * 30)
    assert len(opened) == 3  # the header, verify, and the decode
    for seen in opened:
        assert b"Exif" not in seen and b"a secret" not in seen
    with Image.open(io.BytesIO(clean)) as img:
        assert img.size == (30, 40)


# ── Within the bound nothing changes ─────────────────────────────────────────


@pytest.mark.parametrize(
    "size, kw",
    [
        ((4080, 3072), {}),  # exactly at the bound
        ((640, 480), {}),
        ((640, 480), {"progressive": True}),
        ((640, 480), {"mode": "CMYK"}),
        ((640, 480), {"mode": "L"}),
        ((640, 480), {"orientation": 6}),
    ],
)
def test_a_picture_within_the_bound_is_stored_byte_for_byte_as_before(
    size, kw, monkeypatch
):
    """Held against what the decode was before #1096, written out here: the
    stripped bytes opened, loaded, converted if CMYK, turned, and saved at
    quality 90. And ``draft`` is never asked."""
    monkeypatch.setattr(
        JpegImagePlugin.JpegImageFile,
        "draft",
        lambda *a, **k: pytest.fail("a picture within the bound was drafted"),
    )
    photo = _jpeg(size, **kw)
    assert image_service._plan(io.BytesIO(photo), PICTURE, False)[3] == 1

    ext, clean = image_service.validate_and_reencode(photo, max_pixels=PICTURE)

    stripped, orientation = image_service._sanitise(photo)
    before = Image.open(io.BytesIO(stripped))
    before.load()
    for key in image_service._STRIP_INFO:
        before.info.pop(key, None)
    if before.mode not in ("RGB", "L"):
        before = before.convert("RGB")
    before = image_service._upright(before, orientation)
    out = io.BytesIO()
    before.save(out, format="JPEG", quality=90, exif=b"")
    assert ext == ".jpg"
    assert clean == out.getvalue()


def test_the_decode_is_called_as_it_was_for_a_picture_within_the_bound(monkeypatch):
    """Three arguments and no more, so that anything standing in for the
    decode (a test, a wrapper) as it was before #1096 still does."""
    calls = []
    monkeypatch.setattr(
        image_service,
        "_reencode",
        lambda *a, **k: calls.append((len(a), k)) or ("", b""),
    )
    image_service.validate_and_reencode(_jpeg((40, 30)), max_pixels=40 * 30)
    image_service.validate_and_reencode(_jpeg((80, 60)), max_pixels=40 * 30)
    assert calls == [(3, {}), (4, {})]


# ── Each kind of JPEG has its ceiling, asked of the header ───────────────────


def test_the_ceilings_are_what_was_measured():
    assert CEILING == 12000 * 9000
    # A progressive JPEG: its coefficients whole and the picture at half
    # size, inside what the largest one held whole costs.
    assert image_service._progressive_ceiling(PICTURE, False) == PICTURE * 5 // 7
    assert image_service._progressive_ceiling(PICTURE, True) == PICTURE * 5 // 9
    assert image_service._JPEG_SCALES == (2, 4, 8)
    assert image_service._JPEG_SCALED_FRAMES == {0xC0, 0xC1, 0xC2}


@pytest.mark.parametrize(
    "size, stored",
    [
        ((5712, 4284), (2856, 2142)),  # 24 MP
        ((8064, 6048), (4032, 3024)),  # 48 MP
        ((8160, 6144), (4080, 3072)),  # four times the bound exactly
        ((8161, 6144), (2041, 1536)),  # a pixel past it: a quarter
        ((12000, 9000), (3000, 2250)),  # a 108 MP camera's: the ceiling
        ((4096, 3072), (2048, 1536)),  # a pixel-row over the bound
    ],
)
def test_a_baseline_jpeg_is_taken_up_to_the_ceiling(size, stored):
    header = _declares(_jpeg((40, 30)), *size)
    assert size[0] * size[1] <= CEILING
    assert image_service.check_pixels(io.BytesIO(header), PICTURE) == (*stored, 1)
    assert stored[0] * stored[1] <= PICTURE
    # And an import takes what an upload takes.
    files_service.check_imported_image(header)


def test_a_baseline_jpeg_past_the_ceiling_is_refused_before_it_is_decoded(
    never_decoded,
):
    header = _declares(_jpeg((40, 30)), 12000, 9001)
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.validate_and_reencode(header, max_pixels=PICTURE)
    assert str(refused.value) == (
        "This picture is 12000 × 9001 pixels, 108.01 million pixels in all. "
        "The largest JPEG taken here is 108 million pixels."
    )
    with pytest.raises(files_service.MapTooLarge):
        files_service.check_imported_image(header)


def test_a_progressive_jpeg_over_its_bound_is_decoded_at_half_size(loads):
    """Held whole it may have half the bound. Over that it is decoded at half
    size, which is all that fits beside its coefficients."""
    size = (3200, 2400)  # 7.68 million: over 6.27, under 8.95
    photo = _jpeg(size, progressive=True)
    assert image_service._jpeg_walk(photo)[0] is True
    assert image_service.check_pixels(io.BytesIO(photo), PICTURE) == (1600, 1200, 1)
    _ext, clean = image_service.validate_and_reencode(photo, max_pixels=PICTURE)
    assert loads == [(1600, 1200)]
    with Image.open(io.BytesIO(clean)) as img:
        assert img.size == (1600, 1200)
        assert _corners(img) == ["red", "green", "blue", "yellow"]


def test_a_progressive_jpeg_past_its_ceiling_is_refused_before_it_is_decoded(
    never_decoded,
):
    ceiling = PICTURE * 5 // 7
    assert 3456 * 2590 <= ceiling < 3456 * 2591
    small = _jpeg((40, 30), progressive=True)
    assert image_service.check_pixels(
        io.BytesIO(_declares(small, 3456, 2590)), PICTURE
    ) == (1728, 1295, 1)
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.validate_and_reencode(
            _declares(small, 3456, 2591), max_pixels=PICTURE
        )
    assert str(refused.value) == (
        "This picture is 3456 × 2591 pixels, 8.95 million pixels in all. "
        "The largest progressive JPEG taken here is 8.95 million pixels. "
        "As a baseline JPEG it may be 108 million pixels."
    )


@pytest.mark.parametrize("scans", [[1, 1, 1], [1]])
def test_a_multi_scan_sequential_jpeg_takes_the_progressive_path(scans, never_decoded):
    """libjpeg holds one whole too: its frame says baseline and its scans do
    not each carry every component."""
    inside = _markers(0xC0, 3, scans, (3456, 2590))
    assert image_service._jpeg_walk(inside) == (True, len(scans), 0xC0)
    assert image_service.check_pixels(io.BytesIO(inside), PICTURE) == (1728, 1295, 1)
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.check_pixels(
            io.BytesIO(_markers(0xC0, 3, scans, (3456, 2591))), PICTURE
        )
    assert "The largest progressive JPEG taken here is 8.95 million" in str(
        refused.value
    )


def test_a_cmyk_jpeg_over_its_bound_comes_out_smaller_and_rgb(loads):
    """Held twice, as it came and as RGB, so it is decoded to half the
    bound."""
    size = (3200, 2400)  # 7.68 million: over half the bound
    photo = _jpeg(size, mode="CMYK")
    assert image_service.check_pixels(io.BytesIO(photo), PICTURE) == (1600, 1200, 1)
    _ext, clean = image_service.validate_and_reencode(photo, max_pixels=PICTURE)
    assert loads == [(1600, 1200)]
    with Image.open(io.BytesIO(clean)) as img:
        assert img.mode == "RGB" and img.size == (1600, 1200)
        assert _corners(img) == ["red", "green", "blue", "yellow"]


def test_a_grey_jpeg_over_the_bound_comes_out_smaller_and_grey(loads):
    photo = _jpeg((80, 60), mode="L")
    _ext, clean = image_service.validate_and_reencode(photo, max_pixels=40 * 30)
    assert loads == [(40, 30)]
    with Image.open(io.BytesIO(clean)) as img:
        assert img.mode == "L" and img.size == (40, 30)


def test_a_cmyk_jpeg_is_decoded_to_half_the_bound_and_has_the_ceiling(never_decoded):
    small = _jpeg((40, 30), mode="CMYK")
    # 24 MP at a half is 6.1 million, inside half the bound.
    assert image_service.check_pixels(
        io.BytesIO(_declares(small, 5712, 4284)), PICTURE
    ) == (2856, 2142, 1)
    # 48 MP at a half is 12.2 million, twice what a CMYK one may be: a quarter.
    assert image_service.check_pixels(
        io.BytesIO(_declares(small, 8064, 6048)), PICTURE
    ) == (2016, 1512, 1)
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.validate_and_reencode(
            _declares(small, 12000, 9001), max_pixels=PICTURE
        )
    assert "The largest CMYK JPEG taken here is 108 million pixels." in str(
        refused.value
    )


def test_a_progressive_cmyk_jpeg_has_the_lowest_bound_and_ceiling(never_decoded):
    """Its coefficients are eight bytes a pixel, not six. Held whole at half
    the bound, as it was until #1096, it took +71 MB, more than any other
    picture taken. So it counts three times and is held whole only up to a
    third of the bound (+48 MB), and over that it is decoded at half size, up
    to five ninths of the bound."""
    ceiling = PICTURE * 5 // 9
    assert 3212 * 2167 <= ceiling < 3212 * 2168
    assert image_service._CMYK_PROGRESSIVE_WEIGHT == 3
    small = _jpeg((40, 30), mode="CMYK", progressive=True)
    whole = _declares(small, 2360, 1770)  # 4,177,200: just inside a third
    assert image_service._plan(io.BytesIO(whole), PICTURE, False) == (2360, 1770, 1, 1)
    over = _declares(small, 2361, 1770)
    assert image_service._plan(io.BytesIO(over), PICTURE, False) == (1181, 885, 1, 2)
    # Half the bound was held whole. Now it is decoded at half size.
    was_whole = _declares(small, 2890, 2168)
    assert image_service._plan(io.BytesIO(was_whole), PICTURE, False) == (
        1445,
        1084,
        1,
        2,
    )
    # A map is decoded in the worker and counts as it did.
    assert image_service._plan(io.BytesIO(was_whole), 2 * 2890 * 2168, True)[3] == 1
    halved = _declares(small, 3212, 2167)
    assert image_service._plan(io.BytesIO(halved), PICTURE, False) == (
        1606,
        1084,
        1,
        2,
    )
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.validate_and_reencode(
            _declares(small, 3212, 2168), max_pixels=PICTURE
        )
    assert str(refused.value) == (
        "This picture is 3212 × 2168 pixels, 6.96 million pixels in all. "
        "The largest progressive JPEG taken here is 6.96 million pixels. "
        "As a baseline JPEG it may be 108 million pixels."
    )


# ── Only a frame libjpeg scales is asked to be scaled ────────────────────────


@pytest.mark.parametrize(
    "frame",
    sorted(image_service._JPEG_FRAMES - image_service._JPEG_SCALED_FRAMES),
)
def test_a_frame_libjpeg_may_not_scale_is_refused_over_the_bound(frame, never_decoded):
    """Lossless above all (``SOF3``): libjpeg-turbo decodes it and ignores
    the scale, and Pillow would be handed full rows for a buffer it sized for
    scaled ones. So over the bound these are refused, as they always were."""
    assert image_service._jpeg_walk(_markers(frame, 3, [3]))[2] == frame
    over = _markers(frame, 3, [3], (5712, 4284))
    with pytest.raises(image_service.ImageTooLarge):
        image_service.validate_and_reencode(over, max_pixels=PICTURE)
    with pytest.raises(files_service.MapTooLarge):
        files_service.check_imported_image(over)


@pytest.mark.parametrize("frame", [0xC0, 0xC1, 0xC2])
def test_the_frames_libjpeg_scales(frame):
    over = _markers(frame, 3, [3], (5712, 4284) if frame != 0xC2 else (3200, 2400))
    assert image_service._plan(io.BytesIO(over), PICTURE, False)[3] == 2


def test_a_file_whose_frame_the_walk_did_not_settle_is_not_scaled():
    """Exactly one frame, and then a scan: anything else and the answer to
    "may this be decoded smaller" is no."""
    one = _markers(0xC0, 3, [3])
    assert image_service._jpeg_walk(one) == (False, 1, 0xC0)
    sof = one[2:21]
    assert sof[:2] == b"\xff\xc0" and one[21:23] == b"\xff\xda"
    # Two frames before the scan (a baseline one, then a lossless one).
    two = one[:2] + sof + sof.replace(b"\xff\xc0", b"\xff\xc3") + one[21:]
    assert image_service._jpeg_walk(two)[2] == 0
    # No scan at all: nothing opens it, and the walk says so.
    with pytest.raises(image_service.ImageError):
        image_service._jpeg_walk(one[:21] + b"\xff\xd9")
    # A frame only after the first scan.
    late = one[:2] + one[21:-2] + sof + b"\xff\xd9"
    assert image_service._jpeg_walk(late)[2] == 0
    # A marker with no length before the frame: refused, not stopped at.
    with pytest.raises(image_service.ImageError):
        image_service._jpeg_walk(one[:2] + b"\xff\xc8" + one[2:])


def test_an_escaped_ff_before_the_frame_does_not_hide_a_progressive_file():
    """``FF 00`` between segments is stepped over by Pillow and by libjpeg,
    and removed by the strip. The walk stopped at it, and read a progressive
    file that began with one as an ordinary file of no scans: a 12 MP
    progressive JPEG then went in at a baseline's weight."""
    photo = _jpeg((400, 300), progressive=True)
    padded = photo[:2] + b"\xff\x00" + photo[2:]
    with Image.open(io.BytesIO(image_service._sanitise(padded)[0])) as img:
        assert img.size == (400, 300)  # Pillow opens it
    progressive, scans, frame = image_service._jpeg_walk(padded)
    assert progressive is True and scans > 1 and frame == 0xC2
    big = _declares(photo, 4080, 3072)
    big = big[:2] + b"\xff\x00" + big[2:]
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.check_pixels(io.BytesIO(big), PICTURE)
    assert "progressive JPEG" in str(refused.value)


@pytest.mark.parametrize(
    "stray",
    [b"\xff\xd9", b"\xff\xd8", b"\xff\xd9\xff\xd8", b"\xff\xd0", b"\xff\xff"],
    ids=["EOI", "SOI", "EOI SOI", "RST0", "fill"],
)
def test_a_stray_marker_before_the_frame_does_not_hide_a_progressive_file(
    stray, never_decoded
):
    """An end-of-image or a second start-of-image before the frame: Pillow
    gives both no handler and reads on, and the walk stopped there. ``SOI
    EOI`` in front of a 4080×3072 progressive JPEG had it read as a baseline
    one of no scans, taken at a baseline's weight and decoded whole at
    +122 MB, with the scan cap never asked. The walk reads on now, as the
    decoder does; and the strip refuses the two that no decodable JPEG has
    there, so such a file is refused outright."""
    photo = _jpeg((400, 300), progressive=True)
    padded = photo[:2] + stray + photo[2:]
    progressive, scans, frame = image_service._jpeg_walk(padded)
    assert progressive is True and scans > 1 and frame == 0xC2
    big = _declares(photo, 4080, 3072)
    big = big[:2] + stray + big[2:]
    refusal = (
        image_service.ImageError
        if b"\xd8" in stray or b"\xd9" in stray
        else (image_service.ImageTooLarge)
    )
    with pytest.raises(refusal) as refused:
        image_service.validate_and_reencode(big, max_pixels=PICTURE)
    if refusal is image_service.ImageTooLarge:
        assert "progressive JPEG" in str(refused.value)
    # And the scan cap is asked of it.
    many = photo[:2] + stray + photo[2:-2] + b"\xff\xda\x00\x02" * 40 + b"\xff\xd9"
    assert image_service._jpeg_walk(many)[1] > image_service._JPEG_MAX_SCANS


def test_the_reviewers_prefix_is_refused_whole(never_decoded):
    """``FF D8 FF D9`` and then a whole JPEG, which is how it was found."""
    photo = _declares(_jpeg((400, 300), progressive=True), 4080, 3072)
    with pytest.raises(image_service.ImageError):
        image_service.validate_and_reencode(
            b"\xff\xd8\xff\xd9" + photo, max_pixels=PICTURE
        )


# ── What is not made smaller ─────────────────────────────────────────────────


def _png_declares(width: int, height: int) -> bytes:
    import zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\x00" * 4))
        + chunk(b"IEND", b"")
    )


def test_a_png_over_the_bound_is_still_refused_and_told_a_jpeg_may_be_larger(
    never_decoded,
):
    """Pillow cannot decode a PNG smaller than it is, so it is refused as it
    was, and the sentence says what would be taken."""
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.validate_and_reencode(
            _png_declares(5712, 4284), max_pixels=PICTURE
        )
    assert str(refused.value) == (
        "This picture is 5712 × 4284 pixels, 24.47 million pixels in all. "
        "The largest picture taken here is 12.53 million pixels. "
        "A JPEG of the same picture may be larger, up to 108 million pixels: "
        "it is made smaller as it is stored."
    )
    with pytest.raises(files_service.MapTooLarge):
        files_service.check_imported_image(_png_declares(5712, 4284))


def test_a_png_past_the_jpeg_ceiling_is_not_told_a_jpeg_would_be_taken(never_decoded):
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.validate_and_reencode(
            _png_declares(12000, 12000), max_pixels=PICTURE
        )
    assert "JPEG" not in str(refused.value)


def test_a_webp_over_its_bound_is_still_refused_and_told_the_same(never_decoded):
    out = io.BytesIO()
    Image.new("RGB", (2400, 1800)).save(out, format="WEBP")  # 4.3 MP: over a WebP's
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.validate_and_reencode(out.getvalue(), max_pixels=PICTURE)
    assert str(refused.value) == (
        "This picture is 2400 × 1800 pixels, 4.32 million pixels in all. "
        "The largest WebP picture taken here is 3.13 million pixels. "
        "As an RGB JPEG or a PNG it may be 12.53 million pixels. "
        "A JPEG of the same picture may be larger, up to 108 million pixels: "
        "it is made smaller as it is stored."
    )


def test_a_map_is_never_made_smaller(never_decoded):
    """A map is decoded in the worker, at its own bound, whole."""
    small = _jpeg((40, 30))
    within = _declares(small, 8064, 6048)
    assert image_service._plan(io.BytesIO(within), MAP, True) == (8064, 6048, 1, 1)
    with pytest.raises(image_service.ImageTooLarge) as refused:
        image_service.validate_and_reencode(
            _declares(small, 8192, 6145),
            max_bytes=1 << 20,
            max_pixels=MAP,
            generous=True,
        )
    assert str(refused.value) == (
        "This picture is 8192 × 6145 pixels, 50.34 million pixels in all. "
        "The largest picture taken here is 50.33 million pixels."
    )


def test_a_photograph_with_a_second_picture_behind_it_is_made_smaller_once(loads):
    """A phone's HDR photograph (an MPO): the first picture only, as before,
    and the scaled decode is of that one."""
    out = io.BytesIO()
    with Image.open(io.BytesIO(_jpeg((80, 60)))) as first:
        first.load()
        first.save(
            out,
            format="MPO",
            save_all=True,
            append_images=[Image.new("RGB", (20, 15), (9, 9, 9))],
        )
    photo = out.getvalue()
    with Image.open(io.BytesIO(photo)) as img:
        assert img.format == "MPO" and img.n_frames == 2
    assert image_service.check_pixels(io.BytesIO(photo), 40 * 30) == (40, 30, 1)
    loads.clear()
    _ext, clean = image_service.validate_and_reencode(photo, max_pixels=40 * 30)
    assert loads == [(40, 30)]
    with Image.open(io.BytesIO(clean)) as img:
        assert img.format == "JPEG" and getattr(img, "n_frames", 1) == 1
        assert img.size == (40, 30)
        assert _corners(img) == ["red", "green", "blue", "yellow"]


# ── Each way in ──────────────────────────────────────────────────────────────


def test_each_way_in_stores_the_smaller_picture(tmp_path, monkeypatch):
    """A page's picture (uploaded, fetched or imported: all end in
    ``_validate_and_save``) and an attachment."""
    import uuid

    monkeypatch.setattr(files_service.settings, "media_root", str(tmp_path))
    monkeypatch.setattr(image_service, "PICTURE_MAX_PIXELS", 80 * 60)
    photo = _jpeg((160, 120), orientation=6)
    cid, eid = uuid.uuid4(), uuid.uuid4()
    for save in (
        image_service.save_uploaded_image,
        image_service.restore_exported_image,
    ):
        save(photo, cid, eid)
        stored = image_service.get_entry_image_path(cid, eid)
        with Image.open(stored) as img:
            assert img.size == (60, 80)
        _no_metadata(stored.read_bytes())
    kind, relative, size, _pages = files_service.save_attachment(photo, cid)
    stored = tmp_path / "private" / relative
    assert kind == "image" and size == stored.stat().st_size
    with Image.open(stored) as img:
        assert img.size == (60, 80)
    _no_metadata(stored.read_bytes())
