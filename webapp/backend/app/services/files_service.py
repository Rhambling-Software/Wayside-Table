"""Attachments and the private files route (lane 8 PR 5, #734, §3.8, W7).

An attachment is a file on a wiki page — a handout's PDF, or any other
document a GM wants to keep with an entry. It is stored under a **random**
name (``media_root/private/campaigns/{cid}/files/{uuid}.{ext}``), unlike a
page's public picture (``.../lore/{entry_id}/image.<ext>``), so the address
itself carries no information about which page it belongs to.

**The ``private/`` subtree is load-bearing, not decorative.** nginx's public
``location /media/`` (``nginx.conf``) serves ``media_root`` with no auth and
a year-long ``Cache-Control``. A file that only ever lived under
``media_root`` directly — even at a random, unguessable name — would be one
``GET /media/<the same path>`` away from bypassing every check below: a
revoked reveal's old link would keep working forever, and the "private" file
would carry public, cache-forever headers. Storing it one level down, at
``media_root/private/...``, and refusing ``/media/private/`` in nginx
(a `return 404`, independent of and in addition to the `internal` location
below) is what makes "unguessable" not have to also mean "safe" — see the
nginx proof in this PR's description, and
``tests/wiki/test_files_service.py``'s ``test_*_the_public_media_location``
tests, which fail if either half of that regresses.

**Nothing here serves a file to a browser.** :func:`resolve_download` decides
whether *this* caller may have *this* attachment right now — the page's
audience, or (for a piece shown only through a reveal) the reveal's own,
narrower one — and returns the internal path for the caller to put in an
``X-Accel-Redirect`` header. nginx's ``internal`` location (``nginx.conf``)
refuses a direct request for that path; only a request nginx itself redirects
after this check can ever reach the bytes. See
``tests/wiki/test_files_route.py`` and the nginx proof in the PR description
for both halves of that guarantee.

**Validation.**

* An image goes through :mod:`app.services.image_service`'s existing
  re-encode (strips EXIF, blocks a polyglot file) — attachments reuse it
  rather than a second copy of the same checks.
* A PDF is checked by magic bytes (never by extension or the client's
  Content-Type, both of which are attacker-controlled) and its page count is
  read with :mod:`pypdf`, which never executes anything embedded in the file
  (no JavaScript, no forms) — it only walks the page tree.
* Plain text is stored as given, within the same size cap.

No attachment is re-encoded and served inline in a browser tab the way a page
picture is: private files are always downloaded through the authenticated
route, at ``Cache-Control: private, no-store``.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import magic
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.config import settings
from app.services import image_service

#: What an attachment may be (mirrors ``app.models.lore_entry.ATTACHMENT_KINDS``).
_MIME_TO_KIND = {
    "application/pdf": "pdf",
    "text/plain": "text",
}
_PDF_EXTENSION = ".pdf"
_TEXT_EXTENSION = ".txt"

#: Maps that were public pictures narrower than the table (W7): moved to the
#: files route rather than ``/media``. Only images the image service already
#: validates use this path.
_IMAGE_MIME_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}


class AttachmentError(ValueError):
    """Raised for an invalid or disallowed attachment."""


#: The subtree nginx's public ``/media/`` location must never reach (see the
#: module docstring). Every attachment lives under here; nothing else does.
_PRIVATE_ROOT = "private"


def _private_dir(campaign_id: uuid.UUID) -> Path:
    return (
        Path(settings.media_root)
        / _PRIVATE_ROOT
        / "campaigns"
        / str(campaign_id)
        / "files"
    )


def save_attachment(
    data: bytes, campaign_id: uuid.UUID
) -> tuple[str, str, int, int | None]:
    """Validate and store *data*. Returns ``(kind, relative_path, bytes, pages)``.

    *relative_path* is ``campaigns/{cid}/files/{name}`` — relative to
    ``media_root/private`` (**not** ``media_root`` itself), which is what
    ``LoreAttachment.path`` stores. Every reader of that column
    (:func:`absolute_path`, :func:`internal_redirect_path`) adds the
    ``private/`` prefix back on, so there is exactly one place, this
    function, that decides where on disk an attachment actually lives.
    """
    if len(data) > settings.media_max_upload_bytes:
        raise AttachmentError(
            "File exceeds maximum size of "
            f"{settings.media_max_upload_bytes // (1024 * 1024)} MB"
        )
    if not data:
        raise AttachmentError("The file is empty.")

    mime = magic.from_buffer(data, mime=True)
    pages: int | None = None

    if mime in _IMAGE_MIME_TYPES:
        kind = "image"
        # Re-encode through the same pipeline a page picture uses: strips
        # EXIF, refuses a polyglot, never trusts the extension.
        try:
            ext, data = image_service.validate_and_reencode(data)
        except image_service.ImageError as exc:
            raise AttachmentError(str(exc)) from exc
        filename = f"{uuid.uuid4()}{ext}"
    elif mime == "application/pdf":
        kind = "pdf"
        pages = _pdf_page_count(data)
        filename = f"{uuid.uuid4()}{_PDF_EXTENSION}"
    elif mime.startswith("text/"):
        kind = "text"
        filename = f"{uuid.uuid4()}{_TEXT_EXTENSION}"
    else:
        raise AttachmentError(
            f"Unsupported file type: {mime}. Allowed: an image, a PDF or plain text."
        )

    dest_dir = _private_dir(campaign_id)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / filename
    dest_path.write_bytes(data)

    relative = f"campaigns/{campaign_id}/files/{filename}"
    return kind, relative, len(data), pages


def _pdf_page_count(data: bytes) -> int:
    """The PDF's page count, by magic-byte-validated content only.

    ``pypdf`` never executes anything in the file — no JavaScript, no forms —
    it only walks the page tree, which is what makes it safe to run on an
    upload nobody has reviewed yet.
    """
    import io

    try:
        reader = PdfReader(io.BytesIO(data))
        return len(reader.pages)
    except (PdfReadError, Exception) as exc:  # noqa: BLE001 — any bad PDF, told plainly
        raise AttachmentError(f"Could not read this PDF: {exc}") from exc


def absolute_path(campaign_id: uuid.UUID, relative_path: str) -> Path:
    """The real filesystem path for a stored attachment's ``relative_path``.

    *campaign_id* is unused today (the path is already campaign-scoped by
    *relative_path* itself) but kept in the signature so a future per-campaign
    storage split doesn't have to change every caller.

    Never built from caller input directly: *relative_path* only ever comes
    from a :class:`~app.models.lore_entry.LoreAttachment` row this service
    itself wrote, so there is nothing here for a path-traversal string to
    reach into. Always under ``media_root/private`` (module docstring) —
    never bare ``media_root``, which nginx's public ``/media/`` also serves.
    """
    return Path(settings.media_root) / _PRIVATE_ROOT / relative_path


def _private_map_dir(campaign_id: uuid.UUID, map_id: uuid.UUID) -> Path:
    return (
        Path(settings.media_root)
        / _PRIVATE_ROOT
        / "campaigns"
        / str(campaign_id)
        / "maps"
        / str(map_id)
    )


def save_map_image(
    data: bytes, campaign_id: uuid.UUID, map_id: uuid.UUID
) -> tuple[str, int, int, int]:
    """Validate and store a map's image (lane 8 PR 6, §3.9, W9, D195).

    Up to ``settings.map_max_upload_bytes`` (75 MB by default) — an Inkarnate
    or Wonderdraft export is routinely far past the 8 MB every other upload is
    capped at. Re-encoded through :func:`app.services.image_service`'s same
    EXIF-stripping, polyglot-refusing pipeline as a page picture and an
    attachment, with its own cap passed through. Stored under
    ``media_root/private/campaigns/{cid}/maps/{map_id}/original.<ext>`` — one
    level below the public media root, exactly like an attachment (module
    docstring): a map narrower than the table is a private file from the
    moment it's saved, never briefly public while nobody has set its
    audience yet.

    Returns ``(relative_path, width, height, bytes)``. *relative_path* is
    relative to ``media_root/private``, the same convention
    :func:`save_attachment` uses, so :func:`absolute_path` and
    :func:`internal_redirect_path` read it exactly as they do an attachment's.
    """
    from PIL import Image

    if not data:
        raise AttachmentError("The file is empty.")

    try:
        ext, clean = image_service.validate_and_reencode(
            data, max_bytes=settings.map_max_upload_bytes
        )
    except image_service.ImageError as exc:
        raise AttachmentError(str(exc)) from exc

    import io

    with Image.open(io.BytesIO(clean)) as img:
        width, height = img.size

    dest_dir = _private_map_dir(campaign_id, map_id)
    dest_dir.mkdir(parents=True, exist_ok=True)
    filename = f"original{ext}"
    (dest_dir / filename).write_bytes(clean)

    relative = f"campaigns/{campaign_id}/maps/{map_id}/{filename}"
    return relative, width, height, len(clean)


def map_tile_dir(campaign_id: uuid.UUID, map_id: uuid.UUID) -> Path:
    """Where :mod:`app.tasks.map_tiles` writes this map's tile pyramid — the
    real filesystem path, for the Celery task, which runs off any request."""
    return _private_map_dir(campaign_id, map_id) / "tiles"


def map_tile_relative(
    campaign_id: uuid.UUID, map_id: uuid.UUID, z: int, x: int, y: int
) -> str:
    """A map tile's ``relative_path`` (module docstring's convention): the
    address :class:`~app.models.map.Map` readers ask the private files route
    for, and the one the tiling task writes to under
    :func:`map_tile_dir`."""
    return f"campaigns/{campaign_id}/maps/{map_id}/tiles/{z}/{x}/{y}.jpg"


def internal_redirect_path(relative_path: str) -> str:
    """The nginx ``internal`` location's URI for *relative_path* (W7).

    ``relative_path`` does **not** carry the ``private/`` prefix (see
    :func:`save_attachment`); nginx's own ``alias`` for ``/internal-files/``
    adds it back (``nginx.conf``), so this and :func:`absolute_path` reach
    the same file through two different routes without either hard-coding
    the other's mount point. Kept in one place so the backend and
    ``nginx.conf`` cannot drift apart — a test asserts this prefix matches
    the ``location`` block.
    """
    return f"/internal-files/{relative_path}"
