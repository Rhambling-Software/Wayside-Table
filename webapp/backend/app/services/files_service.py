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


async def read_upload(file, limit: int, what: str = "File") -> bytes:
    """An upload's bytes, refused (:class:`AttachmentError`) by the size it
    was received at before any of it is read into memory (#1074).

    The proxy lets 110 MB through to every route under ``/api/``, because a
    map may be 75 MB, and the upload is on disk by the time a route runs. A
    route that read it whole to find it was over its own 8 MB had already
    held all of it.
    """
    declared = getattr(file, "size", None)
    if declared is not None and declared > limit:
        raise AttachmentError(
            f"{what} exceeds maximum size of {limit // (1024 * 1024)} MB"
        )
    return await file.read()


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
        # Its pixels are counted from its header first, and one over the
        # bound is refused with nothing decoded (#1074), or, if it is a JPEG
        # under its ceiling, decoded smaller and stored at that size (#1096).
        try:
            ext, data = image_service.validate_and_reencode(
                data, max_pixels=image_service.PICTURE_MAX_PIXELS
            )
        except image_service.ImageTooLarge as exc:
            raise MapTooLarge(str(exc)) from exc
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
            data,
            max_bytes=settings.map_max_upload_bytes,
            max_pixels=image_service.MAP_MAX_PIXELS,
            generous=True,
        )
    except image_service.ImageTooLarge as exc:
        raise MapTooLarge(str(exc)) from exc
    except image_service.ImageError as exc:
        raise AttachmentError(str(exc)) from exc

    import io

    with Image.open(io.BytesIO(clean)) as img:
        width, height = img.size

    import hashlib

    dest_dir = _private_map_dir(campaign_id, map_id)
    dest_dir.mkdir(parents=True, exist_ok=True)
    # A name of the new picture's own, not a bare ``original.<ext>`` (#1078).
    # The map it replaces keeps its file untouched until the row is switched
    # to this one (:func:`drop_replaced_map_image`), so a crash between the
    # write and the commit cannot leave the map's ``image_path`` pointing at
    # a file whose bytes are already the new ones but whose row says the old
    # size. Written whole under a hidden name and renamed, so a reader is
    # never handed half a picture.
    token = hashlib.sha256(clean).hexdigest()[:12]
    filename = f"original.{token}{ext}"
    partial = dest_dir / f".{token}{ext}.partial"
    partial.write_bytes(clean)
    partial.replace(dest_dir / filename)

    relative = f"campaigns/{campaign_id}/maps/{map_id}/{filename}"
    return relative, width, height, len(clean)


def map_image_version(image_path: str | None) -> str | None:
    """The part of a map picture's name that is its own (see
    :func:`save_map_image`), for the page to put in the picture's address.
    ``None`` for no picture, and for one saved before pictures had names of
    their own."""
    parts = Path(image_path).name.split(".") if image_path else []
    return parts[1] if len(parts) == 3 else None


# ── A map's picture is checked in the worker (#991, #1074) ──────────────────
#
# Checking a map's picture means decoding it, and that does not fit in the
# backend. Measured on ``save_map_image`` in a bare interpreter (70 MB before
# it starts), as it was before #1074: a 10 MB JPEG of 4000×3000 peaks at
# 173 MB, a 70 MB PNG of 5000×4900 at 403 MB, a 54 MB JPEG of 7000×7000 at
# 500 MB, a 60 MB PNG of 8192×6144 with transparency at 515 MB. The backend
# has 512 MB and runs at 340 to 425 MB warm. So neither an import nor an
# upload checks a map's picture in the backend. Each writes the file, in
# pieces, beside where the map's image will live and under no name anything
# serves (:func:`imported_map_path`, :func:`uploaded_map_path`), and the
# worker, which has 1 GB, checks it there
# (``app.tasks.map_tiles.restore_imported_map``) with :func:`save_map_image`.
# Until it has, the map's image is whatever it was: ``image_path`` is only
# ever set to a file that function wrote.
#
# What can be told without decoding is told at once (:func:`map_picture_size`):
# that the file is one of the image types a map takes, that its header
# reads, and how many pixels it says it has.


class MapTooLarge(AttachmentError):
    """A picture with more pixels, over all its frames, than this server
    checks (``image_service.ImageTooLarge``, as an attachment's error): a
    map's, a page's picture or an image attachment."""


