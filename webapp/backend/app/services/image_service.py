"""Image upload, URL import, and deletion for lore entry images.

Security model:
- MIME type validated via python-magic (file header, not extension).
- Images re-encoded through Pillow — neutralises polyglot/embedded-script files.
- EXIF metadata stripped before save.
- URL import: https-only, SSRF IP blocklist (RFC 1918 + loopback + link-local).
- Files stored under a campaign-scoped path; no user-controlled filename in path.
- Max upload size enforced before reading body.
"""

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


def _media_dir(campaign_id: uuid.UUID, entry_id: uuid.UUID) -> Path:
    return (
        Path(settings.media_root)
        / "campaigns"
        / str(campaign_id)
        / "lore"
        / str(entry_id)
    )


def get_entry_image_path(campaign_id: uuid.UUID, entry_id: uuid.UUID) -> Path | None:
    """Return the stored image path for a lore entry, if one exists."""
    dest_dir = _media_dir(campaign_id, entry_id)
    if not dest_dir.exists():
        return None
    files = [path for path in dest_dir.iterdir() if path.is_file()]
    if not files:
        return None
    return sorted(files)[0]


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

    mime = magic.from_buffer(data, mime=True)
    if mime not in _ALLOWED_MIME_TYPES:
        raise ImageError(
            f"Unsupported image type: {mime}. Allowed: JPEG, PNG, WebP, GIF."
        )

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

    out.seek(0)
    return ext, out.read()


def _validate_and_save(data: bytes, campaign_id: uuid.UUID, entry_id: uuid.UUID) -> str:
    """Validate MIME type, re-encode through Pillow, strip EXIF, save, return public URL."""
    ext, clean_bytes = validate_and_reencode(data)

    dest_dir = _media_dir(campaign_id, entry_id)
    dest_dir.mkdir(parents=True, exist_ok=True)

    # Remove any previous image for this entry before writing the new one.
    for old in dest_dir.iterdir():
        old.unlink(missing_ok=True)

    filename = f"image{ext}"
    dest_path = dest_dir / filename
    dest_path.write_bytes(clean_bytes)

    relative = f"campaigns/{campaign_id}/lore/{entry_id}/{filename}"
    return settings.media_url.rstrip("/") + "/" + relative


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
    """Remove all stored image files for a lore entry."""
    dest_dir = _media_dir(campaign_id, entry_id)
    if dest_dir.exists():
        for f in dest_dir.iterdir():
            f.unlink(missing_ok=True)
        try:
            dest_dir.rmdir()
        except OSError:
            pass
