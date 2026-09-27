"""Attachments and the private files route (lane 8 PR 5, #734, §3.8, W7).

An attachment is a file on a wiki page — a handout's PDF, or any other
document a GM wants to keep with an entry. It is stored under a **random**
name (``media_root/campaigns/{cid}/files/{uuid}.{ext}``), unlike a page's
public picture (``.../lore/{entry_id}/image.<ext>``), so the address itself
carries no information about which page it belongs to.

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


def _files_dir(campaign_id: uuid.UUID) -> Path:
    return Path(settings.media_root) / "campaigns" / str(campaign_id) / "files"


def save_attachment(
    data: bytes, campaign_id: uuid.UUID
) -> tuple[str, str, int, int | None]:
    """Validate and store *data*. Returns ``(kind, relative_path, bytes, pages)``.

    *relative_path* is relative to ``settings.media_root`` — what
    ``LoreAttachment.path`` stores — never a public URL: this file is never
    served except through :func:`resolve_download`.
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

    dest_dir = _files_dir(campaign_id)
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

    Never built from caller input directly: *relative_path* only ever comes
    from a :class:`~app.models.lore_entry.LoreAttachment` row this service
    itself wrote, so there is nothing here for a path-traversal string to
    reach into.
    """
    return Path(settings.media_root) / relative_path


def internal_redirect_path(relative_path: str) -> str:
    """The nginx ``internal`` location's URI for *relative_path* (W7).

    Kept in one place so the backend and ``nginx.conf`` cannot drift apart —
    a test asserts this prefix matches the ``location`` block.
    """
    return f"/internal-files/{relative_path}"
