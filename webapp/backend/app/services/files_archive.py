"""The files in a campaign's export, and back in on import (#991 part 2;
export schema 18).

Three kinds of file travel: a wiki page's **picture** (since schema 2), the
**attachments** on a page (a handout's PDF, an image, a text file), and each
**map's original image** (``atlas_archive``). This module is the attachments,
and the one rule all three share: the limit.

**Where they go in the archive.** A page's attachments are written on the
page's own object (``attachments``), as its quest and its sheet are, so they
go where the page goes: a page in the bin is in ``wiki_bin`` and nowhere else,
and so are its files, under ``media/bin/files/`` apart from the live pages'
``media/files/``. A name in the archive is made from the export's own keys and
the extension the server gave the stored file. Nothing a person typed is in
it.

**What comes back in.** Each file goes through the check its upload went
through (``files_service.save_attachment``: type by content, an image
re-encoded clean, a PDF's pages counted) and is stored under a new random
name in the new campaign's **private** store. An archive entry's name is only
ever a key to look the entry up by. It is never a path: where a file lands is
built from ids this server has just made. A file that fails the check refuses
the import, as a bad page picture does.

**Who may read it** is not the file's to say. An attachment is read through
its page: the page's audience, or a live showing of it (``handout_service``).
Both come back narrowed by the import (``import_service``,
``prep_shelf_archive``), so a file is never open to anyone its page is not.

**The limit** (D273). An export is made to fit the server's import limit
(Admin → Import a campaign), so that it can be imported where it was made. A
file that would take it past the limit is **left out and listed**, with its
page or its map, in the archive's ``README.md``; in ``data.json`` it keeps
its place with no path and a mark saying it was left out. An import does the
same with a file that would take it past what the archive may unpack to, and
its answer lists both kinds (``files_left_out``). Everything else of the page
or the map still comes. An entry that is not what it says it is still refuses
the whole import (``archive_zip``).
"""

from __future__ import annotations

import io
import json
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.lore_entry import LoreAttachment, LoreEntry
from app.services import archive_json as J
from app.services import archive_zip, files_service

#: Where files go in the archive. A binned page's are named apart from the
#: live pages', as its page is.
LIVE_PICTURES = "media/lore"
BIN_PICTURES = "media/bin/lore"
LIVE_FILES = "media/files"
BIN_FILES = "media/bin/files"
MAPS = "media/maps"

#: What a left-out file is, in the import's answer.
KIND_PICTURE = "picture"
KIND_ATTACHMENT = "attachment"
KIND_MAP = "map"

#: Why it was left out: the export left it out to stay within its server's
#: limit; this import would have gone past its own; it has more pixels than
#: this server checks; it is larger than this server (or the one that made
#: the export) takes for a file of its kind; or the import holds more files
#: of its kind than an import brings.
REASON_EXPORT = "export"
REASON_LIMIT = "limit"
REASON_PIXELS = "pixels"
REASON_TOO_LARGE = "too_large"
REASON_COUNT = "count"

#: The most attachments one import brings. Each is read, checked and stored
#: in the backend while the request waits, and a file made by hand can name
#: tens of thousands of them. A campaign has tens, a very large one a few
#: hundred. Past this the pages still come; the files are left out and listed.
MAX_ATTACHMENTS = 5000

#: Kept back from the files' share of an export for what is written after
#: them and cannot be sized first: the README and the zip's own directory.
_EXPORT_RESERVE = 256 * 1024


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt is not None else None


def parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        at = datetime.fromisoformat(value.rstrip("Z"))
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        return at.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def made_at(value: Any, now: datetime, index: int) -> datetime:
    """When a row was made: the file's time, never later than now; without
    one, the file's order."""
    at = parse_time(value)
    if at is None or at > now:
        return now + timedelta(microseconds=index)
    return at


def megabytes(size: int) -> str:
    """A file's size as a person would say it."""
    if size < 1024 * 1024:
        return f"{max(1, round(size / 1024)):,} KB"
    return f"{size / (1024 * 1024):,.1f} MB"


# ── Export ───────────────────────────────────────────────────────────────────


