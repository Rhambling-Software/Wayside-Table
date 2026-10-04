"""Image upload, URL import, and deletion for lore entry images.

Security model:
- MIME type validated via python-magic (file header, not extension).
- Images re-encoded through Pillow — neutralises polyglot/embedded-script files.
- EXIF metadata stripped before save.
- URL import: https-only, SSRF IP blocklist (RFC 1918 + loopback + link-local).
- Files stored under a campaign-scoped path; no user-controlled filename in path.
- Stored privately and served only through the page's authorised route (#894).
- Max upload size enforced before reading body.
- Pixels counted from the header, and a picture over the bound refused, before
  anything is decoded (#1074).
"""

import ctypes
import fcntl
import gc
import hashlib
import io
import ipaddress
import logging
import socket
import tempfile
import uuid
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx
import magic
from PIL import Image, UnidentifiedImageError

from app.config import settings

log = logging.getLogger(__name__)

_ALLOWED_MIME_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
_EXTENSION = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}

# Private / reserved IP ranges to block for SSRF protection.
_BLOCKED_NETWORKS = [
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),  # link-local
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
]

_URL_IMPORT_TIMEOUT = 15.0
_URL_IMPORT_MAX_BYTES = settings.media_max_upload_bytes


class ImageError(ValueError):
    """Raised for invalid or disallowed images."""


