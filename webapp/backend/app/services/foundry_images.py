"""Signed picture links for Foundry (#150, D363).

Contract: ``docs/design/foundry-journals-images.md``. A pushed actor or journal
names its picture by a long link, ``{APP_URL}/api/foundry/img/{token}.{ext}``, that
serves one page's stored picture and nothing else. Foundry's browser loads it
with no cookie, so the token is the only credential.

The token is ``base64url(campaign_id || entry_id || len || version || mac)``
with a 16-byte prefix of HMAC-SHA256 over the same fields, keyed by a key of
its own derived from ``SECRET_KEY`` (never the secret itself, so it is useless
for anything else, and no other HMAC under the raw secret can mint one). The
ids and the picture's *version* (the ``?v=`` of the page's stored
``image_url``) are inside the MAC, so a token for one campaign's page is not a
token for any other page, and a picture that changes gets a new link while the
old one stops working. After the version comes the pairing's own tag
(``FoundryWorld.picture_tag``): a world that was unpaired holds links with
another tag, and they stay dead when the next world is paired (#1775). A world
paired before the tag existed has none, and its links are as they were. The
extension (``webp``, ``png``, ``jpg``, ``gif``, ``avif``) is there because
Foundry refuses an ``img`` with no file extension; it is inside the MAC too, so
the link has one spelling and ``.png`` cannot be swapped for ``.webp`` by hand.
It is the stored file's real type, read from its bytes. The ids are 16 raw bytes each: a token carries no path,
and the file is found from the ids alone.

:func:`parse` does the cheap work only (length, alphabet, decode, one HMAC and
a constant-time compare). The route touches the database after it has passed.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import re
import uuid

from app.config import settings
from app.services import image_service

#: What the key's label pins. Bump the version to void every outstanding link.
_LABEL = b"questboard/foundry-img/v1"
#: Mixed into the MAC input, next to the ids.
_CONTEXT = b"foundry-img:"
MAC_BYTES = 16
#: Two ids, a length byte and the mac, around a version of up to 64 bytes.
_MIN_RAW = 16 + 16 + 1 + MAC_BYTES
#: The longest token there can be, in characters (checked before any decoding).
MAX_TOKEN_LENGTH = 4 * ((_MIN_RAW + 64 + 2) // 3)
_TOKEN_RE = re.compile(r"\A[A-Za-z0-9_-]{1,%d}\Z" % MAX_TOKEN_LENGTH)

PATH_PREFIX = "/api/foundry/img/"
#: The extensions a link may end in (what Foundry accepts as an image).
EXTENSIONS = frozenset({"webp", "png", "jpg", "jpeg", "gif", "avif"})
#: The one extension a link is signed with, per sniffed type.
_EXT_FOR_MIME = {
    "image/webp": "webp",
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/gif": "gif",
    "image/avif": "avif",
}
_MIME_FOR_EXT = {
    "webp": "image/webp",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "avif": "image/avif",
}
_VERSION_RE = re.compile(r"\A[\w.-]{1,64}\Z")
_VERSION_IN_URL = re.compile(r"\?v=([\w.-]{1,64})\Z")


def _key() -> bytes:
    return hmac.new(
        settings.secret_key.encode("utf-8"), _LABEL, hashlib.sha256
    ).digest()


def _mac(
    campaign_id: uuid.UUID, entry_id: uuid.UUID, version: bytes, ext: str
) -> bytes:
    message = (
        _CONTEXT
        + campaign_id.bytes
        + entry_id.bytes
        + bytes([len(version)])
        + version
        + b"."
        + ext.encode("ascii")
    )
    return hmac.new(_key(), message, hashlib.sha256).digest()[:MAC_BYTES]


def make_token(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    version: str = "",
    ext: str = "webp",
) -> str:
    ver = version.encode("ascii")
    raw = (
        campaign_id.bytes
        + entry_id.bytes
        + bytes([len(ver)])
        + ver
        + _mac(campaign_id, entry_id, ver, ext)
    )
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def parse(token: str, ext: str = "webp") -> tuple[uuid.UUID, uuid.UUID, str] | None:
    """The ``(campaign_id, entry_id, version)`` a genuine token names for the
    extension the link ended in, else None."""
    if ext not in EXTENSIONS:
        return None
    if not isinstance(token, str) or not _TOKEN_RE.match(token):
        return None
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
    except (binascii.Error, ValueError):
        return None
    if len(raw) < _MIN_RAW:
        return None
    size = raw[32]
    if size > 64 or len(raw) != _MIN_RAW + size:
        return None
    ver = raw[33 : 33 + size]
    campaign_id = uuid.UUID(bytes=raw[:16])
    entry_id = uuid.UUID(bytes=raw[16:32])
    if not hmac.compare_digest(raw[33 + size :], _mac(campaign_id, entry_id, ver, ext)):
        return None
    try:
        version = ver.decode("ascii")
    except UnicodeDecodeError:
        return None
    if version and not _VERSION_RE.match(version):
        return None
    # One spelling per token: the last character's spare bits must be zero.
    if make_token(campaign_id, entry_id, version, ext) != token:
        return None
    return campaign_id, entry_id, version


def origin() -> str:
    return settings.app_url.rstrip("/")


def url_prefix() -> str:
    return f"{origin()}{PATH_PREFIX}"


def is_stored_picture(
    image_url: str | None, campaign_id: uuid.UUID, entry_id: uuid.UUID
) -> bool:
    """Whether a page's ``image_url`` is its own stored picture: the
    authorised route for this very page, or an upload from before #894. A web
    address a GM typed, or another page's or an attachment's address, is not."""
    if not image_url:
        return False
    if image_service.is_legacy_url(image_url):
        return True
    route = f"/api/campaigns/{campaign_id}/lore/{entry_id}/image"
    return image_url == route or (
        image_url.startswith(route + "?v=")
        and _VERSION_RE.match(image_url[len(route) + 3 :]) is not None
    )


def picture_version(image_url: str | None) -> str:
    """The ``?v=`` of a page's stored picture, or "" when it has none."""
    match = _VERSION_IN_URL.search(image_url or "")
    return match.group(1) if match else ""


