"""Signed picture links for Foundry (#150, D363).

Contract: ``docs/design/foundry-journals-images.md``. A pushed actor or journal
names its picture by a long link, ``{APP_URL}/api/foundry/img/{token}``, that
serves one page's stored picture and nothing else. Foundry's browser loads it
with no cookie, so the token is the only credential.

The token is ``base64url(campaign_id || entry_id || mac)`` with a 16-byte
prefix of HMAC-SHA256 over ``campaign_id || entry_id``, keyed by a key of its
own derived from ``SECRET_KEY`` (never the secret itself, so it is useless for
anything else, and no other HMAC under the raw secret can mint one). Both ids
are inside the MAC, so a token for one campaign's page is not a token for any
other page. The two ids are 16 raw bytes each: a token carries no path, and
the file is found from the ids alone.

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
_RAW_BYTES = 16 + 16 + MAC_BYTES
#: 48 bytes is 64 base64url characters without padding.
TOKEN_LENGTH = 64
_TOKEN_RE = re.compile(r"\A[A-Za-z0-9_-]{64}\Z")

PATH_PREFIX = "/api/foundry/img/"
_VERSION_RE = re.compile(r"\A[\w.-]{1,64}\Z")
_VERSION_IN_URL = re.compile(r"\?v=([\w.-]{1,64})\Z")


def _key() -> bytes:
    return hmac.new(
        settings.secret_key.encode("utf-8"), _LABEL, hashlib.sha256
    ).digest()


def _mac(campaign_id: uuid.UUID, entry_id: uuid.UUID) -> bytes:
    message = _CONTEXT + campaign_id.bytes + entry_id.bytes
    return hmac.new(_key(), message, hashlib.sha256).digest()[:MAC_BYTES]


def make_token(campaign_id: uuid.UUID, entry_id: uuid.UUID) -> str:
    raw = campaign_id.bytes + entry_id.bytes + _mac(campaign_id, entry_id)
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def parse(token: str) -> tuple[uuid.UUID, uuid.UUID] | None:
    """The ``(campaign_id, entry_id)`` a genuine token names, else None."""
    if not isinstance(token, str) or not _TOKEN_RE.match(token):
        return None
    try:
        raw = base64.urlsafe_b64decode(token + "==")
    except (binascii.Error, ValueError):
        return None
    if len(raw) != _RAW_BYTES:
        return None
    campaign_id = uuid.UUID(bytes=raw[:16])
    entry_id = uuid.UUID(bytes=raw[16:32])
    if not hmac.compare_digest(raw[32:], _mac(campaign_id, entry_id)):
        return None
    return campaign_id, entry_id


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


def signed_url(
    campaign_id: uuid.UUID, entry_id: uuid.UUID, image_url: str | None
) -> str | None:
    """The link Foundry loads a page's stored picture by, or None when the page
    has none. The picture's version rides along as ``?v=`` (the route ignores
    it) so a replaced picture is a different link: the push's unchanged check
    sees it, and Foundry does not keep showing the old one."""
    if not is_stored_picture(image_url, campaign_id, entry_id):
        return None
    url = f"{url_prefix()}{make_token(campaign_id, entry_id)}"
    match = _VERSION_IN_URL.search(image_url or "")
    return f"{url}?v={match.group(1)}" if match else url
