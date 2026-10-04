"""Image upload, URL import, and deletion for lore entry images.

Security model:
- MIME type validated via python-magic (file header, not extension).
- Images re-encoded through Pillow — neutralises polyglot/embedded-script files.
- EXIF metadata stripped before save.
- URL import: https-only, SSRF IP blocklist (RFC 1918 + loopback + link-local).
- Files stored under a campaign-scoped path; no user-controlled filename in path.
- Stored privately and served only through the page's authorised route (#894).
- Max upload size enforced before reading body.
"""

import hashlib
import ipaddress
import logging
import socket
import uuid
from pathlib import Path

import httpx
import magic
from PIL import Image, UnidentifiedImageError

from app.config import settings

log = logging.getLogger(__name__)

_ALLOWED_MIME_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
_PILLOW_FORMAT = {
    "image/jpeg": "JPEG",
    "image/png": "PNG",
    "image/webp": "WEBP",
    "image/gif": "GIF",
}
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
    (``files_service.imported_map_size``, #991).
    """
    mime = magic.from_buffer(data, mime=True)
    if mime not in _ALLOWED_MIME_TYPES:
        raise ImageError(
            f"Unsupported image type: {mime}. Allowed: JPEG, PNG, WebP, GIF."
        )
    return mime


def validate_and_reencode(
    data: bytes, max_bytes: int | None = None
) -> tuple[str, bytes]:
    """Validate *data* is an allowed image type and re-encode it clean.

    Returns ``(extension, bytes)``. Shared by a page's own picture
    (below), lane 8 PR 5's attachments (``app.services.files_service``) and
    PR 6's map images (``app.services.files_service.save_map_image``), so
    EXIF stripping and polyglot rejection live in exactly one place.

    *max_bytes* defaults to ``settings.media_max_upload_bytes``; a map image
    passes its own, much larger, cap (W9, D195) rather than the one every
    other upload uses.
    """
    limit = settings.media_max_upload_bytes if max_bytes is None else max_bytes
    if len(data) > limit:
        raise ImageError(f"Image exceeds maximum size of {limit // (1024 * 1024)} MB")

    mime = allowed_image_type(data)

    try:
        import io

        img = Image.open(io.BytesIO(data))
        img.verify()
        # Re-open after verify (verify() leaves file position at end).
        img = Image.open(io.BytesIO(data))
    except (UnidentifiedImageError, Exception) as exc:
        raise ImageError(f"Could not decode image: {exc}") from exc

    # Strip EXIF by re-encoding without metadata.
    pillow_fmt = _PILLOW_FORMAT[mime]
    ext = _EXTENSION[mime]
    out = io.BytesIO()
    save_kwargs: dict = {"format": pillow_fmt}
    # The pixels are only decoded here: ``open`` and ``verify`` above read the
    # header and the chunk checksums, so a file that was cut short, or whose
    # image data is not what its header promises, gets this far and fails in
    # ``convert``/``save`` with an OSError. That is a bad upload like any
    # other, and is refused in words rather than answered with a 500.
    try:
        if mime == "image/gif":
            # Preserve animation frames.
            frames = []
            try:
                while True:
                    frames.append(img.copy().convert("RGBA"))
                    img.seek(img.tell() + 1)
            except EOFError:
                pass
            if frames:
                frames[0].save(
                    out,
                    format="GIF",
                    save_all=True,
                    append_images=frames[1:],
                    loop=0,
                    optimize=False,
                )
            else:
                img.save(out, **save_kwargs)
        elif mime == "image/jpeg":
            # Convert to RGB (drops alpha channel, which JPEG doesn't support).
            img = img.convert("RGB")
            img.save(out, format="JPEG", quality=90, exif=b"")
        else:
            img.save(out, **save_kwargs)
    except Exception as exc:  # noqa: BLE001 — any undecodable image, told plainly
        raise ImageError(
            "This image is damaged or incomplete, so it could not be read."
        ) from exc

    out.seek(0)
    return ext, out.read()


def _validate_and_save(data: bytes, campaign_id: uuid.UUID, entry_id: uuid.UUID) -> str:
    """Validate MIME type, re-encode through Pillow, strip EXIF, save
    privately, and return the authorised route's URL (#894)."""
    ext, clean_bytes = validate_and_reencode(data)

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