def header_pixels(source) -> tuple[int, int, int]:
    """``(width, height, frames)`` of the picture in *source* (a path or a
    file object), from its header alone: ``image_service.read_header``, with
    this module's errors. :class:`MapTooLarge` for one Pillow itself will not
    open for size; :class:`AttachmentError` for one whose header cannot be
    read.
    """
    try:
        width, height, frames, _format, _mode = image_service.read_header(source)
    except image_service.ImageTooLarge as exc:
        raise MapTooLarge(str(exc)) from exc
    except image_service.ImageError as exc:
        raise AttachmentError(str(exc)) from exc
    return width, height, frames


def check_imported_image(data: bytes) -> None:
    """Refuse *data* (:class:`MapTooLarge`) if it is an image an upload would
    refuse for its pixels: more than ``image_service.PICTURE_MAX_PIXELS`` over
    all its frames (#1074), unless it is a JPEG the upload makes smaller on
    the way in (#1096). Asked of a page's picture and of an attachment in an
    import before anything else is, so that one an upload would refuse is
    left out and listed. It is the upload's own header check
    (``image_service.check_pixels``), so the two cannot disagree: a JPEG
    over the bound and under its ceiling passes here and is stored smaller by
    the restore that follows, exactly as an upload of it is. Anything that
    is not an image this app takes, or whose header does not read, passes:
    the upload's check is what refuses those, in its own words.
    """
    import io

    try:
        image_service.allowed_image_type(data[:8192])
    except image_service.ImageError:
        return
    try:
        image_service.check_pixels(io.BytesIO(data), image_service.PICTURE_MAX_PIXELS)
    except image_service.ImageTooLarge as exc:
        raise MapTooLarge(str(exc)) from exc
    except image_service.ImageError:
        return


def imported_map_path(campaign_id: uuid.UUID, map_id: uuid.UUID) -> Path:
    """Where an import leaves a map's picture for the worker to check. Built
    from the new campaign's and the new map's ids, and nothing from the file.
    No route serves it: a map's image route answers with ``image_path``."""
    return _private_map_dir(campaign_id, map_id) / "imported"


def imported_map_checking_path(campaign_id: uuid.UUID, map_id: uuid.UUID) -> Path:
    """What :func:`imported_map_path` is renamed to while the worker checks
    it, so a check that killed its worker is found, and not tried again."""
    return _private_map_dir(campaign_id, map_id) / "imported.checking"


def uploaded_map_path(campaign_id: uuid.UUID, map_id: uuid.UUID) -> Path:
    """Where an upload leaves a map's picture for the worker to check
    (#1074). Its own name, apart from an import's: a GM's upload replaces
    the picture the map has, where an import's never does, and what the map's
    page says when one fails is not the same. No route serves it."""
    return _private_map_dir(campaign_id, map_id) / "uploaded"


def uploaded_map_checking_path(campaign_id: uuid.UUID, map_id: uuid.UUID) -> Path:
    """What :func:`uploaded_map_path` is renamed to while the worker checks
    it, as :func:`imported_map_checking_path` is for an import's."""
    return _private_map_dir(campaign_id, map_id) / "uploaded.checking"


def store_uploaded_map(
    source, declared: int | None, campaign_id: uuid.UUID, map_id: uuid.UUID
) -> None:
    """Leave the upload in *source* (a file object) at
    :func:`uploaded_map_path` for the worker to check (#1074). Blocking: for
    a thread.

    Copied 64 KB at a time and never held whole: a map may be 75 MB, and the
    backend has no room for that beside itself, let alone for decoding it.
    What can be told without decoding is told here, so that the person
    uploading hears it at once: the size cap, the type by its first bytes,
    and its pixels by its header (:func:`map_picture_size`).
    :class:`AttachmentError` for any of them (:class:`MapTooLarge` for the
    pixels), and then nothing is left behind. The picture the map has, and
    one already waiting, are untouched until the new file is whole and has
    passed: it is written under a name of its own and renamed.
    """
    limit = settings.map_max_upload_bytes
    too_big = AttachmentError(
        f"Image exceeds maximum size of {limit // (1024 * 1024)} MB"
    )
    if declared is not None and declared > limit:
        raise too_big
    source.seek(0)
    head = source.read(8192)
    if not head:
        raise AttachmentError("The file is empty.")
    try:
        image_service.allowed_image_type(head)
    except image_service.ImageError as exc:
        raise AttachmentError(str(exc)) from exc

    directory = _private_map_dir(campaign_id, map_id)
    directory.mkdir(parents=True, exist_ok=True)
    partial = directory / f"uploaded.{uuid.uuid4().hex}.partial"
    try:
        written = len(head)
        with open(partial, "wb") as out:
            out.write(head)
            while chunk := source.read(65536):
                written += len(chunk)
                if written > limit:
                    raise too_big
                out.write(chunk)
        map_picture_size(partial)
        partial.replace(uploaded_map_path(campaign_id, map_id))
    except BaseException:
        partial.unlink(missing_ok=True)
        try:
            directory.rmdir()
        except OSError:
            pass
        raise