@dataclass
class ExportFile:
    """One stored file an export means to carry."""

    kind: str
    #: The page's title or the map's name, for the list of what was left
    #: out. ``None`` for a page in the bin, which no file a person reads
    #: names (``archive_bin``).
    where: str | None
    source: Path
    arcname: str
    size: int
    #: The object in ``data.json`` that names this file, and the key it
    #: names it under.
    holder: dict
    path_key: str
    left_out_key: str

    #: Why the export left it out, once it has: ``limit`` or ``too_large``.
    reason: str | None = None

    def leave_out(self, reason: str) -> None:
        self.reason = reason
        self.holder[self.path_key] = None
        self.holder[self.left_out_key] = True
        self.holder[f"{self.left_out_key}_reason"] = reason

    @property
    def cap(self) -> int:
        """The most this server takes for a file of this kind: its upload's
        cap."""
        if self.kind == KIND_MAP:
            return settings.map_max_upload_bytes
        return settings.media_max_upload_bytes


def _stored(path: Path) -> int | None:
    """The size of the file at *path*, or None if there is no such file."""
    try:
        return path.stat().st_size if path.is_file() else None
    except OSError:
        return None


def picture_file(
    page: dict, key: str, picture: Path | None, *, binned: bool
) -> ExportFile | None:
    """The page's stored picture as a file of the export. *page* is the
    page's object in ``data.json``, which gets its ``image_asset_path``."""
    size = _stored(picture) if picture is not None else None
    if picture is None or size is None:
        page["image_asset_path"] = None
        return None
    folder = BIN_PICTURES if binned else LIVE_PICTURES
    arcname = f"{folder}/{key}{picture.suffix.lower()}"
    page["image_asset_path"] = arcname
    return ExportFile(
        kind=KIND_PICTURE,
        where=None if binned else page.get("title"),
        source=picture,
        arcname=arcname,
        size=size,
        holder=page,
        path_key="image_asset_path",
        left_out_key="image_left_out",
    )


async def export_attachments(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    pages: list[tuple[uuid.UUID, dict, bool]],
    lore_key: dict[uuid.UUID, str],
) -> list[ExportFile]:
    """Write each page's ``attachments`` onto its object, and return the
    files behind them. *pages* is ``(the page's id, its object in data.json,
    whether it is in the bin)`` for every page the export wrote.

    An attachment whose file is not on disk is left out without a word, as a
    page's picture that is not there always was: there is nothing to carry.
    """
    rows: dict[uuid.UUID, list[LoreAttachment]] = {}
    if pages:
        # The campaign's pages, as a join and not a list of their ids, which
        # would carry an argument a page (#1113). ``pages`` is every one the
        # export wrote: the campaign's, live or in the bin, not a proposal.
        for a in (
            await db.scalars(
                select(LoreAttachment)
                .join(LoreEntry, LoreEntry.id == LoreAttachment.lore_entry_id)
                .where(
                    LoreEntry.campaign_id == campaign_id,
                    LoreEntry.proposed_by_bot == False,  # noqa: E712
                )
                .order_by(LoreAttachment.created_at, LoreAttachment.id)
            )
        ).all():
            rows.setdefault(a.lore_entry_id, []).append(a)

    files: list[ExportFile] = []
    for page_id, page, binned in pages:
        written: list[dict] = []
        folder = BIN_FILES if binned else LIVE_FILES
        for a in rows.get(page_id, []):
            source = files_service.absolute_path(campaign_id, a.path)
            size = _stored(source)
            if size is None:
                continue
            arcname = (
                f"{folder}/{lore_key[page_id]}_{len(written)}{source.suffix.lower()}"
            )
            holder = {
                "kind": a.kind,
                "bytes": size,
                "pages": a.pages,
                "created_at": _iso(a.created_at),
                "asset_path": arcname,
            }
            written.append(holder)
            files.append(
                ExportFile(
                    kind=KIND_ATTACHMENT,
                    where=None if binned else page.get("title"),
                    source=source,
                    arcname=arcname,
                    size=size,
                    holder=holder,
                    path_key="asset_path",
                    left_out_key="left_out",
                )
            )
        page["attachments"] = written
    return files


