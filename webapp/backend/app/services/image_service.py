"""Image upload, URL import, and deletion for lore entry images.

Security model:
- MIME type validated via python-magic (file header, not extension).
- Images re-encoded through Pillow — neutralises polyglot/embedded-script files.
- EXIF metadata stripped before save, after the orientation it asks for has
  been applied to the pixels (#1079).
- URL import: https-only, public addresses only (checked per redirect hop and at
  the connection), size cap, deadline, content sniffed. One fetcher
  (:func:`fetch_remote_image`) serves every bring-it-in route (#1181).
- Files stored under a campaign-scoped path; no user-controlled filename in path.
- Stored privately and served only through the page's authorised route (#894).
- Max upload size enforced before reading body.
- Pixels counted from the header, and a picture over the bound refused, before
  anything is decoded (#1074).
- A JPEG over the bound is not refused but decoded smaller, by libjpeg as it
  reads, up to a ceiling for its kind, and stored at that size (#1096).
"""

import asyncio
import contextvars
import ctypes
import fcntl
import functools
import gc
import hashlib
import io
import ipaddress
import logging
import os
import re
import socket
import struct
import tempfile
import threading
import uuid
import warnings
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import TypeVar

import httpx
import magic
from PIL import Image, UnidentifiedImageError

from app.config import settings

log = logging.getLogger(__name__)

_T = TypeVar("_T")

# ── Decoding happens off the event loop (#1078 fix 5) ───────────────────────
#
# A page's picture, an attachment and a URL import are stored by a decode that
# blocks: it waits on the one-picture-at-a-time lock, then decodes for up to a
# few seconds. Called straight from an ``async def`` route it froze that
# process's event loop for the whole of it — the other uvicorn worker's decode
# held the lock, and this one could not answer a health check meanwhile. So
# the decode runs on a thread.
#
# One dedicated thread, not ``asyncio.to_thread``'s shared pool: PR 1072 found
# a big buffer handed to a pooled thread left about 17 MB per thread in glibc's
# arenas, so a pool ratchets RSS up one arena per thread. One thread reuses one
# arena, and ``give_back_memory`` trims it after each decode. Re-created after
# a fork, because a Celery prefork worker runs this code too and a thread does
# not survive ``fork``.
_decode_lock = threading.Lock()
_decode_pool: ThreadPoolExecutor | None = None
_decode_pid: int | None = None


def _pictures_pool() -> ThreadPoolExecutor:
    global _decode_pool, _decode_pid
    with _decode_lock:
        if _decode_pool is None or _decode_pid != os.getpid():
            _decode_pool = ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="qb-image"
            )
            _decode_pid = os.getpid()
        return _decode_pool


async def run_off_loop(fn: Callable[..., _T], /, *args, **kwargs) -> _T:
    """Await *fn(\\*args, \\*\\*kwargs)* on the one picture-decode thread, so a
    decode and its lock wait never freeze the caller's event loop."""
    loop = asyncio.get_running_loop()
    call = functools.partial(
        contextvars.copy_context().run, functools.partial(fn, *args, **kwargs)
    )
    return await loop.run_in_executor(_pictures_pool(), call)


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
    # Transition prefixes that carry an IPv4 address inside them. No picture
    # host needs one, and Python calls 64:ff9b::/96 global, so they are
    # blocked outright (and their embedded IPv4 address is checked as well).
    ipaddress.ip_network("64:ff9b::/96"),  # NAT64
    ipaddress.ip_network("64:ff9b:1::/48"),  # local-use NAT64
    ipaddress.ip_network("2002::/16"),  # 6to4
    ipaddress.ip_network("2001::/32"),  # Teredo
    ipaddress.ip_network("fec0::/10"),  # deprecated site-local
    ipaddress.ip_network("::/96"),  # IPv4-compatible (deprecated)
    ipaddress.ip_network("224.0.0.0/4"),  # IPv4 multicast
    ipaddress.ip_network("ff00::/8"),  # IPv6 multicast
]

_URL_IMPORT_TIMEOUT = 15.0
_URL_IMPORT_MAX_BYTES = settings.media_max_upload_bytes


class ImageError(ValueError):
    """Raised for invalid or disallowed images."""


#: Cloud instance-metadata addresses: never reachable, even for a trusted host.
_METADATA_IPS = frozenset(
    ipaddress.ip_address(a)
    for a in (
        "169.254.169.254",  # AWS, GCP, Azure, most others
        "169.254.170.2",  # AWS ECS task credentials
        "100.100.100.200",  # Alibaba
        "fd00:ec2::254",  # AWS IPv6
    )
)


def _is_metadata_ip(ip_str: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip_str.split("%", 1)[0])
    except ValueError:
        return True
    candidates = [addr]
    if addr.version == 6:
        candidates += [a for a in (addr.ipv4_mapped, addr.sixtofour) if a is not None]
        if addr in ipaddress.ip_network("64:ff9b::/96"):
            candidates.append(ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF))
    return any(a in _METADATA_IPS for a in candidates)


def _private_ok(hostname: str, allow_private_host: str | None) -> bool:
    """Whether *hostname* is the one host allowed a private address."""
    return bool(allow_private_host) and (
        (hostname or "").lower() == allow_private_host.lower()
    )


def _is_blocked_ip(ip_str: str, private_ok: bool = False) -> bool:
    """Whether *ip_str* is anything but a public address (#1181).

    The listed ranges, and then anything Python does not call global
    (``0.0.0.0/8``, carrier-grade NAT ``100.64.0.0/10``, documentation and
    benchmarking ranges, multicast, reserved), so a range nobody thought to
    list is refused rather than allowed. An IPv4 address written as an IPv6
    one (``::ffff:10.0.0.1``) is judged as the IPv4 address it is. A scope id
    (``fe80::1%eth0``) is dropped first; an address that does not parse is
    blocked."""
    if _is_metadata_ip(ip_str):
        return True
    if private_ok:
        # One trusted host (an administrator listed it): its own private,
        # loopback or link-local address is fine; nothing else changes.
        return False
    try:
        addr = ipaddress.ip_address(ip_str.split("%", 1)[0])
    except ValueError:
        return True
    if addr.version == 6:
        embedded = [addr.ipv4_mapped, addr.sixtofour]
        if addr.teredo is not None:
            embedded.append(addr.teredo[1])
        if addr in ipaddress.ip_network("64:ff9b::/96"):
            embedded.append(ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF))
        if any(v4 is not None and _is_blocked_ip(str(v4)) for v4 in embedded):
            return True
    if any(addr in net for net in _BLOCKED_NETWORKS):
        return True
    return not addr.is_global


def _resolve_and_check(hostname: str, private_ok: bool = False) -> None:
    """Resolve hostname and raise ImageError if any address is in a blocked range
    (``private_ok``: the one trusted host, see :func:`_private_ok`)."""
    try:
        results = socket.getaddrinfo(hostname, None)
    except socket.gaierror as exc:
        raise ImageError(f"Could not resolve hostname: {exc}") from exc
    for _family, _type, _proto, _canonname, sockaddr in results:
        ip = sockaddr[0]
        if _is_blocked_ip(ip, private_ok):
            raise ImageError("URL resolves to a private or reserved address")