def _is_blocked_ip(ip_str: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    return any(addr in net for net in _BLOCKED_NETWORKS)


def _resolve_and_check(hostname: str) -> None:
    """Resolve hostname and raise ImageError if any address is in a blocked range."""
    try:
        results = socket.getaddrinfo(hostname, None)
    except socket.gaierror as exc:
        raise ImageError(f"Could not resolve hostname: {exc}") from exc
    for _family, _type, _proto, _canonname, sockaddr in results:
        ip = sockaddr[0]
        if _is_blocked_ip(ip):
            raise ImageError("URL resolves to a private or reserved address")


# ── Where a page's picture lives (#894) ───────────────────────────────────
#
# A page's picture is private, like its attachments (lane 8 PR 5, W7): it is
# stored under ``media_root/private/`` and served only through
# ``GET /api/campaigns/{cid}/lore/{eid}/image``, which checks the reader
# against the page's audience on every request. Before #894 it was written to
# the public ``media_root/campaigns/…`` and served by nginx's ``/media/`` to
# anyone with the URL, whatever the page's audience. Those legacy files are
# moved into the private store the first time the route serves them, and
# nginx refuses ``/media/campaigns/`` outright, so a legacy URL stops working
# the moment this ships rather than when each picture happens to be read.

_PRIVATE_ROOT = "private"


def _relative_dir(campaign_id: uuid.UUID, entry_id: uuid.UUID) -> str:
    return f"campaigns/{campaign_id}/lore/{entry_id}"


def _media_dir(campaign_id: uuid.UUID, entry_id: uuid.UUID) -> Path:
    """The private directory a page's picture lives in."""
    return (
        Path(settings.media_root) / _PRIVATE_ROOT / _relative_dir(campaign_id, entry_id)
    )


def _legacy_dir(campaign_id: uuid.UUID, entry_id: uuid.UUID) -> Path:
    """Where a picture uploaded before #894 was written: public."""
    return Path(settings.media_root) / _relative_dir(campaign_id, entry_id)


def _first_file(directory: Path) -> Path | None:
    if not directory.exists():
        return None
    files = [path for path in directory.iterdir() if path.is_file()]
    return sorted(files)[0] if files else None


def get_entry_image_path(campaign_id: uuid.UUID, entry_id: uuid.UUID) -> Path | None:
    """Return the stored image path for a lore entry, if one exists: the
    private copy, or a picture uploaded before #894 not yet moved."""
    return _first_file(_media_dir(campaign_id, entry_id)) or _first_file(
        _legacy_dir(campaign_id, entry_id)
    )


def private_image_relative(campaign_id: uuid.UUID, entry_id: uuid.UUID) -> str | None:
    """The page's picture as a path under ``private/`` (what the files
    route's ``X-Accel-Redirect`` names), moving a legacy public picture into
    the private store first. None when the page has no stored picture."""
    private = _first_file(_media_dir(campaign_id, entry_id))
    if private is None:
        legacy = _first_file(_legacy_dir(campaign_id, entry_id))
        if legacy is None:
            return None
        dest_dir = _media_dir(campaign_id, entry_id)
        dest_dir.mkdir(parents=True, exist_ok=True)
        private = dest_dir / legacy.name
        legacy.replace(private)
        try:
            legacy.parent.rmdir()
        except OSError:
            pass
    return f"{_relative_dir(campaign_id, entry_id)}/{private.name}"


def image_route_url(campaign_id: uuid.UUID, entry_id: uuid.UUID, version: str) -> str:
    """What a page's ``image_url`` holds for a stored picture: the
    authorised route, with *version* so a new picture isn't a cached old one."""
    return f"/api/campaigns/{campaign_id}/lore/{entry_id}/image?v={version}"


def present_image_url(
    url: str | None, campaign_id: uuid.UUID, entry_id: uuid.UUID
) -> str | None:
    """A page's ``image_url`` as a reader is given it. A picture stored
    before #894 has a public ``/media/campaigns/…`` URL, which nginx no
    longer serves; it is given as the authorised route instead. A web
    address a GM typed (W16) is left alone."""
    if is_legacy_url(url):
        return image_route_url(campaign_id, entry_id, "1")
    return url


def is_legacy_url(url: str | None) -> bool:
    """Whether *url* is a picture's public address from before #894."""
    return bool(url) and url.startswith(settings.media_url.rstrip("/") + "/campaigns/")


def allowed_image_type(data: bytes) -> str:
    """The MIME type of *data*, read from its first bytes and never from a
    name, if it is a kind of image this app takes; :class:`ImageError` if not.

    The first step of :func:`validate_and_reencode`, on its own for a caller
    that has only the start of a file in hand: an import checks a map's
    picture is a picture at all before the worker re-encodes it
    (``files_service.map_picture_size``, #991).
    """
    mime = magic.from_buffer(data, mime=True)
    if mime not in _ALLOWED_MIME_TYPES:
        raise ImageError(
            f"Unsupported image type: {mime}. Allowed: JPEG, PNG, WebP, GIF."
        )
    return mime


# ── How many pixels a picture may have (#1074) ─────────────────────────────
#
# Checking a picture means decoding it, and decoding takes memory by the
# picture's pixels, not by the size of its file: a 450 KB PNG of 12000×12000
# in one flat colour ended the backend (512 MB; 340 to 425 MB of it in use
# when warm), and ended the 1 GB worker too. So the number of pixels is read
# from the header, which costs nothing, and a picture over the bound is
# refused before anything is decoded. :func:`validate_and_reencode` asks it
# itself, of every caller, and the caller says which bound is its own.

#: The most pixels a page's picture or an image attachment may have, uploaded
#: or imported, over all its frames: 4080×3072, about 12.5 million. A phone's
#: 12 MP photograph is 4000×3000, 4032×3024 or 4080×3072, and all three are
#: taken. It is decoded in the backend, one at a time
#: (:func:`_one_picture_at_a_time`). Pillow holds four bytes a pixel, RGB
#: and RGBA alike, so a picture at the bound is 50 MB decoded. Measured in
#: ``docker run -m 512m`` with this validator, over a bare interpreter's
#: 57 MB: a 4032×3024 JPEG took 53 MB and a PNG 56 MB (it was 95 MB before
#: #1074, and 257 MB for a WebP), and the worst file found at the bound, a
#: 7.2 MB JPEG of noise that comes out as 10 MB, took 69 MB with the file
#: and the result counted. That fits beside a backend at 425 MB of its
#: 512 MB. 4096×4096 took 84 MB, and does not. The table is in
#: ``docs/OPERATIONS.md``, "How many pixels a picture may have".
PICTURE_MAX_PIXELS = 4080 * 3072

#: The most pixels a map's picture may have: an 8K map export, 8192×6144,
#: about 50 million. It is decoded in the worker, which has 1 GB and takes
#: one map at a time (``app.tasks.map_tiles.one_map_at_a_time``): the check
#: peaks about 445 MB over where it started, and four 49 MP pictures in a row
#: took the worker to 702 MB.
MAP_MAX_PIXELS = 8192 * 6144

#: The longest side any picture may have, whatever its other side. WebP stops
#: at 16383 itself, and a picture a pixel high and millions wide is nothing
#: anyone meant to upload.
MAX_SIDE_PIXELS = 16384

#: What a pixel of each kind costs to check, in pixels of a JPEG or PNG.
#: Pillow's WebP decoder holds four copies of the picture while it works
#: (15.6 bytes a pixel measured, against 4). A CMYK JPEG is held twice, as it
#: came and as RGB. A picture's pixels are multiplied by this before they are
#: held against the bound.
_WEBP_WEIGHT = 4
_CMYK_WEIGHT = 2

#: What an animated GIF costs, which is not its pixels times a number. Two
#: things take the memory, and they were measured apart:
#:
#: * while a frame is written it is compared with the one before, and several
#:   copies of both are held: 15 to 20 bytes a pixel **of one frame**, and up
#:   to 26 where the frames have transparency, against a still picture's
#:   four;
#: * the writer keeps every frame, one byte a pixel and a little over, until
#:   the last is in: 1.25 bytes a pixel **of all the frames together**.
#:
#: So a GIF of many small frames is cheap and one of two large frames is not,
#: and counting only the total refused the first to keep out the second
#: (480×270 at 60 frames is 7.8 million pixels and took 14 MB). The rule is
#:
#:     6 × one frame  +  all the frames ÷ 4   ≤   the bound
#:
#: in pixels, against the same bound a still picture has. A quarter and not
#: the 1.25/4 that was measured: at the bound that is 50 million pixels over
#: all frames and 63 MB, which is what the worst still picture takes. The
#: same 50 million bounds the time, which goes by the total (about a second
#: for every 9 million pixels): the check is made one picture at a time, and
#: every other upload waits behind it.
_GIF_FRAME_WEIGHT = 6
_GIF_TOTAL_DIVISOR = 4

#: The most frames an animated GIF may have. Each frame costs a few kilobytes
#: however small it is, and 8 MB of file holds hundreds of thousands of
#: frames of a few pixels each.
GIF_MAX_FRAMES = 1000

#: How large a re-encoded GIF may come out, in upload caps. What is stored is
#: written again from the decoded frames, and a GIF made by a tool that
#: squeezes harder than Pillow comes out larger than it went in. Past this it
#: is refused while it is being written, not after.
_GIF_OUTPUT_CAPS = 2


class ImageTooLarge(ImageError):
    """A picture with more pixels than this server checks."""


def _millions(pixels: int) -> str:
    if pixels < 1_000_000:
        return f"{pixels:,} pixels"
    # Two places, so that a picture just over the bound does not read as
    # the same number as the bound.
    millions = f"{pixels / 1_000_000:.2f}".rstrip("0").rstrip(".")
    return f"{millions} million pixels"


def read_header(source) -> tuple[int, int, int, str, str]:
    """``(width, height, frames, format, mode)`` of the picture in *source*
    (a path or a file object), from its header alone. Nothing is decoded: the
    frame count is what the file says it holds (a GIF's is found by stepping
    over its frames without unpacking them). :class:`ImageTooLarge` for one
    Pillow itself will not open for size; :class:`ImageError` for one whose
    header cannot be read.
    """
    try:
        with warnings.catch_warnings():
            # Pillow warns past 89 MP and refuses past 178 MP. The bounds
            # here are lower than both, so the warning says nothing new; and
            # where warnings are errors it would be a 500.
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(source) as img:
                width, height = img.size
                frames = int(getattr(img, "n_frames", 1) or 1)
                return width, height, frames, img.format or "", img.mode
    except Image.DecompressionBombError as exc:
        most = 2 * (Image.MAX_IMAGE_PIXELS or 0)
        raise ImageTooLarge(
            f"This picture has more than {_millions(most)}, "
            "which is more than this server opens."
        ) from exc
    except Exception as exc:  # noqa: BLE001 — any unreadable header, told plainly
        raise ImageError(f"Could not decode image: {exc}") from exc


def check_pixels(source, max_pixels: int) -> tuple[int, int, int]:
    """Refuse the picture in *source* (:class:`ImageTooLarge`) if it has more
    than *max_pixels* over all its frames, or a side over
    :data:`MAX_SIDE_PIXELS`; ``(width, height, frames)`` if it has not. Read
    from the header: nothing is decoded, so this costs the same for a picture
    of any size, and it is asked before anything that does decode.

    Frames are counted because each is decoded at the full size, with two
    exceptions. A JPEG that says it holds more than one picture is a
    photograph with a second, smaller one packed behind it (a phone's HDR
    gain map, or its depth map), and only the first is ever read. And an
    animated GIF is held to what it was measured to cost, which goes mostly
    by the size of one frame (:func:`_check_animated_gif`).
    """
    width, height, frames, fmt, mode = read_header(source)
    if fmt in {"JPEG", "MPO"}:
        frames = 1
    weight = 1
    kind = "picture"
    if fmt == "WEBP":
        weight, kind = _WEBP_WEIGHT, "WebP picture"
    elif mode == "CMYK":
        weight, kind = _CMYK_WEIGHT, "CMYK picture"
    size = f"{width} × {height} pixels"
    if frames > 1:
        size += f" in {frames:,} frames"
    if max(width, height) > MAX_SIDE_PIXELS:
        raise ImageTooLarge(
            f"This picture is {size}. "
            f"The longest side taken here is {MAX_SIDE_PIXELS:,} pixels."
        )
    total = width * height * frames
    if fmt == "GIF" and frames > 1:
        _check_animated_gif(width, height, frames, size, max_pixels)
        return width, height, frames
    largest = max_pixels // weight
    if total > largest:
        words = (
            f"This picture is {size}, {_millions(total)} in all. "
            f"The largest {kind} taken here is {_millions(largest)}."
        )
        if kind in {"WebP picture", "CMYK picture"}:
            words += f" As an RGB JPEG or a PNG it may be {_millions(max_pixels)}."
        raise ImageTooLarge(words)
    return width, height, frames


def _check_animated_gif(
    width: int, height: int, frames: int, size: str, max_pixels: int
) -> None:
    """Refuse an animated GIF that costs more to check than a still picture
    at the bound (see :data:`_GIF_FRAME_WEIGHT`). The refusal says what
    would be taken: how many frames at this size, or how large a frame."""
    frame = width * height
    total = frame * frames
    # 6 × frame + total ÷ 4 ≤ max, in whole numbers.
    scale = _GIF_TOTAL_DIVISOR
    room = scale * max_pixels - scale * _GIF_FRAME_WEIGHT * frame
    if frames <= GIF_MAX_FRAMES and total <= room:
        return
    fit = min(room // frame, GIF_MAX_FRAMES)
    if fit >= 2:
        raise ImageTooLarge(
            f"This picture is {size}, {_millions(total)} in all. "
            f"At {width} × {height} an animated GIF may have {fit:,} frames here."
        )
    # Two frames of this size are already too many.
    largest = scale * max_pixels // (scale * _GIF_FRAME_WEIGHT + 2)
    raise ImageTooLarge(
        f"This picture is {size}. "
        f"The largest frame an animated GIF may have here is {_millions(largest)}."
    )


class _Capped:
    """A file to write to that refuses (:class:`ImageTooLarge`) to grow past
    *cap* bytes. It has ``write`` and nothing else on purpose: given a file
    with a descriptor, Pillow writes to the descriptor and this would count
    nothing."""

    def __init__(self, file, cap: int) -> None:
        self._file, self._cap, self._size = file, cap, 0

    def write(self, data) -> int:
        self._size += len(data)
        if self._size > self._cap:
            raise ImageTooLarge(
                "This animation would be stored as more than "
                f"{self._cap // (1024 * 1024)} MB. "
                "One with fewer frames, or smaller ones, will fit."
            )
        return self._file.write(data)


def give_back_memory() -> None:
    """Hand freed memory back to the system (``malloc_trim``, glibc's; on
    anything else this does nothing). Freeing is not enough: glibc keeps
    freed memory in the process that freed it, and the next decode's peak is
    counted on top of that."""
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass


@contextmanager
def _one_picture_at_a_time() -> Iterator[None]:
    """Hold this container to one picture's decode at a time.

    The backend runs two processes, and the bound above is what one decode
    takes: two at once would be twice it, and that does not fit. A lock on a
    file in the container's own temporary directory, which its processes
    share and no other container sees (the worker's map checks are not to
    wait on a page's picture, nor the other way). The kernel lets it go when
    the process holding it dies. Where the file cannot be made or locked the
    decode goes ahead, as it did before. What the decode freed is handed
    back before the lock is.
    """
    try:
        lock = open(Path(tempfile.gettempdir()) / "qb-picture.lock", "w")  # noqa: SIM115
    except OSError:
        yield
        return
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
        except OSError:
            log.warning("pictures: the temporary directory cannot lock; going on")
        yield
    finally:
        give_back_memory()
        lock.close()


def validate_and_reencode(
    data: bytes, max_bytes: int | None = None, *, max_pixels: int
) -> tuple[str, bytes]:
    """Validate *data* is an allowed image type and re-encode it clean.

    Returns ``(extension, bytes)``. Shared by a page's own picture
    (below), lane 8 PR 5's attachments (``app.services.files_service``) and
    PR 6's map images (``app.services.files_service.save_map_image``), so
    EXIF stripping and polyglot rejection live in exactly one place.

    *max_bytes* defaults to ``settings.media_max_upload_bytes``; a map image
    passes its own, much larger, cap (W9, D195) rather than the one every
    other upload uses.

    *max_pixels* is the bound the caller's kind of picture has
    (:data:`PICTURE_MAX_PIXELS`, or :data:`MAP_MAX_PIXELS` for a map, which is
    decoded in the worker). It has no default, so that no caller can decode a
    picture nobody has counted: the header is asked first
    (:func:`check_pixels`), and one over the bound is refused
    (:class:`ImageTooLarge`) with nothing decoded (#1074).

    A WebP comes out as a JPEG, or as a PNG if it has transparency or was
    stored without loss. Encoding a WebP took up to 35 bytes a pixel, nine
    times what the picture itself takes, and how much depends on what is in
    the picture; the JPEG and PNG encoders take nothing to speak of.
    """
    limit = settings.media_max_upload_bytes if max_bytes is None else max_bytes
    if len(data) > limit:
        raise ImageError(f"Image exceeds maximum size of {limit // (1024 * 1024)} MB")

    mime = allowed_image_type(data)
    check_pixels(io.BytesIO(data), max_pixels)

    with _one_picture_at_a_time(), warnings.catch_warnings():
        # Under both of Pillow's own limits by now (check_pixels), so its
        # warning has nothing to say; see read_header.
        warnings.simplefilter("ignore", Image.DecompressionBombWarning)
        return _reencode(data, mime, limit)


def _webp_is_lossless(data: bytes) -> bool:
    """Whether the WebP in *data* stores its picture without loss (a ``VP8L``
    chunk, not a ``VP8 `` one), from its chunk list alone. For an animated
    one, the first frame's."""
    at, end = 12, len(data)
    while at + 8 <= end:
        kind = data[at : at + 4]
        if kind == b"VP8L":
            return True
        if kind == b"VP8 ":
            return False
        if kind == b"ANMF":
            at += 8 + 16  # the frame's own header; its chunks follow
            continue
        size = int.from_bytes(data[at + 4 : at + 8], "little")
        at += 8 + size + (size & 1)
    return False


def _reencode(data: bytes, mime: str, limit: int) -> tuple[str, bytes]:
    """The decode and the re-encode: :func:`validate_and_reencode`'s second
    half, and never to be called before its first. *limit* is the cap the
    upload had, which a GIF's output is held to a multiple of."""
    try:
        img = Image.open(io.BytesIO(data))
        img.verify()
        # Re-open after verify (verify() leaves file position at end).
        img = Image.open(io.BytesIO(data))
    except (UnidentifiedImageError, Exception) as exc:
        raise ImageError(f"Could not decode image: {exc}") from exc

    # Strip EXIF by re-encoding without metadata.
    ext = _EXTENSION[mime]
    out = io.BytesIO()
    # The pixels are only decoded here: ``open`` and ``verify`` above read the
    # header and the chunk checksums, so a file that was cut short, or whose
    # image data is not what its header promises, gets this far and fails in
    # ``convert``/``save`` with an OSError. That is a bad upload like any
    # other, and is refused in words rather than answered with a 500.
    #
    # One decoded copy, and no more (#1074): a second copy of the picture is
    # the difference between fitting beside a warm backend and not.
    try:
        # Loaded here and not left to ``save``: Pillow counts a picture it
        # has not loaded yet as read-only, and ``save`` loads a read-only
        # picture and then copies it, so that both are held at once.
        img.load()
        if mime == "image/gif":
            # Every frame, kept as an animation, and saved straight from the
            # file a frame at a time. Making a list of every frame as RGBA
            # first, as this did, held sixteen bytes a pixel.
            #
            # Written to a file on disk, not into memory: the writer holds
            # every frame until the last is in, and the output would be held
            # beside them. It is read back once the frames are let go. And
            # written through a counter, which stops it at a multiple of the
            # upload cap (``_GIF_OUTPUT_CAPS``).
            with tempfile.TemporaryFile() as stored:
                capped = _Capped(stored, _GIF_OUTPUT_CAPS * limit)
                img.save(capped, format="GIF", save_all=True, loop=0, optimize=False)
                img.close()
                del img
                stored.seek(0)
                return ext, stored.read()
        elif mime == "image/jpeg":
            # Only CMYK needs converting (JPEG has no alpha, and Pillow reads
            # one as L, RGB or CMYK). Converting an RGB picture to RGB made a
            # second copy of it for nothing.
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            img.save(out, format="JPEG", quality=90, exif=b"")
        elif mime == "image/webp":
            if img.mode == "RGB" and not _webp_is_lossless(data):
                ext = ".jpg"
                img.save(out, format="JPEG", quality=90, exif=b"")
            else:
                ext = ".png"
                img.save(out, format="PNG")
        else:
            img.save(out, format="PNG")
    except ImageTooLarge:
        raise
    except Exception as exc:  # noqa: BLE001 — any undecodable image, told plainly
        raise ImageError(
            "This image is damaged or incomplete, so it could not be read."
        ) from exc

    return ext, out.getvalue()


def _validate_and_save(data: bytes, campaign_id: uuid.UUID, entry_id: uuid.UUID) -> str:
    """Validate MIME type, re-encode through Pillow, strip EXIF, save
    privately, and return the authorised route's URL (#894)."""
    ext, clean_bytes = validate_and_reencode(data, max_pixels=PICTURE_MAX_PIXELS)

    # Remove any previous image for this entry before writing the new one,
    # including a public one from before #894.
    delete_image(campaign_id, entry_id)
    dest_dir = _media_dir(campaign_id, entry_id)
    dest_dir.mkdir(parents=True, exist_ok=True)

    filename = f"image{ext}"
    dest_path = dest_dir / filename
    dest_path.write_bytes(clean_bytes)

    version = hashlib.sha256(clean_bytes).hexdigest()[:12]
    return image_route_url(campaign_id, entry_id, version)


def save_uploaded_image(
    data: bytes,
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
) -> str:
    """Validate and persist an uploaded image. Returns the public URL."""
    return _validate_and_save(data, campaign_id, entry_id)


def restore_exported_image(
    data: bytes,
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
) -> str:
    """Restore an exported lore image into the campaign media store."""
    return _validate_and_save(data, campaign_id, entry_id)


async def import_image_from_url(
    url: str,
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
) -> str:
    """Fetch a remote image, validate it, persist it. Returns the public URL."""
    from urllib.parse import urlparse

    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ImageError("Only https:// URLs are supported for image import.")
    if not parsed.hostname:
        raise ImageError("Invalid URL.")

    # Check before connecting (guards against obvious private addresses).
    _resolve_and_check(parsed.hostname)

    try:
        async with httpx.AsyncClient(
            timeout=_URL_IMPORT_TIMEOUT, follow_redirects=True
        ) as client:
            async with client.stream("GET", url) as resp:
                if resp.status_code != 200:
                    raise ImageError(f"Remote server returned {resp.status_code}.")
                chunks = []
                total = 0
                async for chunk in resp.aiter_bytes(chunk_size=65536):
                    total += len(chunk)
                    if total > _URL_IMPORT_MAX_BYTES:
                        raise ImageError(
                            f"Remote image exceeds maximum size of "
                            f"{_URL_IMPORT_MAX_BYTES // (1024 * 1024)} MB."
                        )
                    chunks.append(chunk)
                data = b"".join(chunks)
    except ImageError:
        raise
    except Exception as exc:
        raise ImageError(f"Failed to fetch image: {exc}") from exc

    # Re-resolve after fetch to guard against DNS rebinding.
    _resolve_and_check(parsed.hostname)

    return _validate_and_save(data, campaign_id, entry_id)


def delete_image(campaign_id: uuid.UUID, entry_id: uuid.UUID) -> None:
    """Remove all stored image files for a lore entry, private and legacy."""
    for dest_dir in (
        _media_dir(campaign_id, entry_id),
        _legacy_dir(campaign_id, entry_id),
    ):
        _remove_dir_files(dest_dir)


def _remove_dir_files(dest_dir: Path) -> None:
    if dest_dir.exists():
        for f in dest_dir.iterdir():
            f.unlink(missing_ok=True)
        try:
            dest_dir.rmdir()
        except OSError:
            pass