class _Counter(io.TextIOBase):
    """Counts the bytes of the text written to it, and keeps none."""

    def __init__(self) -> None:
        self.size = 0

    def write(self, text: str) -> int:
        self.size += len(text.encode("utf-8"))
        return len(text)


def json_size(data: Any) -> int:
    """How many bytes *data* is as ``archive_zip.write_json`` writes it,
    without holding the text."""
    counter = _Counter()
    json.dump(data, counter, ensure_ascii=False, indent=2)
    return counter.size


def settle(
    zf: zipfile.ZipFile, data: dict, files: list[ExportFile], limit_bytes: int
) -> list[ExportFile]:
    """Decide which of *files* the export carries, and return the ones it
    leaves out, each marked so in *data*. Called on the export's thread once
    everything but ``data.json``, the files and the README is in *zf*.

    What an import of this archive is held to is two totals, each no more
    than the limit: the size of the zip, and what it reads out of it
    (``data.json`` unpacked, and the files, which are stored as they are).
    So the files get what is left of the limit after what is already
    written and ``data.json`` at its full size. Each file is asked in turn,
    pictures first and maps last, and one that does not fit is left out
    without stopping the smaller ones after it.

    A file larger than this server's own cap for its kind is left out
    first, whatever room there is: an import here would not take it. A
    stored file can be over the cap its upload passed, because what is
    stored is the upload re-encoded (a 60 MB JPEG saved again at quality 90
    came to more than 75 MB), or because the cap was lowered since.
    """
    written = zf.fp.tell() + sum(len(i.filename) + 128 for i in zf.infolist())
    left = limit_bytes - written - json_size(data) - _EXPORT_RESERVE
    left_out: list[ExportFile] = []
    for file in files:
        cost = file.size + 2 * len(file.arcname) + 128
        if file.size > file.cap:
            file.leave_out(REASON_TOO_LARGE)
            left_out.append(file)
        elif cost <= left:
            left -= cost
        else:
            file.leave_out(REASON_LIMIT)
            left_out.append(file)
    return left_out


def write_files(zf: zipfile.ZipFile, files: list[ExportFile]) -> None:
    """Each kept file, from its own file to the zip's and never through
    memory. Stored, not deflated: a picture or a PDF is compressed already."""
    for file in files:
        if file.holder.get(file.path_key) != file.arcname:
            continue  # left out
        zf.write(file.source, file.arcname, compress_type=zipfile.ZIP_STORED)


def _named(file: ExportFile) -> str:
    size = megabytes(file.size)
    if file.kind == KIND_MAP:
        return f'The picture of the map "{file.where}" ({size})'
    on = f'the wiki page "{file.where}"' if file.where else "a wiki page in the bin"
    if file.kind == KIND_PICTURE:
        return f"The picture on {on} ({size})"
    return f"A file on {on} ({file.holder.get('kind') or 'file'}, {size})"


def readme_left_out(left_out: list[ExportFile], limit_bytes: int) -> list[str]:
    """The README's account of the files the export left out, by why;
    nothing if it left none."""
    if not left_out:
        return []
    lines = ["", "## Files left out", ""]
    lines.append(
        "Everything else is in this archive: each page and each map below is "
        "here, without that file."
    )
    no_room = [f for f in left_out if f.reason != REASON_TOO_LARGE]
    too_large = [f for f in left_out if f.reason == REASON_TOO_LARGE]
    if no_room:
        lines += [
            "",
            f"This server takes an import of up to {megabytes(limit_bytes)}. "
            "With these files the archive would be larger than that, and could "
            "not be imported here, so they were left out. An administrator can "
            "raise the limit in Admin, under Import a campaign; an export made "
            "after that carries them.",
            "",
            *(f"- {_named(file)}" for file in no_room),
        ]
    if too_large:
        lines += [
            "",
            "These files are larger than this server takes for one file of "
            f"their kind ({megabytes(settings.media_max_upload_bytes)} for a "
            "page's picture or a file on a page, "
            f"{megabytes(settings.map_max_upload_bytes)} for a map's picture), "
            "so an import here would not take them, and they were left out. "
            "A stored file can be larger than the one that was uploaded.",
            "",
            *(f"- {_named(file)}" for file in too_large),
        ]
    return lines