def drop_replaced_map_image(
    campaign_id: uuid.UUID, map_id: uuid.UUID, kept: str
) -> None:
    """Remove what a map's new picture replaced: a picture of another type
    (``original.png`` beside the new ``original.jpg``) and the tiles cut from
    the old one. *kept* is the new ``image_path``. Called once the map's row
    says the new picture is its picture, and not before: until then the old
    one is what the map has."""
    import shutil

    directory = _private_map_dir(campaign_id, map_id)
    keep = Path(kept).name
    for other in directory.glob("original.*"):
        if other.name != keep:
            other.unlink(missing_ok=True)
    shutil.rmtree(directory / "tiles", ignore_errors=True)
    drop_small_copies(campaign_id, f"m-{map_id}")


def drop_small_copies(campaign_id: uuid.UUID, fid: str) -> None:
    """Remove the Files page's small copies of one file (``stored_files``
    names them by its id there: ``m-`` a map, ``p-`` a page's picture), which
    are kept apart from the file itself (#1702). Never raises."""
    private = Path(settings.media_root) / _PRIVATE_ROOT
    directory = private / "campaigns" / str(campaign_id) / "thumbs"
    try:
        for copy in directory.glob(f"{fid}-*"):
            copy.unlink(missing_ok=True)
    except OSError:
        pass


def map_picture_size(path: Path) -> tuple[int, int]:
    """``(width, height)`` of the map picture at *path*, from its header
    alone.

    :class:`AttachmentError` if its first bytes are not an image type an
    upload takes, or its header cannot be read; :class:`MapTooLarge` if it
    has more than ``image_service.MAP_MAX_PIXELS``, a side too long, or more
    than one frame. A map is one picture: an animated one is decoded a frame
    at a time, each the full size, and 2,000 frames of 8192×6144 in one bit
    deflate to a file of a few kilobytes. Nothing is decoded, so this costs
    no more than the header, whatever the picture's size. It is not the
    check: :func:`save_map_image` is, in the worker, which asks this again
    first.
    """
    with open(path, "rb") as f:
        head = f.read(8192)
    if not head:
        raise AttachmentError("The file is empty.")
    try:
        image_service.allowed_image_type(head)
    except image_service.ImageError as exc:
        raise AttachmentError(str(exc)) from exc
    try:
        width, height, frames = image_service.check_pixels(
            path, image_service.MAP_MAX_PIXELS, generous=True
        )
    except image_service.ImageTooLarge as exc:
        raise MapTooLarge(str(exc)) from exc
    except image_service.ImageError as exc:
        raise AttachmentError(str(exc)) from exc
    if frames > 1:
        raise MapTooLarge(
            f"A map is one picture, and this one has {frames} frames. "
            "Save it as a still picture and add that."
        )
    return width, height


def discard_campaign_media(campaign_id: uuid.UUID) -> None:
    """Remove everything stored for *campaign_id*: for an import that failed,
    whose campaign will never exist (#991). The private store and the public
    one from before #894, both by the campaign's id alone."""
    import shutil

    root = Path(settings.media_root)
    for directory in (
        root / _PRIVATE_ROOT / "campaigns" / str(campaign_id),
        root / "campaigns" / str(campaign_id),
    ):
        shutil.rmtree(directory, ignore_errors=True)


def campaign_media_roots() -> list[Path]:
    """Every directory under ``media_root`` that holds one sub-directory per
    campaign, named by the campaign's id: the private store, and the public
    one from before #894 (page pictures then)."""
    root = Path(settings.media_root)
    return [root / _PRIVATE_ROOT / "campaigns", root / "campaigns"]


def tree_stats(directory: Path) -> tuple[float, int, int]:
    """``(newest mtime, bytes, files)`` of *directory* and all under it.

    The newest is over files and directories alike, the directory itself
    included, so a file added or removed anywhere counts. Symlinks are
    measured as themselves and never entered (``os.walk`` does not follow
    them), so nothing outside the tree is read."""
    import os

    newest = directory.lstat().st_mtime
    size = 0
    files = 0
    for current, dirnames, filenames in os.walk(directory, followlinks=False):
        for name in dirnames + filenames:
            path = os.path.join(current, name)
            try:
                info = os.lstat(path)
            except OSError:
                continue  # gone since the listing: an import or upload moving
            newest = max(newest, info.st_mtime)
            if name in filenames:
                size += info.st_size
                files += 1
            elif os.path.islink(path):
                # A link to a directory is listed with the directories but is
                # not entered: a file, as far as this count goes.
                files += 1
    return newest, size, files