def link_version(image_url: str | None, tag: str | None) -> str:
    """What a link to the page's picture carries for this pairing: the
    picture's version, and the pairing's tag when it has one."""
    version = picture_version(image_url)
    return f"{version}.{tag}" if tag else version


def split_name(name: str) -> tuple[str, str] | None:
    """``(token, ext)`` from the route's ``{token}.{ext}``, else None."""
    token, dot, ext = name.rpartition(".")
    if not dot or ext not in EXTENSIONS:
        return None
    return token, ext


def media_type_for(ext: str) -> str | None:
    return _MIME_FOR_EXT.get(ext)


def stored_extension(campaign_id: uuid.UUID, entry_id: uuid.UUID) -> str | None:
    """The extension of the page's stored file, from its bytes; None when
    there is no file or it is not an image."""
    path = image_service.get_entry_image_path(campaign_id, entry_id)
    if path is None:
        return None
    try:
        with path.open("rb") as handle:
            mime = image_service.allowed_image_type(handle.read(4096))
    except (OSError, image_service.ImageError):
        return None
    return _EXT_FOR_MIME.get(mime)


def signed_url(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    image_url: str | None,
    tag: str | None = None,
) -> str | None:
    """The link Foundry loads a page's stored picture by, or None when the page
    has none. The picture's version is inside the token, so a replaced picture
    is a different link: the push's unchanged check sees it, "Send again"
    carries the new link, and the old one stops working."""
    if not is_stored_picture(image_url, campaign_id, entry_id):
        return None
    ext = stored_extension(campaign_id, entry_id)
    if ext is None:
        return None
    token = make_token(campaign_id, entry_id, link_version(image_url, tag), ext)
    return f"{url_prefix()}{token}.{ext}"