# ── Import ───────────────────────────────────────────────────────────────────


@dataclass
class Tally:
    """What an import's files have claimed so far, kept across the pages and
    the map while the file is read and before anything is written."""

    #: The archive entries already named as a file.
    claimed: set[str] = field(default_factory=set)
    attachments: int = 0

    def claim(self, asset: str) -> None:
        """Name entry *asset* as one file's. An entry named twice refuses
        the import: an export gives every file an entry of its own, and one
        small entry named ten thousand times is ten thousand files to check
        and store for the price of one."""
        if asset in self.claimed:
            raise J.Refused(
                f"This archive names '{asset}' as more than one file. "
                "A Quest Board export never does. Nothing was imported."
            )
        self.claimed.add(asset)


def exports_reason(row: dict, left_out_key: str) -> str:
    """Why the export left a file out, as the import says it: that it was
    too large for one file, if the export said so; else that the export
    left it out."""
    if row.get(f"{left_out_key}_reason") == REASON_TOO_LARGE:
        return REASON_TOO_LARGE
    return REASON_EXPORT


@dataclass(frozen=True)
class AttachmentPlan:
    """One of a page's ``attachments``, read and checked before anything is
    written. ``asset`` is the archive entry that holds it, or None for one
    that will not be brought, with why in ``left_out``."""

    asset: str | None
    size: int | None
    created_at: datetime | None
    left_out: str | None = None


def _size(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def plan_attachments(raw: Any, page: str, tally: Tally) -> list[AttachmentPlan]:
    """The page's ``attachments`` as plans. Raises
    :class:`~app.services.archive_json.Refused` for a list that is not one of
    objects, a path that is not text, or an entry another file has already
    been given (*tally*). A row that names no file and does not say it was
    left out names nothing, and is skipped. Past :data:`MAX_ATTACHMENTS` in
    the whole import, a file is planned as left out."""
    what = f"The attachments of page '{page}'"
    out: list[AttachmentPlan] = []
    for row in J.rows(raw, what):
        asset = J.opt_text(row.get("asset_path"), f"{what}: asset_path")
        if asset is None and not row.get("left_out"):
            continue
        reason = None
        if asset is None:
            reason = exports_reason(row, "left_out")
        else:
            tally.claim(asset)
            tally.attachments += 1
            if tally.attachments > MAX_ATTACHMENTS:
                asset, reason = None, REASON_COUNT
        out.append(
            AttachmentPlan(
                asset=asset,
                size=_size(row.get("bytes")),
                created_at=parse_time(row.get("created_at")),
                left_out=reason,
            )
        )
    return out


def left_out(kind: str, name: str, reason: str, size: int | None) -> dict:
    """One row of the import's ``files_left_out``."""
    return {"kind": kind, "name": name, "reason": reason, "size_bytes": size}


def restore_attachment(
    archive: archive_zip.Archive, asset: str, campaign_id: uuid.UUID
) -> tuple[str, str, int, int | None]:
    """Read entry *asset* and store it as an attachment of the new campaign:
    ``(kind, path, bytes, pages)``, as ``files_service.save_attachment``
    gives them. Blocking: for ``archive_zip.off_loop``.

    The entry is read within the cap an upload has, and checked by the
    upload's own check, which also decides where it is stored: a random name
    under the new campaign's private directory. Raises
    ``archive_zip.Refused`` or ``files_service.AttachmentError``
    (``MapTooLarge`` for an image with more pixels than the backend decodes:
    asked of its header, before the check decodes it).
    """
    data = archive.read_bytes(asset, settings.media_max_upload_bytes)
    files_service.check_imported_image(data)
    return files_service.save_attachment(data, campaign_id)


def read_picture(archive: archive_zip.Archive, asset: str) -> bytes:
    """A page's picture out of the archive, within the cap its upload has,
    and refused (``files_service.MapTooLarge``) before it is decoded if it
    has more pixels than the backend decodes. Blocking: for
    ``archive_zip.off_loop``."""
    data = archive.read_bytes(asset, settings.media_max_upload_bytes)
    files_service.check_imported_image(data)
    return data