def remove_campaign_dir(path: Path) -> None:
    """Remove one campaign's directory, refusing anything that is not a real
    directory inside ``media_root``. A symlink is never followed (and one at
    *path* itself is refused); links inside the tree are removed as links.

    Raises ``ValueError`` for a refused path and ``OSError`` for a failed
    removal; the caller decides what a failure means."""
    import shutil

    root = Path(settings.media_root).resolve()
    if path.is_symlink() or not path.is_dir():
        raise ValueError(f"{path} is not a real directory")
    resolved = path.resolve()
    if root not in resolved.parents:
        raise ValueError(f"{path} is outside the media root")
    shutil.rmtree(resolved)


def remove_purged_campaign_media(campaign_id: uuid.UUID) -> None:
    """Remove the files of a campaign whose row has been deleted for good.
    Called only once that delete has committed. Never raises: a directory
    that stays is for the orphan sweep to take later."""
    import logging

    for root in campaign_media_roots():
        directory = root / str(campaign_id)
        if not directory.exists() and not directory.is_symlink():
            continue
        try:
            remove_campaign_dir(directory)
        except (OSError, ValueError):
            logging.getLogger(__name__).warning(
                "Could not remove the files of purged campaign %s at %s",
                campaign_id,
                directory,
            )


def remove_map_files(campaign_id: uuid.UUID, map_id: uuid.UUID) -> None:
    """Remove a purged map's picture, its tiles and anything waiting for the
    worker to check (#1263): its whole directory. Called only once the row's
    delete has committed. Never raises; a directory that stays is for the
    orphan sweep to take later."""
    import shutil

    shutil.rmtree(_private_map_dir(campaign_id, map_id), ignore_errors=True)
    drop_small_copies(campaign_id, f"m-{map_id}")


def remove_map_cuts(campaign_id: uuid.UUID, map_id: uuid.UUID) -> None:
    """Remove a map's tiles and thumbnail, and nothing else in its directory:
    a new picture may be waiting there. Never raises."""
    import shutil

    shutil.rmtree(map_tile_dir(campaign_id, map_id), ignore_errors=True)
    try:
        map_thumb_path(campaign_id, map_id).unlink(missing_ok=True)
    except OSError:
        pass


def map_tiles_whole(campaign_id: uuid.UUID, map_id: uuid.UUID) -> bool:
    """Whether every tile of a map's picture is there: ``levels.json`` is the
    last thing a cut writes beside them, and goes with them when the picture
    is replaced."""
    return (map_tile_dir(campaign_id, map_id) / "levels.json").is_file()


def map_tile_dir(campaign_id: uuid.UUID, map_id: uuid.UUID) -> Path:
    """Where :mod:`app.tasks.map_tiles` writes this map's tile pyramid — the
    real filesystem path, for the Celery task, which runs off any request."""
    return _private_map_dir(campaign_id, map_id) / "tiles"


def map_lowest_zoom(campaign_id: uuid.UUID, map_id: uuid.UUID) -> int:
    """The lowest zoom level of a map's tiles that is complete (#1282): what
    ``levels.json`` in its tile directory says, written by
    :mod:`app.tasks.map_tiles` once the levels below 0 are all there; 0 for a
    map cut before them, or whose levels are not finished."""
    import json

    try:
        raw = (map_tile_dir(campaign_id, map_id) / "levels.json").read_text()
        z = int(json.loads(raw)["min_zoom"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0
    return min(0, max(z, -16))


def map_thumb_path(campaign_id: uuid.UUID, map_id: uuid.UUID) -> Path:
    """Where the worker writes a map's thumbnail (#1263): a JPEG whose longest
    side is ``map_tiles.THUMB_SIZE``, beside the tiles in the map's private
    directory. A page that shows the map in passing loads this and not the
    original, which may be 75 MB."""
    return _private_map_dir(campaign_id, map_id) / "thumb.jpg"


def map_thumb_relative(campaign_id: uuid.UUID, map_id: uuid.UUID) -> str:
    """A map thumbnail's ``relative_path``, as :func:`map_tile_relative` is for
    a tile."""
    return f"campaigns/{campaign_id}/maps/{map_id}/thumb.jpg"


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