# ── Where a page's picture lives (#894) ───────────────────────────────────
#
# A page's picture is private, like its attachments (lane 8 PR 5, W7): it is
# stored under ``media_root/private/`` and served only through
# ``GET /api/campaigns/{cid}/lore/{eid}/image``, which checks the reader
# against the page's audience on every request. Before #894 it was written to
# the public ``media_root/campaigns/…`` and served by nginx's ``/media/`` to
# anyone with the URL, whatever the page's audience. Those legacy files are
# moved into the private store by a daily sweep (``sweep_legacy_lore_images``;
# a GET never writes, #1206), served from where they are until then, and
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
    route's ``X-Accel-Redirect`` names). A read: it moves nothing. None when
    the picture is not in the private store (see :func:`legacy_image_path`
    for one stored before #894 and not yet swept)."""
    private = _first_file(_media_dir(campaign_id, entry_id))
    if private is None:
        return None
    return f"{_relative_dir(campaign_id, entry_id)}/{private.name}"


def legacy_image_path(campaign_id: uuid.UUID, entry_id: uuid.UUID) -> Path | None:
    """A picture stored publicly before #894 and not yet moved into the
    private store by :func:`move_legacy_image`, or None."""
    return _first_file(_legacy_dir(campaign_id, entry_id))


def move_legacy_image(campaign_id: uuid.UUID, entry_id: uuid.UUID) -> bool:
    """Move a legacy public picture into the private store. Idempotent: True
    only when a file was moved; False when there was nothing to move."""
    legacy = _first_file(_legacy_dir(campaign_id, entry_id))
    if legacy is None:
        return False
    dest_dir = _media_dir(campaign_id, entry_id)
    dest_dir.mkdir(parents=True, exist_ok=True)
    if _first_file(dest_dir) is not None:
        # A private copy already exists; it wins, and the public one goes.
        legacy.unlink()
    else:
        legacy.replace(dest_dir / legacy.name)
    try:
        legacy.parent.rmdir()
    except OSError:
        pass
    return True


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


#: The addresses of a picture this app stores, as text may point at them:
#: an upload (a page's attachment or a handout) and a page's own picture. The
#: same two the frontend draws (``wiki/ownPicture.js``) and no others (#1138,
#: D297): a picture from an outside address would be fetched by every reader's
#: browser. ``\w`` and ``-`` hold no ``.``, ``/`` or ``%``, so no ``..``.
_OWN_PICTURE_URL = re.compile(
    r"\A/api/campaigns/[\w-]+/(?:files/[\w-]+|lore/[\w-]+/image(?:\?v=[\w.-]+)?)\Z"
)


def is_own_picture_url(url: str | None) -> bool:
    """Whether *url* is an address of a picture this app stores."""
    return bool(url) and _OWN_PICTURE_URL.match(url) is not None


def own_picture_url(url: str | None) -> str | None:
    """*url* if it is one of this app's own pictures, else ``None``: what a
    page's ``image_url`` may hold when it is written (#1138, D297)."""
    return url if is_own_picture_url(url) else None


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

#: A progressive JPEG holds the whole image as DCT coefficients and decodes it
#: in several passes, so it costs about 2.4 times a baseline JPEG of the same
#: size (measured at the picture bound in a 512 MB container: a 4080×3072
#: 4:4:4 baseline took +54 MB, the same progressive +122 MB; at the map bound
#: +196 and +483 MB). ``img.draft`` cannot help at full size — the
#: coefficient array is the whole image — so a progressive JPEG counts for
#: more. Only in the backend: a map is decoded in the worker, which has 1 GB,
#: where a progressive 4:4:4 at the map bound (+483 over a 207 MB baseline)
#: still fits, so a map passes ``generous=True`` and is not weighted (#1078).
_JPEG_PROGRESSIVE_WEIGHT = 2

#: The most scans (``SOS`` markers) a JPEG may have. libjpeg decodes a
#: progressive JPEG once per scan over the whole image, and sets no limit of
#: its own, so a crafted file with hundreds of scans is slow however few its
#: pixels. A normal progressive has about ten; at 32 the slowest a map-bound
#: JPEG can take under the lock stays in single-digit seconds (ten scans of an
#: 8K map took 1.3 s, and the time is linear in the scans). Counted from the
#: raw bytes, before anything is decoded.
_JPEG_MAX_SCANS = 32

# ── A JPEG over the bound is made smaller on the way in (#1096) ─────────────
#
# libjpeg can decode a JPEG at a half, a quarter or an eighth of its size
# *while it reads it* (``Image.draft``): the picture is never held at full
# size, so a 48 MP photograph costs what the 12 MP picture it comes out as
# costs. A page's picture or an image attachment that is a JPEG over the bound
# is therefore decoded at the largest of those three scales whose result is
# within the bound, and that is what is stored (the owner's decision of
# 5 October 2026: "Shrink a too-large picture on the way in to the largest
# size taken, and store that"). Three things about it, each measured
# (``docs/OPERATIONS.md``, "A JPEG over the bound is made smaller"):
#
# * **There is no resize step, and so never an upscale.** The scales are
#   powers of two, so what is stored has between a quarter of the bound and
#   the bound. Coming nearer the bound would mean decoding at the next scale
#   up, which is over the bound by up to four times, and resizing that down;
#   and the picture that is over the bound is the thing that does not fit,
#   however it is then resized (a 24 MP intermediate took +94 MB before any
#   resize, +98 resized in strips, +208 with ``resize`` or ``thumbnail``).
# * **What a scaled decode costs depends on the kind of JPEG**, so each has
#   its own ceiling in *header* pixels, past which it is refused before
#   anything is decoded, as before. A baseline JPEG is decoded a few rows at
#   a time and costs only the picture it comes out as. A progressive or
#   multi-scan one is held whole as coefficients first, two bytes a sample
#   of the *full* picture whatever the scale: ``draft`` does not avoid that
#   (a 12.5 MP one took +120 MB whole and +83 at half size; a 48 MP one
#   +326 at half size), so its ceiling is low. A CMYK one is held twice, as
#   it came and as RGB, so it is decoded to half the bound.
# * **Only a frame libjpeg scales is shrunk** (:data:`_JPEG_SCALED_FRAMES`).
#   Pillow sizes its row buffer from the scaled size it *expects*, and does
#   not check what libjpeg then hands it (``JpegDecode.c``); libjpeg-turbo 3
#   decodes a lossless JPEG (``SOF3``) and does not scale one, which would
#   write full rows into a buffer sized for scaled ones. So the frame type is
#   read from the bytes here (:func:`_jpeg_walk`), a file whose header that
#   walk did not read in full to its first scan is not shrunk, and the size
#   Pillow reports after ``draft`` is checked before anything is loaded
#   (:func:`_decode_smaller`). Anything else over the bound is refused, as
#   every picture over the bound was before.
#
# Only in the backend (not ``generous``): a map is decoded in the worker and
# has its own, larger bound, and is not shrunk. And only a JPEG: Pillow has
# no scaled decode for a PNG or a WebP, and reading a PNG's rows by hand to
# reduce them in strips took 130 s for 24 MP, so those over the bound are
# refused as before, and told that a JPEG may be larger.

#: The scales libjpeg decodes at and ``Image.draft`` asks for, largest first.
_JPEG_SCALES = (2, 4, 8)

#: The JPEG frames a scaled decode is asked of: Huffman-coded baseline,
#: extended sequential and progressive DCT. Not lossless (``SOF3``, which
#: libjpeg does not scale), nor the differential, hierarchical or
#: arithmetic-coded ones no camera or editor writes.
_JPEG_SCALED_FRAMES = frozenset({0xC0, 0xC1, 0xC2})

#: The most pixels, by its header, a baseline JPEG may have and still be
#: taken (and made smaller): 12000×9000, a 108 MP camera's photograph. It is
#: not a memory ceiling: a baseline JPEG costs what the picture it comes out
#: as costs, whatever its own size (24 MP +25 to +35 MB, 48 MP +49 to +62,
#: 100 MP +26 to +36, 178 MP +46 to +55, against +66 for the worst picture
#: taken whole), and the slowest took under two seconds. It is where a
#: photograph stops: Pillow itself opens nothing past 179 million, and no file
#: inside the 8 MB upload cap is a photograph of this size.
JPEG_SHRINK_MAX_PIXELS = 12000 * 9000

#: What a progressive or multi-scan JPEG may cost beside a warm backend, in
#: bytes for each pixel of the bound: five. It is what the largest one held
#: whole costs (half the bound, :data:`_JPEG_PROGRESSIVE_WEIGHT`: six bytes a
#: pixel of coefficients and four of picture, over half the bound's pixels;
#: +60 MB measured). libjpeg holds the coefficients of the *full* picture
#: whatever scale it is asked for, so a progressive JPEG over its bound is
#: taken only while those, and the picture at half size beside them, stay
#: inside this (:func:`_progressive_ceiling`): 6 + 1 bytes a pixel, so 5/7 of
#: the bound, 8.95 million (+60 to +63 MB measured there). A quarter or an
#: eighth would let in a few more pixels and store a sixteenth or a
#: sixty-fourth of them; under this ceiling a half always fits.
_PROGRESSIVE_BUDGET_BYTES = 5

#: What a pixel of a progressive CMYK JPEG held whole costs, in pixels of a
#: baseline RGB one: three. Its coefficients are eight bytes a pixel and the
#: picture as it came four, twelve against four. Until #1096 it counted
#: twice, like any progressive JPEG, and one at that bound (2890×2168) took
#: +71 to +72 MB, more than any other picture taken; at a third of the bound
#: (2360×1770) the worst took +48 MB, and +56 with EXIF to strip. Only in
#: the backend, like the progressive weight.
_CMYK_PROGRESSIVE_WEIGHT = 3

#: The coefficients libjpeg holds for a progressive JPEG, in bytes a pixel:
#: two a sample, so six for three components that are not subsampled and
#: eight for a CMYK one's four. Indexed by "is it CMYK". The worst case is
#: assumed; a 4:2:0 photograph's are three (+48 MB at 12.5 MP, half size).
_PROGRESSIVE_COEFFICIENT_BYTES = (6, 8)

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


#: The keys in ``Image.info`` that are metadata, not pixels, and are dropped
#: on re-encode so nothing a camera or an editor wrote travels with the stored
#: picture — a phone photo's GPS above all (#1078). Rendering-relevant keys
#: (``transparency``, and an animation's ``duration``/``loop``/``disposal``)
#: are deliberately not here.
_STRIP_INFO = frozenset(
    {
        "exif",
        "xmp",
        "icc_profile",
        "comment",
        "description",
        "dpi",
        "aspect",
        "photoshop",
        "adobe",
        "adobe_transform",
        "parsed_exif",
    }
)


# ── A picture is stored the way up its EXIF says it is (#1079) ──────────────
#
# A phone stores a portrait photograph as landscape pixels and a tag that says
# "turn me": EXIF ``Orientation``. Every viewer honours the tag. Re-encoding
# strips it with the rest of the metadata, so until #1079 such a photograph
# was stored on its side. Now the turn is made in the pixels first, and the
# tag is stripped as before.
#
# Two things about how:
#
# * **The tag is read by hand, from the raw EXIF block Pillow hands over at
#   open, and Pillow's own EXIF parser is never asked.** ``Image.getexif``
#   reads the data of every entry in the directory, and what an entry says
#   about where and how long its data is belongs to whoever made the file.
#   Here only the directory's own twelve-byte entries are looked at, at most
#   :data:`_EXIF_MAX_ENTRIES` of them, and nothing they point to. Anything
#   that is not a plain ``Orientation`` of 2 to 8 is "upright": no error.
# * **The turn never holds two copies of the picture** (:func:`_upright`).
#   ``Image.transpose``, and ``ImageOps.exif_transpose`` with or without
#   ``in_place``, build the turned picture beside the one it came from, which
#   at the picture bound is another 50 MB, and that does not fit beside a warm
#   backend. The table is in ``docs/OPERATIONS.md``.

_EXIF_ORIENTATION = 0x0112

#: How many entries of the first EXIF directory are looked at for the
#: orientation. A camera writes ten to twenty, in order of tag, and
#: ``Orientation`` is among the first; the directory's own count may say
#: 65,535.
_EXIF_MAX_ENTRIES = 512

#: What each ``Orientation`` asks of the pixels, as ``ImageOps.exif_transpose``
#: has it. 1 is upright already; 2, 4, 5 and 7 are the mirrored ones.
_UPRIGHT_METHOD = {
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}

#: About how many bytes of picture are turned at a time (:func:`_upright`),
#: and how large a turned picture may be before it is kept on disk and not in
#: memory while the original is let go.
_UPRIGHT_STRIP_BYTES = 1024 * 1024


def exif_orientation(exif) -> int:
    """The EXIF ``Orientation`` (1 to 8) in the raw EXIF block *exif*, as
    Pillow leaves it in ``Image.info["exif"]``; 1, which is "upright", for
    anything else: no block, not bytes, a damaged one, no tag, or a value
    that is not 2 to 8. Never an error, and it costs the same for a block of
    any size: see the note above."""
    if not isinstance(exif, bytes | bytearray):
        return 1
    base = 6 if exif[:6] == b"Exif\x00\x00" else 0
    mark = bytes(exif[base : base + 4])
    if mark == b"II*\x00":
        order = "<"
    elif mark == b"MM\x00*":
        order = ">"
    else:
        return 1
    try:
        (offset,) = struct.unpack_from(order + "L", exif, base + 4)
        at = base + offset
        (count,) = struct.unpack_from(order + "H", exif, at)
        at += 2
        count = min(count, _EXIF_MAX_ENTRIES, (len(exif) - at) // 12)
        for _ in range(count):
            tag, kind, values = struct.unpack_from(order + "HHL", exif, at)
            if tag == _EXIF_ORIENTATION:
                # One number: a SHORT as the standard has it, or the BYTE or
                # LONG some writers use, which Pillow reads the same.
                code = {1: "B", 3: "H", 4: "L"}.get(kind)
                if values != 1 or code is None:
                    return 1
                (value,) = struct.unpack_from(order + code, exif, at + 8)
                return value if value in _UPRIGHT_METHOD else 1
            at += 12
    except struct.error:
        return 1
    return 1


# ── Nothing a picture carries but its pixels reaches Pillow (#1087) ─────────
#
# ``Image.open`` parses a file's metadata eagerly, and the cost of that is the
# file's to choose, not the picture's. A JPEG's EXIF is read in full at open
# (``JpegImagePlugin._read_dpi_from_exif`` → ``getexif``, which reads the data
# every directory entry points at); a 70 KB JPEG whose EXIF directory has
# entries that all point at the same bytes took ``Image.open`` alone to
# +171 MB, a 6 MB one to +390 MB, and an APP2 **MPF** directory — followed
# the same way to decide whether the file is an MPO — took a 70 KB file to
# **+1.6 GB** (#1087). None of it is bounded by the pixel count the header
# check (:func:`check_pixels`) guards, and it runs before that check and
# outside the one-picture lock, for anyone who can upload a picture.
#
# The output keeps none of this — every re-encode strips the lot (#1078) — so
# on the way in it is pure liability. So before any ``Image.open`` of upload
# or import bytes, the metadata is **removed from the bytes** here
# (:func:`_sanitise`), leaving the structure and the pixels, and Pillow is
# handed that. What it never sees it cannot parse, whatever the file claims,
# which is why this is a strip and not a set of size bounds: the MPF bomb is
# 70 KB, so no size bound would have stopped it.
#
# The orientation (#1079) is read here, from the *first* EXIF block as it is
# dropped (even if that block says upright), with the bounded reader
# :func:`exif_orientation` — never from Pillow's parse, which is the thing
# being removed — and carried on the opened image under
# :data:`_ORIENTATION_KEY`. The first is what every viewer and Pillow honour.
#
# What is bounded by what (#1088):
# * The **number of segments/chunks/extensions** (not image data) is bounded
#   by :data:`_MAX_PIECES`: a file built from more is refused, not walked to
#   the end. Image data — a JPEG's scan, a PNG's ``IDAT``/``fdAT``, a WebP's
#   image chunks — is *not* counted, so an honest large picture made of many
#   small data chunks is taken (libpng and others write 8 KB ``IDAT``s).
# * The **time** of the walk is linear in the file size. Two inner walks step
#   byte by byte and are bounded only by the file (so by the 8 MB / 75 MB
#   caps, not by pieces): a run of JPEG ``0xFF`` fill bytes, which
#   :data:`_MAX_PIECES` also caps because each is one loop step, and a GIF's
#   sub-blocks in :func:`_strip_gif` (the same walk :func:`_gif_screen_and_frames`
#   already makes). The worst measured at 8 MB is about 2–3 s; see
#   ``docs/OPERATIONS.md``.
#
# When nothing is removed (a picture with no metadata, the common map) the
# original object is returned, so a clean upload is never copied here; when
# something is removed the result is built with one allocation
# (:func:`bytes.join` over slices), never a growing buffer.

_ORIENTATION_KEY = "_qb_orientation"

#: The most metadata segments (JPEG), non-data chunks (PNG, WebP) or
#: extensions (GIF) a file may be built from before it is refused. An ordinary
#: picture has a few dozen; the cap is only ever met by a file made of a great
#: many empty ones to make the walk itself slow. Image data is not counted
#: (see the note above), so an honest large picture is never refused by it.
_MAX_PIECES = 4096

_TOO_MANY_PIECES = (
    "This picture is built from far more pieces than any ordinary one, which "
    "would be slow to read. It was not read."
)

# JPEG markers, classified exactly as Pillow's ``JpegImagePlugin.MARKER``
# classifies them (#1088), so this walk, :func:`_jpeg_profile` and the
# ``Image.open`` that follows cannot disagree about where a segment ends:
#
# * A marker Pillow reads a length for — ``SOF`` (frame), ``DHT``/``DAC``,
#   ``DQT``, ``DNL``/``DRI``/``DHP``/``EXP``, ``APPn`` and ``COM`` — carries a
#   two-byte length and a payload. ``SOS`` (``0xDA``) also does, but it is
#   handled on its own: its scan and everything after is copied whole.
# * A marker Pillow gives a ``None`` handler and no length — ``SOI``, ``EOI``
#   and the restarts ``RST0``–``RST7`` — is two bytes.
# * ``JPG`` and ``JPG0``–``JPG13`` Pillow also gives no handler and no
#   length, and steps over as two bytes; a byte not in its table at all
#   (``0x01`` to ``0xBF``) it meets with "no marker found" and refuses. Both
#   are refused here: were one kept as part of an opaque payload, Pillow
#   would resume scanning inside it and an ``APP`` segment hidden there would
#   be parsed after all.
#
# The stepping itself is :func:`_jpeg_header`, which the strip and the walk
# share and which ends at a scan or raises (#1096).
#
# A Pillow upgrade that changes the table is caught by
# ``test_the_marker_table_matches_pillow`` in ``tests/wiki/test_exif_open_bomb``.
_JPEG_LENGTH_MARKERS = (
    (frozenset(range(0xC0, 0xD0)) - {0xC8})  # SOF0-15 and DHT/DAC (not JPG)
    | {0xDB, 0xDC, 0xDD, 0xDE, 0xDF}  # DQT, DNL, DRI, DHP, EXP
    | frozenset(range(0xE0, 0xF0))  # APP0-APP15
    | {0xFE}  # COM
)
#: Of the length-carrying markers, the ones that are metadata and are dropped:
#: ``APP1``–``APP15`` and ``COM``. ``APP0`` (``0xE0``, the JFIF/JFXX marker)
#: is kept — it is a fixed, bounded marker Pillow reads cheaply for the DPI
#: and never with ``getexif``, and keeping it means a tool's export that
#: carries only JFIF is returned uncopied (#1088). An Adobe ``APP14``
#: (``0xEE``) is kept too, for the colour transform, by the rule in
#: :func:`_strip_jpeg`.
_JPEG_DROP_MARKERS = frozenset(range(0xE1, 0xF0)) | {0xFE}  # APP1-APP15, COM
#: Markers with no length that are kept as they are (two bytes).
_JPEG_STANDALONE_MARKERS = frozenset(range(0xD0, 0xD8)) | {0xD8, 0xD9}  # RST, SOI, EOI

#: An Adobe ``APP14`` segment is exactly this long (``"Adobe"`` + version +
#: two flag words + the transform byte) and is kept, because libjpeg — not
#: Pillow — reads the transform byte to tell YCCK from CMYK and YCbCr from RGB
#: (#1088); dropping it changes the stored colours. Any other ``APP14`` is
#: dropped like the rest.
_JPEG_APP14_LEN = 12

#: PNG chunks kept: the image itself, what it renders with (palette,
#: transparency, colour space, resolution), and an animation's control
#: chunks. Everything else — text, embedded ICC profiles, EXIF, and any
#: private or unknown ancillary chunk — is dropped before Pillow sees it.
_PNG_KEEP = frozenset(
    {
        b"IHDR",
        b"PLTE",
        b"tRNS",
        b"IDAT",
        b"IEND",
        b"acTL",
        b"fcTL",
        b"fdAT",
        b"gAMA",
        b"cHRM",
        b"sRGB",
        b"bKGD",
        b"pHYs",
        b"sBIT",
    }
)
#: PNG image-data chunks, not counted towards :data:`_MAX_PIECES`: libpng and
#: others write the pixels as many 8 KB ``IDAT``s, so a 40 MB PNG is thousands
#: of them, and counting them would refuse an honest picture (#1088).
_PNG_IMAGE_DATA = frozenset({b"IDAT", b"fdAT"})

#: WebP chunks dropped: EXIF, XMP and an embedded ICC profile. The image
#: chunks (``VP8``/``VP8L``/``VP8X``) and animation and alpha chunks are kept.
_WEBP_DROP = frozenset({b"EXIF", b"XMP ", b"ICCP"})
#: WebP image chunks, not counted towards :data:`_MAX_PIECES` (as with PNG):
#: a long animation is many ``ANMF`` frames, and the pixel/frame check bounds
#: those.
_WEBP_IMAGE = frozenset({b"VP8 ", b"VP8L", b"VP8X", b"ANIM", b"ANMF", b"ALPH"})

#: The VP8X feature-flag bits for the three dropped chunks, cleared so Pillow
#: does not look for a chunk that is no longer there (ICC 0x20, EXIF 0x08,
#: XMP 0x04).
_VP8X_METADATA_FLAGS = 0x20 | 0x08 | 0x04


def _joined(raw: bytes, parts: list, removed: bool) -> bytes:
    """The clean bytes from the kept *parts* (slices of *raw*), in one
    allocation; *raw* itself when nothing was removed, so a clean upload is
    not copied here at all."""
    if not removed:
        return raw
    return b"".join(parts)


_NO_SCAN = "Could not decode image: this JPEG has no picture in it"


def _jpeg_header(raw: bytes, *, strays: bool = False) -> Iterator[tuple[int, int, int]]:
    """Step through the JPEG in *raw* from its third byte to its first scan,
    **exactly as Pillow's** ``JpegImageFile._open`` **steps**, and give each
    thing met as ``(marker, start, end)``:

    * a segment with a length (``SOF``, ``DHT``, ``DQT``, ``APPn``, ``COM``
      and the rest of :data:`_JPEG_LENGTH_MARKERS`): the marker, its two
      length bytes and its payload;
    * a restart marker, two bytes;
    * an escaped ``0xFF`` (``FF 00``), as marker ``0x00``, two bytes;
    * last, the start of the first scan, as ``(0xDA, start, start)``.

    Bytes that are not ``0xFF`` and runs of ``0xFF`` are stepped over and not
    given, as Pillow steps over them.

    **It ends at a scan or it raises** (:class:`ImageError`); it never just
    stops. That is the whole of #1096's finding 1: the strip used to stop
    where it met something it did not expect and hand back what it had, which
    was the file as it came, and Pillow, which does not stop at the same
    places, went on to the metadata behind them. So everything Pillow would
    refuse is refused here, and so is everything Pillow would step past that
    no decodable JPEG has before its scan: a segment whose length is under
    two (Pillow reads the two bytes and nothing more), an end-of-image or a
    second start-of-image (Pillow gives both no handler and carries on), a
    marker Pillow has no length for (``JPG``, ``JPG0`` to ``JPG13``: the
    same), a marker with no length bytes after it, and the end of the file.
    With *strays* the end-of-image and the second start-of-image are stepped
    over as Pillow does and given as two-byte markers, for the walk that
    profiles a file (:func:`_jpeg_walk`), which must see what the decoder
    would see, not refuse it.

    Shared by :func:`_strip_jpeg` and :func:`_jpeg_walk`, so the two cannot
    disagree about where a segment begins and ends. The steps are counted
    against :data:`_MAX_PIECES`.
    """
    at, end, pieces = 2, len(raw), 0
    while True:
        pieces += 1
        if pieces > _MAX_PIECES:
            raise ImageTooLarge(_TOO_MANY_PIECES)
        if at >= end:
            raise ImageError(_NO_SCAN)
        if raw[at] != 0xFF:
            # Pillow reads on a byte at a time to the next 0xFF.
            at = raw.find(0xFF, at)
            if at < 0:
                raise ImageError(_NO_SCAN)
            continue
        if at + 1 >= end:  # 0xFF and then the end: Pillow refuses
            raise ImageError(_NO_SCAN)
        marker = raw[at + 1]
        if marker == 0xFF:  # a fill byte: the second 0xFF starts the marker
            at += 1
            continue
        if marker == 0x00:  # an escaped 0xFF outside a scan: Pillow skips it
            yield 0x00, at, at + 2
            at += 2
            continue
        if marker == 0xDA:  # start of scan: Pillow reads no further
            yield 0xDA, at, at
            return
        if marker in _JPEG_STANDALONE_MARKERS:  # SOI, EOI, RST: no length
            if marker in (0xD8, 0xD9) and not strays:
                raise ImageError(_NO_SCAN)
            yield marker, at, at + 2
            at += 2
            continue
        if marker not in _JPEG_LENGTH_MARKERS:
            # 0x01 to 0xBF Pillow refuses ("no marker found"); JPG and
            # JPG0-13 it steps over as two bytes. Neither is in a JPEG that
            # decodes, and libjpeg refuses them all.
            raise ImageError(f"Could not decode image: bad JPEG marker 0x{marker:02X}")
        if at + 3 >= end:  # no length bytes: Pillow refuses
            raise ImageError(_NO_SCAN)
        length = (raw[at + 2] << 8) | raw[at + 3]
        if length < 2 or at + 2 + length > end:
            # Under two, Pillow reads the length and nothing else and goes on
            # from there; past the end, it refuses. Neither is followed.
            raise ImageError("Could not decode image: bad JPEG segment length")
        yield marker, at, at + 2 + length
        at += 2 + length


def _strip_jpeg(raw: bytes) -> tuple[bytes, int]:
    """A JPEG with every ``APPn`` (but ``APP0`` JFIF and a 12-byte Adobe
    ``APP14``) and ``COM`` segment removed, and the orientation of its first EXIF ``APP1``
    (``(bytes, orientation)``). The tables, the frame and the scan are kept;
    the scan and everything after it is copied in one piece, so only the
    segments before the scan are walked, by :func:`_jpeg_header`, which steps
    as Pillow steps and refuses (:class:`ImageError`) a file that does not
    reach a scan. **There is no other way out of this function**: what is
    handed back is always the whole header, classified segment by segment,
    and the scan (#1096)."""
    mv = memoryview(raw)
    parts: list = [mv[:2]]  # SOI
    orientation, exif_seen, removed = 1, False, False
    for marker, at, seg_end in _jpeg_header(raw):
        if marker == 0x00:  # an escaped 0xFF: not copied
            removed = True
            continue
        if marker == 0xDA:  # start of scan: the rest of the file is entropy
            parts.append(mv[at:])
            return _joined(raw, parts, removed), orientation
        if marker in _JPEG_STANDALONE_MARKERS:  # a restart marker: two bytes
            parts.append(mv[at:seg_end])
            continue
        drop = marker in _JPEG_DROP_MARKERS
        if marker == 0xEE:  # APP14: kept only if it is the 12-byte Adobe one
            payload = raw[at + 4 : seg_end]
            drop = not (payload[:5] == b"Adobe" and len(payload) == _JPEG_APP14_LEN)
        elif marker == 0xE1 and not exif_seen:
            payload = raw[at + 4 : seg_end]
            if payload[:6] == b"Exif\x00\x00":
                exif_seen = True
                orientation = exif_orientation(bytes(payload))
        if drop:
            removed = True
        else:
            parts.append(mv[at:seg_end])
    # Not reached: the walk ends at a scan or raises.
    raise ImageError(_NO_SCAN)


def _strip_png(raw: bytes) -> tuple[bytes, int]:
    """A PNG reduced to :data:`_PNG_KEEP`, with the orientation of its first
    ``eXIf`` chunk."""
    mv = memoryview(raw)
    parts: list = [mv[:8]]  # the signature
    at, end, pieces, orientation, exif_seen, removed = 8, len(raw), 0, 1, False, False
    while at + 12 <= end:
        length = int.from_bytes(raw[at : at + 4], "big")
        kind = raw[at + 4 : at + 8]
        chunk_end = at + 12 + length
        if length < 0 or chunk_end > end:
            # A chunk that runs past the end: the file is truncated. Hand
            # Pillow the tail exactly as it is, rather than dropping it, so a
            # cut-short upload reads its header (from the intact IHDR) and
            # fails later in the decode, as it did before this strip — not
            # earlier, at the open, which would move where it is refused.
            # Only a chunk that would have been kept whole, though (#1096):
            # a cut-short text, profile or EXIF chunk is dropped like a
            # whole one, so that nothing rests on what Pillow does with one.
            if kind in _PNG_KEEP:
                parts.append(mv[at:])
            removed = True
            at = end
            break
        if kind not in _PNG_IMAGE_DATA:  # image data is not counted (#1088)
            pieces += 1
            if pieces > _MAX_PIECES:
                raise ImageTooLarge(_TOO_MANY_PIECES)
        if kind == b"eXIf" and not exif_seen:
            exif_seen = True
            orientation = exif_orientation(bytes(raw[at + 8 : at + 8 + length]))
        if kind in _PNG_KEEP:
            parts.append(mv[at:chunk_end])
        else:
            removed = True
        if kind == b"IEND":
            at = end  # nothing after it is read, by Pillow or here
            break
        at = chunk_end
    if at < end:
        # Under twelve bytes left that are not a chunk: the end of a file cut
        # short. Kept if it is the start of a chunk that is kept, or too
        # short to say; dropped if it names any other chunk, which in eleven
        # bytes could still be three bytes of text.
        if end - at < 8 or raw[at + 4 : at + 8] in _PNG_KEEP:
            parts.append(mv[at:])
        else:
            removed = True
    return _joined(raw, parts, removed), orientation


def _strip_webp(raw: bytes) -> tuple[bytes, int]:
    """A WebP with its EXIF, XMP and ICC chunks removed (and the VP8X flags
    that name them cleared), with the orientation of its first EXIF chunk."""
    head = bytearray(raw[:12])  # RIFF header and the WEBP tag
    parts: list = [head]
    at, end, pieces, orientation, exif_seen, removed = 12, len(raw), 0, 1, False, False
    vp8x = None
    mv = memoryview(raw)
    while at + 8 <= end:
        kind = raw[at : at + 4]
        size = int.from_bytes(raw[at + 4 : at + 8], "little")
        chunk_end = at + 8 + size + (size & 1)
        if chunk_end > end:
            chunk_end = end  # the last chunk, possibly without its pad byte
        if kind not in _WEBP_IMAGE:  # image data is not counted (#1088)
            pieces += 1
            if pieces > _MAX_PIECES:
                raise ImageTooLarge(_TOO_MANY_PIECES)
        if kind == b"EXIF" and not exif_seen:
            exif_seen = True
            orientation = exif_orientation(bytes(raw[at + 8 : at + 8 + size]))
        if kind in _WEBP_DROP:
            removed = True
        else:
            if kind == b"VP8X" and vp8x is None:
                vp8x = sum(len(p) for p in parts)
            parts.append(mv[at:chunk_end])
        at = chunk_end
    if vp8x is not None:
        # The VP8X flags are in the first chunk, which is the ``head`` bytearray
        # when VP8X leads (it always does); clear the bits for what was dropped.
        joined = bytearray(b"".join(parts))
        if vp8x + 8 < len(joined):
            before = joined[vp8x + 8]
            joined[vp8x + 8] = before & (~_VP8X_METADATA_FLAGS & 0xFF)
            removed = removed or joined[vp8x + 8] != before
        joined[4:8] = (len(joined) - 8).to_bytes(4, "little")
        return bytes(joined), orientation
    if removed:
        joined = bytearray(b"".join(parts))
        joined[4:8] = (len(joined) - 8).to_bytes(4, "little")
        return bytes(joined), orientation
    return raw, orientation


def _strip_gif(raw: bytes) -> tuple[bytes, int]:
    """A GIF with its comment, plain-text and application extensions removed.
    A GIF has no orientation, so 1. The graphic-control extensions (frame
    timing and the transparent index) and the image data are kept.

    The extensions are counted towards :data:`_MAX_PIECES`; the frames are
    bounded by :func:`_gif_screen_and_frames` instead (it runs first and
    refuses too many in its own words). The sub-block walk steps byte by byte
    and is bounded only by the file size — the same walk that function
    already makes (#1088)."""
    if len(raw) < 13:
        return raw, 1
    at = 13
    if raw[10] & 0x80:  # a global colour table
        at += 3 * (2 << (raw[10] & 7))
    mv = memoryview(raw)
    parts: list = [mv[:at]]
    end, pieces, removed = len(raw), 0, False

    def sub_blocks_end(pos: int) -> int:
        while pos < end:
            n = raw[pos]
            pos += 1 + n
            if n == 0:
                break
        return pos

    while at < end:
        block = raw[at]
        if block == 0x3B:  # trailer
            parts.append(mv[at : at + 1])
            break
        if block == 0x21:  # an extension
            pieces += 1
            if pieces > _MAX_PIECES:
                raise ImageTooLarge(_TOO_MANY_PIECES)
            if at + 2 > end:
                break
            label = raw[at + 1]
            nxt = sub_blocks_end(at + 2)
            if label == 0xF9:  # a graphic-control extension: kept
                parts.append(mv[at:nxt])
            else:  # comment, plain-text or application extension: dropped
                removed = True
            at = nxt
            continue
        if block == 0x2C:  # an image descriptor
            if at + 10 > end:
                break
            start = at
            at += 10
            if raw[start + 9] & 0x80:  # a local colour table
                at += 3 * (2 << (raw[start + 9] & 7))
            at += 1  # the LZW minimum-code-size byte
            at = sub_blocks_end(at)
            parts.append(mv[start:at])
            continue
        # Any other byte is no block. Pillow does not refuse it: it steps
        # over the byte and reads on, to whatever extension comes next, so
        # stopping here and handing back the file as it came would hand
        # Pillow the comments behind it (#1096; the frame walk in
        # :func:`read_header` refused such a file first, and still does).
        raise ImageError("Could not decode image: bad GIF block")
    return _joined(raw, parts, removed), 1


def _sanitise(raw: bytes) -> tuple[bytes, int]:
    """*raw* with every scrap of metadata removed, and the EXIF orientation
    read from what is removed (``(clean_bytes, orientation)``). The bytes
    handed to :func:`Image.open` for an upload or an import always pass
    through here first (#1087), so nothing a file carries but its structure
    and its pixels is ever parsed by Pillow. ``clean_bytes`` is *raw* itself
    when there was nothing to remove. A kind not recognised here is returned
    unchanged: Pillow refuses it, in :func:`read_header`."""
    if raw[:2] == b"\xff\xd8":
        return _strip_jpeg(raw)
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return _strip_png(raw)
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return _strip_webp(raw)
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        return _strip_gif(raw)
    return raw, 1


def _open_sanitised(raw: bytes) -> "Image.Image":
    """``Image.open`` of *raw* with its metadata stripped first
    (:func:`_sanitise`), the one place in this module that opens upload or
    import bytes (#1087). The orientation read while stripping is left on the
    image under :data:`_ORIENTATION_KEY`."""
    clean, orientation = _sanitise(raw)
    img = Image.open(io.BytesIO(clean))
    img.info[_ORIENTATION_KEY] = orientation
    return img


def _orientation(img) -> int:
    """The orientation (1 to 8) read from the metadata while it was stripped
    (:func:`_open_sanitised`), 1 if the image was not opened through there."""
    return int(img.info.get(_ORIENTATION_KEY, 1))


def _upright(img, orientation: int):
    """The loaded picture *img* turned the way *orientation* says, as a new
    picture; *img* itself when it is upright already (1), with nothing
    copied.

    **img is closed, and its pixels are let go, before the turned picture is
    made**, whoever else still holds it: that is the point. The picture is
    turned a strip at a time into a temporary file (in memory when it is
    small, :data:`_UPRIGHT_STRIP_BYTES`), the original is closed, and the
    turned picture is read back from the strips. So one copy of the pixels is
    held at any moment, and a strip. ``transpose`` alone holds both.

    The palette and what is left of ``info`` (transparency) go with it.
    """
    method = _UPRIGHT_METHOD.get(orientation)
    if method is None:
        return img
    width, height = img.size
    turned = method in (
        Image.Transpose.TRANSPOSE,
        Image.Transpose.ROTATE_270,
        Image.Transpose.TRANSVERSE,
        Image.Transpose.ROTATE_90,
    )
    out_width, out_height = (height, width) if turned else (width, height)
    # Rows of the turned picture a strip, by four bytes a pixel.
    rows = max(1, _UPRIGHT_STRIP_BYTES // (4 * out_width))
    mode, info = img.mode, dict(img.info)
    palette = None
    if img.palette is not None:
        palette_mode = img.palette.mode
        palette = (img.getpalette(palette_mode), palette_mode)

    with tempfile.SpooledTemporaryFile(max_size=_UPRIGHT_STRIP_BYTES) as strips:
        sizes: list[int] = []
        for top in range(0, out_height, rows):
            bottom = min(top + rows, out_height)
            # The part of the original that rows ``top`` to ``bottom`` of the
            # turned picture come from: a band of its rows, or of its columns.
            if method is Image.Transpose.FLIP_LEFT_RIGHT:
                box = (0, top, width, bottom)
            elif method in (
                Image.Transpose.ROTATE_180,
                Image.Transpose.FLIP_TOP_BOTTOM,
            ):
                box = (0, height - bottom, width, height - top)
            elif method in (Image.Transpose.TRANSPOSE, Image.Transpose.ROTATE_270):
                box = (top, 0, bottom, height)
            else:  # TRANSVERSE, ROTATE_90
                box = (width - bottom, 0, width - top, height)
            strip = img.crop(box).transpose(method).tobytes()
            sizes.append(len(strip))
            strips.write(strip)
            del strip
        img.close()

        out = Image.new(mode, (out_width, out_height))
        if palette is not None:
            out.putpalette(*palette)
        out.info = info
        strips.seek(0)
        for n, top in enumerate(range(0, out_height, rows)):
            bottom = min(top + rows, out_height)
            strip = Image.frombytes(
                mode, (out_width, bottom - top), strips.read(sizes[n])
            )
            out.paste(strip, (0, top))
            del strip
    return out


class ImageTooLarge(ImageError):
    """A picture with more pixels than this server checks."""


def _millions(pixels: int) -> str:
    if pixels < 1_000_000:
        return f"{pixels:,} pixels"
    # Two places, so that a picture just over the bound does not read as
    # the same number as the bound.
    millions = f"{pixels / 1_000_000:.2f}".rstrip("0").rstrip(".")
    return f"{millions} million pixels"


def _raw_bytes(source) -> bytes:
    """The bytes behind *source* (a ``BytesIO``, a path, or a file object),
    without disturbing it for a reader that opens it again."""
    if hasattr(source, "getvalue"):
        return source.getvalue()
    if hasattr(source, "read"):
        pos = source.tell()
        source.seek(0)
        try:
            return source.read()
        finally:
            source.seek(pos)
    with open(source, "rb") as fh:
        return fh.read()


def _gif_screen_and_frames(raw: bytes) -> tuple[int, int, int]:
    """``(screen_width, screen_height, frames)`` of the GIF in *raw*, by
    walking its blocks in the bytes without decoding anything.

    Pillow sizes a GIF from its *logical screen* at open, but each frame
    carries its own position and size, and on decode Pillow **grows** the
    image to any frame that reaches past the screen — and allocates at that
    larger size (``GifImagePlugin`` ``_seek``: ``self._size = max(...)``).
    ``n_frames`` steps over the frames without updating ``size``, so the
    header check never sees it: a 48 KB file whose screen is 1×1 and whose
    second frame is 8000×8000 reports ``(1, 1, 2)`` and peaks over 1 GB on
    decode (#1078). So every frame's extent is checked here, against the
    screen, before anything is decoded; a frame that reaches past the screen
    (or is itself larger than it) is refused as a damaged upload, which it
    is. ``seek`` is not used — it is what allocates.

    Linear and bounded: each step moves forward, sub-blocks are skipped by
    their length, and the walk stops once it has seen more than
    :data:`GIF_MAX_FRAMES`.
    """
    if raw[:6] not in (b"GIF87a", b"GIF89a"):
        raise ImageError("Could not decode image: not a GIF")
    if len(raw) < 13:
        raise ImageError("Could not decode image: truncated GIF header")
    screen_w = raw[6] | (raw[7] << 8)
    screen_h = raw[8] | (raw[9] << 8)
    flags = raw[10]
    at = 13
    if flags & 0x80:  # a global colour table
        at += 3 * (2 << (flags & 7))
    frames = 0
    end = len(raw)

    def skip_sub_blocks(pos: int) -> int:
        while pos < end:
            n = raw[pos]
            pos += 1
            if n == 0:
                return pos
            pos += n
        return pos

    while at < end:
        block = raw[at]
        if block == 0x3B:  # trailer
            break
        if block == 0x21:  # an extension: a label, then sub-blocks
            at = skip_sub_blocks(at + 2)
            continue
        if block == 0x2C:  # an image descriptor
            if at + 10 > end:
                break
            x = raw[at + 1] | (raw[at + 2] << 8)
            y = raw[at + 3] | (raw[at + 4] << 8)
            w = raw[at + 5] | (raw[at + 6] << 8)
            h = raw[at + 7] | (raw[at + 8] << 8)
            fl = raw[at + 9]
            if w > screen_w or h > screen_h or x + w > screen_w or y + h > screen_h:
                raise ImageTooLarge(
                    "This GIF has a frame larger than the picture itself, "
                    "which no ordinary GIF does. It was not read."
                )
            frames += 1
            at += 10
            if fl & 0x80:  # a local colour table
                at += 3 * (2 << (fl & 7))
            at += 1  # the LZW minimum-code-size byte
            at = skip_sub_blocks(at)
            if frames > GIF_MAX_FRAMES:
                break
            continue
        # Any other byte here is a malformed stream.
        raise ImageError("Could not decode image: bad GIF block")
    return screen_w, screen_h, max(frames, 1)


def read_header(source) -> tuple[int, int, int, str, str]:
    """``(width, height, frames, format, mode)`` of the picture in *source*
    (a path or a file object), from its header alone. The width and height
    are the picture's as it will be stored: one whose EXIF orientation turns
    it a quarter (5 to 8) has them the other way round from its stored rows
    (#1079). Nothing is decoded: the
    frame count is what the file says it holds (a GIF's is found by walking
    its frame descriptors in the bytes, :func:`_gif_screen_and_frames`, which
    also refuses a frame larger than the screen — never by ``n_frames`` or
    ``seek``, which on a GIF allocate at the frame's size, #1078).
    :class:`ImageTooLarge` for one Pillow itself will not open for size;
    :class:`ImageError` for one whose header cannot be read.
    """
    try:
        raw = _raw_bytes(source)
        with warnings.catch_warnings():
            # Pillow warns past 89 MP and refuses past 178 MP. The bounds
            # here are lower than both, so the warning says nothing new; and
            # where warnings are errors it would be a 500.
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            # A GIF's frames are walked and bounded before anything is opened,
            # as before (#1078): that walk is what refuses one with too many
            # frames, in its own words, ahead of the metadata strip's own
            # refusal for a file built from too many pieces.
            gif_dims = (
                _gif_screen_and_frames(raw)
                if raw[:6] in (b"GIF87a", b"GIF89a")
                else None
            )
            # Opened with its metadata stripped first (#1087): the header read
            # is where a file's metadata would otherwise be parsed, before the
            # pixel check and outside the lock.
            with _open_sanitised(raw) as img:
                width, height = img.size
                fmt = img.format or ""
                mode = img.mode
                if gif_dims is not None:
                    width, height, frames = gif_dims
                else:
                    frames = int(getattr(img, "n_frames", 1) or 1)
                    if _orientation(img) >= 5:
                        # Stored on its side, and turned before it is kept
                        # (#1079): the size told is the one it will have.
                        width, height = height, width
                return width, height, frames, fmt, mode
    except ImageError:
        raise
    except Image.DecompressionBombError as exc:
        most = 2 * (Image.MAX_IMAGE_PIXELS or 0)
        raise ImageTooLarge(
            f"This picture has more than {_millions(most)}, "
            "which is more than this server opens."
        ) from exc
    except Exception as exc:  # noqa: BLE001 — any unreadable header, told plainly
        raise ImageError(f"Could not decode image: {exc}") from exc


#: The frame markers of a JPEG (``SOF0`` to ``SOF15``, less the three in that
#: range that are not frames), and those among them that are progressive.
_JPEG_FRAMES = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}
_JPEG_PROGRESSIVE_FRAMES = frozenset({0xC2, 0xC6, 0xCA, 0xCE})


def _jpeg_walk(raw: bytes) -> tuple[bool, int, int]:
    """``(progressive, scans, frame)`` of the JPEG in *raw*, by walking its
    markers in the bytes. Nothing is decoded. Entropy data is jumped over
    with :meth:`bytes.find` so a large file is not walked byte by byte, and
    the walk stops once the scans pass :data:`_JPEG_MAX_SCANS`.

    *progressive* here means "libjpeg will hold the whole picture's
    coefficients while it reads", which is what costs the memory, and that is
    wider than the ``SOF2`` frame Pillow calls progressive. libjpeg does it
    for every progressive frame type (``SOF2``, ``SOF6``, and the
    arithmetic-coded ``SOF10`` and ``SOF14``), and for a sequential file
    whose scans do not each carry every component (``jdinput.c``:
    ``comps_in_scan < num_components`` sets ``has_multiple_scans``). So all
    of those count, as does any file with more than one scan.

    *frame* is the marker byte of the file's frame (``0xC0`` for a baseline
    ``SOF0``), for the one question asked of it: may this file be decoded
    smaller (:data:`_JPEG_SCALED_FRAMES`, #1096)? It is 0, which is "no",
    unless the walk read exactly one frame and then a scan after it: for a
    file with no frame before its first scan, with two, or whose header the
    walk stopped in. libjpeg refuses the first two itself.

    The header, to the first scan, is stepped through by
    :func:`_jpeg_header`, the stepper the strip uses, which steps as Pillow
    does: over an escaped ``0xFF`` (``FF 00``), and over an end-of-image or a
    second start-of-image before the scan. Until #1096 this walk stopped at
    each of those, and read a progressive file that had one before its frame
    as an ordinary one of no scans: its weight and the scan cap were then
    never asked. :class:`ImageError` for a file with no scan, which nothing
    opens."""
    progressive = False
    scans = 0
    components = 0
    frames: list[int] = []
    frame = 0
    end = len(raw)
    # To the first scan, by the stepper the strip uses, stepping over a stray
    # end-of-image or start-of-image as Pillow does (#1096): the two cannot
    # then disagree about where a segment ends, and a file the decoder would
    # read on in is read on in here.
    at = end
    for marker, start, _stop in _jpeg_header(raw, strays=True):
        if marker == 0xDA:
            at = start
            break
        if marker in _JPEG_PROGRESSIVE_FRAMES:
            progressive = True
        if marker in _JPEG_FRAMES:
            frames.append(marker)
            if start + 9 < end:
                components = raw[start + 9]
    # From the first scan on, as libjpeg reads: over each scan's entropy data
    # to the next marker, counting the scans.
    while at < end - 1:
        if raw[at] != 0xFF:
            nxt = raw.find(0xFF, at)
            if nxt < 0:
                break
            at = nxt
            continue
        marker = raw[at + 1]
        if marker == 0xFF:  # a fill byte
            at += 1
            continue
        at += 2
        if marker == 0x00:  # an escaped 0xFF outside a scan: all step over it
            continue
        if marker == 0xD9:  # end of image
            break
        if marker in _JPEG_STANDALONE_MARKERS:  # SOI, EOI, RST: no length
            continue
        if marker != 0xDA and marker not in _JPEG_LENGTH_MARKERS:
            break  # a marker with no length: libjpeg stops here too
        if at + 1 >= end:
            break
        length = (raw[at] << 8) | raw[at + 1]
        if marker in _JPEG_PROGRESSIVE_FRAMES:
            progressive = True
        if marker in _JPEG_FRAMES and at + 7 < end:
            components = raw[at + 7]
        if marker == 0xDA:  # a scan
            scans += 1
            if scans == 1 and len(frames) == 1:
                frame = frames[0]
            if scans > 1 or (at + 2 < end and raw[at + 2] < components):
                progressive = True
            if scans > _JPEG_MAX_SCANS:
                break
            at += length
            while True:  # over the entropy data to the next real marker
                nxt = raw.find(0xFF, at)
                if nxt < 0 or nxt + 1 >= end:
                    at = end
                    break
                following = raw[nxt + 1]
                if following == 0x00 or 0xD0 <= following <= 0xD7:
                    at = nxt + 2
                    continue
                at = nxt
                break
            continue
        at += length
    return progressive, scans, frame


def _jpeg_profile(raw: bytes) -> tuple[bool, int]:
    """``(progressive, scans)`` of the JPEG in *raw*: :func:`_jpeg_walk`,
    without the frame."""
    progressive, scans, _frame = _jpeg_walk(raw)
    return progressive, scans


def _scaled(width: int, height: int, scale: int) -> tuple[int, int]:
    """The size libjpeg decodes a *width* × *height* JPEG to at one part in
    *scale*: each side divided and rounded up (``jdmaster.c``; Pillow's
    ``draft`` computes the same)."""
    return -(-width // scale), -(-height // scale)


def _progressive_ceiling(max_pixels: int, cmyk: bool) -> int:
    """The most header pixels a progressive (or multi-scan) JPEG may have and
    be decoded at half size: see :data:`_PROGRESSIVE_BUDGET_BYTES`."""
    coefficients = _PROGRESSIVE_COEFFICIENT_BYTES[cmyk]
    # Beside the coefficients, the picture at half size: four bytes a pixel
    # of a quarter of the pixels, so one byte for each pixel of the header.
    # (A CMYK one's second copy is made after the coefficients are let go.)
    return _PROGRESSIVE_BUDGET_BYTES * max_pixels // (coefficients + 1)


def _plan(source, max_pixels: int, generous: bool) -> tuple[int, int, int, int]:
    """:func:`check_pixels`, and what it found: ``(width, height, frames,
    scale)``. *scale* is 1 for a picture that is decoded as it is, and 2, 4
    or 8 for a JPEG over the bound that is decoded at that fraction of its
    size (#1096), in which case the width and height are the smaller ones:
    what will be stored."""
    width, height, frames, fmt, mode = read_header(source)
    weight = 1
    copies = 1
    kind = "picture"
    still = "a JPEG or a PNG"
    # For a kind of JPEG that is made smaller: the most header pixels of it
    # that are, and what the refusal past that calls it.
    ceiling, shrunk_kind, baseline_may_be_larger = 0, "", False
    whole = None  # the most pixels held whole, where the weight does not say
    if fmt in {"JPEG", "MPO"}:
        frames = 1
        # Walked in the bytes Pillow and libjpeg are handed, which are the
        # stripped ones (#1087): the walk and the decoder then read the same
        # markers up to the first scan, and nothing the strip removes can
        # stand between them. One copy at most, let go before the decode.
        stripped, _orientation_unused = _sanitise(_raw_bytes(source))
        progressive, scans, frame = _jpeg_walk(stripped)
        del stripped
        if scans > _JPEG_MAX_SCANS:
            raise ImageTooLarge(
                f"This JPEG has more than {_JPEG_MAX_SCANS} scans, which no "
                "ordinary one does and which would be slow to read. It was "
                "not read."
            )
        cmyk = mode == "CMYK"
        if cmyk:
            weight, kind, still = _CMYK_WEIGHT, "CMYK picture", "an RGB JPEG or a PNG"
            copies = _CMYK_WEIGHT
        if progressive and not generous and _JPEG_PROGRESSIVE_WEIGHT > weight:
            weight, kind, still = (
                _JPEG_PROGRESSIVE_WEIGHT,
                "progressive JPEG",
                "a baseline JPEG",
            )
        if progressive and cmyk and not generous:
            # Its coefficients are eight bytes a pixel, not six, so half the
            # bound is too many of it held whole: see the weight.
            whole = max_pixels // _CMYK_PROGRESSIVE_WEIGHT
            kind, still = "progressive JPEG", "a baseline JPEG"
        if not generous and frame in _JPEG_SCALED_FRAMES:
            if progressive:
                shrunk_kind = "progressive JPEG"
                ceiling = _progressive_ceiling(max_pixels, cmyk)
                baseline_may_be_larger = JPEG_SHRINK_MAX_PIXELS > ceiling
            else:
                shrunk_kind = "CMYK JPEG" if cmyk else "JPEG"
                ceiling = JPEG_SHRINK_MAX_PIXELS
    elif fmt == "WEBP":
        weight, kind, still = _WEBP_WEIGHT, "WebP picture", "an RGB JPEG or a PNG"
    elif mode == "CMYK":
        weight, kind, still = _CMYK_WEIGHT, "CMYK picture", "an RGB JPEG or a PNG"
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
        return width, height, frames, 1
    largest = max_pixels // weight if whole is None else whole
    if total <= largest:
        return width, height, frames, 1
    # Over the bound. A JPEG libjpeg can decode smaller is, up to the ceiling
    # its kind has; everything else is refused, with nothing decoded.
    if total <= ceiling:
        for scale in _JPEG_SCALES:
            small = _scaled(width, height, scale)
            if small[0] * small[1] * copies <= max_pixels:
                return *small, frames, scale
    words = f"This picture is {size}, {_millions(total)} in all. "
    if total > ceiling > largest:
        # A kind that is made smaller, and this one is past where that stops.
        words += f"The largest {shrunk_kind} taken here is {_millions(ceiling)}."
        if baseline_may_be_larger:
            words += (
                f" As a baseline JPEG it may be {_millions(JPEG_SHRINK_MAX_PIXELS)}."
            )
        raise ImageTooLarge(words)
    words += f"The largest {kind} taken here is {_millions(largest)}."
    if weight > 1:
        words += f" As {still} it may be {_millions(max_pixels)}."
    if (
        not generous
        and fmt not in {"JPEG", "MPO"}
        and frames == 1
        and total <= JPEG_SHRINK_MAX_PIXELS
    ):
        # Only a JPEG can be decoded smaller than it is (#1096), and a still
        # picture is all a JPEG can be.
        words += (
            " A JPEG of the same picture may be larger, up to "
            f"{_millions(JPEG_SHRINK_MAX_PIXELS)}: it is made smaller as it "
            "is stored."
        )
    raise ImageTooLarge(words)


def check_pixels(
    source, max_pixels: int, *, generous: bool = False
) -> tuple[int, int, int]:
    """Refuse the picture in *source* (:class:`ImageTooLarge`) if it has more
    than *max_pixels* over all its frames, or a side over
    :data:`MAX_SIDE_PIXELS`; ``(width, height, frames)`` if it has not. Read
    from the header: nothing is decoded, so this costs the same for a picture
    of any size, and it is asked before anything that does decode.

    One kind of picture over the bound is not refused: a JPEG in the backend
    (not *generous*) that libjpeg can decode smaller, up to the ceiling its
    kind has (#1096, :data:`JPEG_SHRINK_MAX_PIXELS`). The width and height
    answered for it are the ones it will be stored at, which are within the
    bound.

    *generous* is set by a caller whose decode runs in the worker (1 GB), not
    the backend (512 MB): a map. A progressive JPEG is weighted only in the
    backend (:data:`_JPEG_PROGRESSIVE_WEIGHT`), where it would not otherwise
    fit.

    Frames are counted because each is decoded at the full size, with two
    exceptions. A JPEG that says it holds more than one picture is a
    photograph with a second, smaller one packed behind it (a phone's HDR
    gain map, or its depth map), and only the first is ever read. And an
    animated GIF is held to what it was measured to cost, which goes mostly
    by the size of one frame (:func:`_check_animated_gif`).
    """
    width, height, frames, _scale = _plan(source, max_pixels, generous)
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


class _Pieces:
    """What a still picture is written to: the pieces as they come, joined
    once at the end (:meth:`joined`). ``write`` and nothing else, as
    :class:`_Capped` has.

    Not a ``BytesIO``, which grows by being moved: while it moves, the old
    buffer and the new are both held, beside the picture. That was 10 MB more
    for the worst picture taken, in a process that had freed a large picture
    before (glibc then keeps buffers of this size in the heap, where growing
    one copies it), and a picture that is turned (#1079) always has. The
    pieces are joined after the picture is let go, so the two are never held
    beside it."""

    def __init__(self) -> None:
        self._pieces: list[bytes] = []

    def write(self, data) -> int:
        self._pieces.append(bytes(data))
        return len(data)

    def joined(self) -> bytes:
        pieces, self._pieces = self._pieces, []
        return b"".join(pieces)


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
    data: bytes,
    max_bytes: int | None = None,
    *,
    max_pixels: int,
    generous: bool = False,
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

    A picture whose EXIF says it is to be turned or mirrored to be seen
    upright (``Orientation`` 2 to 8) is turned before the EXIF is stripped,
    so that it is stored the way every viewer showed it (#1079,
    :func:`_upright`). It costs no more memory than one that is not.

    A JPEG over the bound is not refused but made smaller: libjpeg decodes
    it at a half, a quarter or an eighth of its size as it reads it, whichever
    is the largest that is within the bound, and that is stored (#1096,
    :func:`_decode_smaller`). Only up to a ceiling its kind of JPEG has
    (:func:`_plan`), past which it is refused like any other picture over the
    bound, with nothing decoded; and never a map (*generous*). A picture
    within the bound is decoded exactly as it was before.

    A WebP comes out as a JPEG, or as a PNG if it has transparency or was
    stored without loss. Encoding a WebP took up to 35 bytes a pixel, nine
    times what the picture itself takes, and how much depends on what is in
    the picture; the JPEG and PNG encoders take nothing to speak of.
    """
    limit = settings.media_max_upload_bytes if max_bytes is None else max_bytes
    if len(data) > limit:
        raise ImageError(f"Image exceeds maximum size of {limit // (1024 * 1024)} MB")

    mime = allowed_image_type(data)
    *_size, scale = _plan(io.BytesIO(data), max_pixels, generous)

    with _one_picture_at_a_time(), warnings.catch_warnings():
        # Under both of Pillow's own limits by now (check_pixels), so its
        # warning has nothing to say; see read_header.
        warnings.simplefilter("ignore", Image.DecompressionBombWarning)
        if scale == 1:
            return _reencode(data, mime, limit)
        # A JPEG over the bound and under its ceiling: decoded smaller (#1096).
        return _reencode(data, mime, limit, scale)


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


#: What is said of a JPEG over the bound whose smaller decode did not take.
#: It is refused: decoding it as it is is what the bound is there to stop.
_NOT_SMALLER = (
    "This picture is larger than this server keeps, and it could not be made "
    "smaller on the way in. A smaller copy of it will be taken."
)


def _decode_smaller(img, scale: int) -> None:
    """Set the JPEG *img*, opened and not yet loaded, to be decoded at one
    part in *scale* of its size (#1096), or refuse it (:class:`ImageError`).
    Never returns with *img* still set to load at full size.

    ``Image.draft`` is asked, and then what it did is checked, because it
    answers ``None`` both when it has done it and when it has not (a file
    that is not a one-tile JPEG, or one whose decoder was configured
    already), and because Pillow does not check libjpeg's rows against the
    size it expects (see the note at :data:`_JPEG_SCALED_FRAMES`). It reads
    nothing from the file: it changes the size and the decoder's settings of
    the image already opened from the stripped bytes (#1087), so nothing
    :func:`_sanitise` removed is read by it.
    """
    width, height = img.size
    want = _scaled(width, height, scale)
    if img.format != "JPEG" or scale not in _JPEG_SCALES:
        raise ImageError(_NOT_SMALLER)
    # Asked for by the sides rounded *down*: ``draft`` picks the largest
    # scale that leaves the picture no smaller than the size it is given.
    img.draft(None, (max(1, width // scale), max(1, height // scale)))
    if img.size != want or getattr(img, "decoderconfig", None) != (scale, 0):
        raise ImageError(_NOT_SMALLER)


def _reencode(data: bytes, mime: str, limit: int, scale: int = 1) -> tuple[str, bytes]:
    """The decode and the re-encode: :func:`validate_and_reencode`'s second
    half, and never to be called before its first. *limit* is the cap the
    upload had, which a GIF's output is held to a multiple of. *scale* is
    what :func:`_plan` found: 1, or the fraction of its size a JPEG over the
    bound is decoded at (#1096)."""
    try:
        # Metadata stripped once (#1087), and the orientation it carried read
        # from what was stripped (#1079). Opened twice on the one clean copy —
        # ``verify`` leaves the file at its end, so a second open is needed —
        # and the first image is let go before the second, so only one is held
        # (#1088); sanitising once, not per open, keeps the map path from
        # holding several copies of a 75 MB file before the decode.
        clean, orientation = _sanitise(data)
        img = Image.open(io.BytesIO(clean))
        img.verify()
        del img
        img = Image.open(io.BytesIO(clean))
    except ImageTooLarge:
        raise
    except (UnidentifiedImageError, Exception) as exc:
        raise ImageError(f"Could not decode image: {exc}") from exc

    # Strip EXIF by re-encoding without metadata, once the orientation that
    # was carried (read while stripping, above) has been applied (#1079).
    ext = _EXTENSION[mime]
    out = _Pieces()
    # The pixels are only decoded here: ``open`` and ``verify`` above read the
    # header and the chunk checksums, so a file that was cut short, or whose
    # image data is not what its header promises, gets this far and fails in
    # ``convert``/``save`` with an OSError. That is a bad upload like any
    # other, and is refused in words rather than answered with a 500.
    #
    # One decoded copy, and no more (#1074): a second copy of the picture is
    # the difference between fitting beside a warm backend and not.
    try:
        if scale != 1:
            # Before anything is loaded, and refused if it does not take: the
            # full-size picture is over the bound and is never decoded.
            if mime != "image/jpeg":
                raise ImageError(_NOT_SMALLER)
            _decode_smaller(img, scale)
        # Loaded here and not left to ``save``: Pillow counts a picture it
        # has not loaded yet as read-only, and ``save`` loads a read-only
        # picture and then copies it, so that both are held at once.
        img.load()
        # Drop every scrap of metadata the save would otherwise carry over
        # from ``img.info`` (#1078). EXIF — a phone's GPS above all — XMP and
        # ICC are already gone on every path, but a JPEG's and a GIF's
        # ``comment`` are copied through by Pillow unless cleared, so clear
        # them all. What a format needs to render is kept: transparency, and
        # an animation's frame timing, loop and disposal.
        for key in _STRIP_INFO:
            img.info.pop(key, None)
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
            img = _upright(img, orientation)
            img.save(out, format="JPEG", quality=90, exif=b"")
        elif mime == "image/webp":
            lossy = img.mode == "RGB" and not _webp_is_lossless(data)
            img = _upright(img, orientation)
            if lossy:
                ext = ".jpg"
                img.save(out, format="JPEG", quality=90, exif=b"")
            else:
                ext = ".png"
                img.save(out, format="PNG")
        else:
            img = _upright(img, orientation)
            img.save(out, format="PNG")
        # Let go before the pieces are joined: see ``_Pieces``.
        img.close()
        del img
    except ImageError:
        # Said already, in words of its own: too large as it is written, or
        # a picture that could not be made smaller (#1096).
        raise
    except Exception as exc:  # noqa: BLE001 — any undecodable image, told plainly
        raise ImageError(
            "This image is damaged or incomplete, so it could not be read."
        ) from exc

    return ext, out.joined()


def _validate_and_save(data: bytes, campaign_id: uuid.UUID, entry_id: uuid.UUID) -> str:
    """Validate MIME type, re-encode through Pillow, strip EXIF, save
    privately, and return the authorised route's URL (#894).

    The new picture is written whole outside the page's directory and moved
    in, and only then does the old one go: a disk that is full must not cost
    the page the picture it had (#1598)."""
    staged, ext, version = stage_picture(data)
    try:
        dest_dir = _media_dir(campaign_id, entry_id)
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_path = dest_dir / f"image{ext}"
        staged.replace(dest_path)
    finally:
        staged.unlink(missing_ok=True)
    # The one before may have had another extension, or be a public one from
    # before #894.
    for other in dest_dir.iterdir():
        if other != dest_path:
            other.unlink(missing_ok=True)
    _remove_dir_files(_legacy_dir(campaign_id, entry_id))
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


#: How many redirects a download follows; each hop is checked from scratch.
_URL_IMPORT_MAX_REDIRECTS = 5
#: The whole download, redirects included, may take this long.
_URL_IMPORT_DEADLINE = 30.0
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})


async def _check_fetchable_url(url: str, allow_private_host: str | None = None) -> str:
    """The host of *url* if the server may fetch it, else :class:`ImageError`:
    https, a host, no credentials, and every address the host resolves to a
    public one. Run for the address given and again for every redirect."""
    from urllib.parse import urlparse

    try:
        parsed = urlparse(url)
        hostname = parsed.hostname
        parsed.port  # noqa: B018 - raises ValueError on a bad port
    except ValueError:
        raise ImageError("Invalid URL.") from None
    if parsed.scheme != "https":
        raise ImageError("Only https:// URLs are supported for image import.")
    if not hostname:
        raise ImageError("Invalid URL.")
    if parsed.username or parsed.password:
        raise ImageError("Invalid URL.")
    # getaddrinfo blocks: off the event loop.
    await asyncio.to_thread(
        _resolve_and_check, hostname, _private_ok(hostname, allow_private_host)
    )
    return hostname


class _GuardedBackend:
    """An httpcore network backend that connects only to public addresses.

    The check before a request resolves the name once; the connection resolves
    it again, and a hostile DNS server can answer differently the second time
    (DNS rebinding). This resolves the name itself, refuses any answer that is
    not public, and connects to the address it checked, so the address that was
    checked is the address that is connected to. TLS still names the host, so
    certificates are checked as always."""

    def __init__(self, allow_private_host: str | None = None) -> None:
        import httpcore

        self._inner = httpcore.AnyIOBackend()
        self._allow_private_host = allow_private_host

    async def connect_tcp(
        self, host, port, timeout=None, local_address=None, socket_options=None
    ):
        results = await asyncio.to_thread(
            socket.getaddrinfo, host, port, 0, socket.SOCK_STREAM
        )
        addresses = [sockaddr[0] for *_rest, sockaddr in results]
        private_ok = _private_ok(host, self._allow_private_host)
        if not addresses or any(_is_blocked_ip(ip, private_ok) for ip in addresses):
            raise ImageError("URL resolves to a private or reserved address")
        return await self._inner.connect_tcp(
            addresses[0],
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )

    async def connect_unix_socket(self, *args, **kwargs):
        raise ImageError("Invalid URL.")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


def _guarded_transport(
    allow_private_host: str | None = None,
) -> httpx.AsyncHTTPTransport:
    """An httpx transport whose connections go through :class:`_GuardedBackend`."""
    import httpcore

    transport = httpx.AsyncHTTPTransport()
    transport._pool = httpcore.AsyncConnectionPool(
        ssl_context=httpx.create_ssl_context(),
        network_backend=_GuardedBackend(allow_private_host),
        http1=True,
        http2=False,
    )
    return transport


async def fetch_remote_image(
    url: str,
    *,
    only_host: str | None = None,
    allow_private_host: str | None = None,
) -> bytes:
    """Download a picture from a web address a person gave: the one fetcher
    behind a page's picture and a picture brought into a page's text (#1181).

    https only, public addresses only (checked before each request, at the
    connection, and after it), every redirect checked again from scratch, at
    most :data:`_URL_IMPORT_MAX_REDIRECTS` of them, a size cap read as it
    arrives, a deadline, and the bytes sniffed: only JPEG, PNG, WebP and GIF
    are returned, never SVG or HTML. The caller still re-encodes them
    (:func:`validate_and_reencode`), which strips metadata. Raises
    :class:`ImageError`, in words that are safe to show.

    With *only_host* (``host`` or ``host:port``, lower case) a redirect to any
    other host is refused (#1428): the fetch is for one known origin only.

    With *allow_private_host* (a bare host name) that one host may resolve to a
    private, loopback or link-local address, and only that host: every other
    host, and every redirect, is held to the public-address rule, and a
    cloud-metadata address is refused whatever is allowed. The caller must have
    decided the host is trusted (an administrator listed it); nothing a
    client sent may reach this argument."""
    from urllib.parse import urljoin, urlparse

    current = (url or "").strip()
    try:
        async with asyncio.timeout(_URL_IMPORT_DEADLINE):
            async with httpx.AsyncClient(
                timeout=_URL_IMPORT_TIMEOUT,
                follow_redirects=False,
                trust_env=False,
                transport=(
                    _guarded_transport(allow_private_host=allow_private_host)
                    if allow_private_host
                    else _guarded_transport()
                ),
            ) as client:
                for _hop in range(_URL_IMPORT_MAX_REDIRECTS + 1):
                    hostname = await _check_fetchable_url(current, allow_private_host)
                    async with client.stream(
                        "GET",
                        current,
                        headers={"Accept": "image/*", "Accept-Encoding": "identity"},
                    ) as resp:
                        if resp.status_code in _REDIRECT_STATUSES:
                            location = resp.headers.get("location")
                            if not location:
                                raise ImageError("The site sent a broken redirect.")
                            current = urljoin(current, location)
                            if only_host is not None:
                                nxt = urlparse(current)
                                where = (nxt.hostname or "").lower()
                                if nxt.port:
                                    where = f"{where}:{nxt.port}"
                                if where != only_host:
                                    raise ImageError("The site redirected elsewhere.")
                            continue
                        if resp.status_code != 200:
                            raise ImageError(
                                f"The site refused: it answered {resp.status_code}."
                            )
                        # Counted on the wire, never decoded: httpx decodes a
                        # raw read whole, so a few KB of gzip could otherwise
                        # become hundreds of MB before the cap was looked at.
                        encoding = resp.headers.get("content-encoding", "")
                        if encoding.strip().lower() not in ("", "identity"):
                            raise ImageError(
                                "The site sent a compressed file, which Quest "
                                "Board doesn't accept for pictures."
                            )
                        declared = resp.headers.get("content-length")
                        if declared and declared.isdigit():
                            if int(declared) > _URL_IMPORT_MAX_BYTES:
                                raise ImageError(_too_large_words())
                        chunks: list[bytes] = []
                        total = 0
                        async for chunk in resp.aiter_raw(chunk_size=65536):
                            total += len(chunk)
                            if total > _URL_IMPORT_MAX_BYTES:
                                raise ImageError(_too_large_words())
                            chunks.append(chunk)
                    # Re-resolve after the fetch to guard against DNS rebinding.
                    await asyncio.to_thread(
                        _resolve_and_check,
                        hostname,
                        _private_ok(hostname, allow_private_host),
                    )
                    data = b"".join(chunks)
                    if not data:
                        raise ImageError("The address returned nothing.")
                    allowed_image_type(data)
                    return data
                raise ImageError("The address redirected too many times.")
    except ImageError:
        raise
    except TimeoutError:
        raise ImageError("The site took too long to answer.") from None
    except httpx.HTTPError:
        raise ImageError("The address could not be reached from this server.") from None
    except Exception as exc:  # noqa: BLE001 - told plainly, never with a path
        log.info("Image download failed: %s", type(exc).__name__)
        raise ImageError("The address could not be reached from this server.") from None


def _too_large_words() -> str:
    return (
        "The picture is larger than the "
        f"{_URL_IMPORT_MAX_BYTES // (1024 * 1024)} MB limit."
    )


async def import_image_from_url(
    url: str,
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
) -> str:
    """Fetch a remote image, validate it, persist it. Returns the public URL."""
    data = await fetch_remote_image(url)
    # The decode is off the event loop, like the upload route's (#1078).
    return await run_off_loop(_validate_and_save, data, campaign_id, entry_id)


def stage_picture(data: bytes) -> tuple[Path, str, str]:
    """Validate and re-encode *data* and write it to a file **outside** any
    page's directory, so nothing a reader can be served changes (#1428).
    Returns (staged path, extension, the picture's version for its address)."""
    ext, clean_bytes = validate_and_reencode(data, max_pixels=PICTURE_MAX_PIXELS)
    staging = Path(settings.media_root) / _PRIVATE_ROOT / ".staging"
    staging.mkdir(parents=True, exist_ok=True)
    path = staging / f"{uuid.uuid4().hex}{ext}"
    try:
        path.write_bytes(clean_bytes)
    except OSError:
        path.unlink(missing_ok=True)
        raise
    return path, ext, hashlib.sha256(clean_bytes).hexdigest()[:12]


def promote_staged(
    staged: Path, ext: str, campaign_id: uuid.UUID, entry_id: uuid.UUID
) -> bool:
    """Move a staged picture into the page's directory, but only when the
    page has no picture file at all (a file there is somebody else's, written
    while this was staged, and is never replaced). Always consumes *staged*."""
    try:
        if get_entry_image_path(campaign_id, entry_id) is not None:
            return False
        dest_dir = _media_dir(campaign_id, entry_id)
        dest_dir.mkdir(parents=True, exist_ok=True)
        staged.replace(dest_dir / f"image{ext}")
        return True
    finally:
        staged.unlink(missing_ok=True)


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
