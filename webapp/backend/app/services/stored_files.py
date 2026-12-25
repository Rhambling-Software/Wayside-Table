"""The Files pages: every picture, map image, handout and attachment a campaign
has stored, listed, previewed and removed (#1181).

A campaign's files live in three places and had no list of their own:

* an **attachment** (``lore_attachments``): a picture pasted or brought into a
  page's text, or a PDF or text file on a page (a handout is one on a
  ``document`` page);
* a page's **own picture** (``lore_entries.image_url``), one file per page;
* a **map's image** (``maps.image_path``), cut into tiles.

Each is a :class:`StoredFile`, named by an opaque id (:func:`file_id`) that
says which of the three it is, so a route can find one without a table of its
own. A file on disk that no row names is a fourth kind, ``disk``: an orphan the
Files page can list and clear.

**What "in use" means.** A page's own picture and a map's image are in use
while their page or map is. An attachment is in use while some live page's
text (its body, notes, summary, facts or timeline) or a discussion points at it
(``/api/campaigns/{cid}/files/{id}``), whatever became of its own page (#1598);
and, while its own page is live, when it is not a picture (a PDF or text file
is listed on its page) or the page is a handout. A picture nothing points at
any more, a deleted page's own files, and a file on disk with no row are
*orphans*: listed apart, so they can be cleared.

**Previews.** A thumbnail is made once, from the stored file (a map's from its
tiles, never its original), kept under ``private/campaigns/{cid}/thumbs/`` and
served through the same authenticated route as everything else
(``X-Accel-Redirect``); nothing here has a public address, and ``img-src
'self'`` is untouched. A thumbnail is derived data, so making one on its first
request writes a file but no row. A PDF's first page is not drawn on the server
(Wayside Table never renders a PDF server-side): the list says it is a PDF and
how many pages it has, and the page shows it through the viewer.
"""

from __future__ import annotations

import logging
import os
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.campaign import Campaign
from app.models.lore_entry import LoreAttachment, LoreEntry, LoreType
from app.models.map import Atlas, Map
from app.models.user import User
from app.services import discussion_service, files_service, image_service

logger = logging.getLogger(__name__)

#: The longest side of a thumbnail, in pixels.
THUMB_SIDE = 256
#: A text preview: at most this many lines, and this many characters.
TEXT_PREVIEW_LINES = 8
TEXT_PREVIEW_CHARS = 800
#: How many names of pages and discussions a file's "used on" lists.
_USED_ON_CAP = 20

_THUMB_DIR = "thumbs"
_ATTACHMENT_REF = re.compile(r"/api/campaigns/([\w-]+)/files/([0-9a-fA-F-]{36})")
_DISK_NAME = re.compile(r"\A[0-9a-f-]{36}\.(?:jpg|png|webp|gif|pdf|txt)\Z")
_EXT_CONTENT = {
    ".jpg": "image",
    ".png": "image",
    ".webp": "image",
    ".gif": "image",
    ".pdf": "pdf",
    ".txt": "text",
}

SOURCE_ATTACHMENT = "attachment"
SOURCE_PAGE_PICTURE = "page_picture"
SOURCE_MAP = "map"
SOURCE_DISK = "disk"

_PREFIX = {
    SOURCE_ATTACHMENT: "a",
    SOURCE_PAGE_PICTURE: "p",
    SOURCE_MAP: "m",
    SOURCE_DISK: "d",
}
_FROM_PREFIX = {v: k for k, v in _PREFIX.items()}


class StoredFileError(Exception):
    """Why a file could not be found or removed; ``status`` is the HTTP answer."""

    def __init__(self, status: int, detail: str, **extra) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.extra = extra


@dataclass
class StoredFile:
    fid: str
    source: str
    campaign_id: uuid.UUID
    content: str  # "image" | "pdf" | "text"
    relative: str | None  # under private/ (or the legacy public store)
    bytes: int
    added_by_id: uuid.UUID | None = None
    added_by_name: str | None = None
    added_at: datetime | None = None
    source_url: str | None = None
    fetched_at: datetime | None = None
    entry_id: uuid.UUID | None = None
    entry_title: str | None = None
    entry_type: str | None = None
    entry_deleted: bool = False
    map_id: uuid.UUID | None = None
    map_name: str | None = None
    pages: int | None = None
    thumb_ready: bool = False  # a map's tiles are cut
    width: int | None = None  # a map's, for its thumbnail
    height: int | None = None
    in_use: bool = True
    reason: str | None = None  # why it is not in use
    used_on: list[dict] = field(default_factory=list)

    @property
    def is_handout(self) -> bool:
        return self.entry_type == LoreType.document.value

    @property
    def can_thumbnail(self) -> bool:
        if self.source == SOURCE_MAP:
            return self.thumb_ready
        return self.content == "image" and self.relative is not None


def file_id(source: str, key: uuid.UUID | str) -> str:
    return f"{_PREFIX[source]}-{key}"


def parse_file_id(fid: str) -> tuple[str, str]:
    """``(source, key)`` of *fid*; :class:`StoredFileError` 404 if it is not one.

    A key is a UUID, or (for a file on disk with no row) a stored name that
    matches :data:`_DISK_NAME` exactly, so nothing a caller sends can name a
    path."""
    prefix, _, key = (fid or "").partition("-")
    source = _FROM_PREFIX.get(prefix)
    if source is None or not key:
        raise StoredFileError(404, "Wayside Table can't find that file.")
    if source == SOURCE_DISK:
        if not _DISK_NAME.match(key):
            raise StoredFileError(404, "Wayside Table can't find that file.")
        return source, key
    try:
        return source, str(uuid.UUID(key))
    except ValueError:
        raise StoredFileError(404, "Wayside Table can't find that file.") from None


# -- Reading the campaign's files -------------------------------------------------


def _private_root() -> Path:
    return Path(settings.media_root) / "private"


def _size_of(path: Path | None) -> int:
    try:
        return path.stat().st_size if path is not None else 0
    except OSError:
        return 0


def _mtime(path: Path | None) -> datetime | None:
    try:
        return (
            datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
            if path is not None
            else None
        )
    except OSError:
        return None


def _page_picture_relative(campaign_id: uuid.UUID, entry_id: uuid.UUID) -> str | None:
    """A page's picture as a path under ``private/``, read without moving a
    picture stored publicly before #894 (a list does not write)."""
    path = image_service.get_entry_image_path(campaign_id, entry_id)
    if path is None:
        return None
    root = _private_root()
    try:
        return str(path.relative_to(root))
    except ValueError:
        return None  # still in the old public store: listed, not previewed


def _content_of_attachment(kind: str) -> str:
    return {"pdf": "pdf", "text": "text"}.get(kind, "image")


async def _names(db: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    rows = (
        await db.execute(
            select(User.id, User.display_name, User.display_name_override).where(
                User.id.in_(ids)
            )
        )
    ).all()
    return {r.id: (r.display_name_override or r.display_name) for r in rows}


def _texts(page: LoreEntry) -> list[str]:
    """Every text of *page* that can point at a stored file: the body, both
    kinds of notes, the summary, and what its facts and timeline say."""
    texts = [page.body, page.gm_notes, page.player_private_notes, page.summary]
    for rows, keys in (
        (page.sidebar_fields, ("value",)),
        (page.timeline_events, ("title", "details")),
    ):
        for row in rows or []:
            if isinstance(row, dict):
                texts.extend(row.get(key) for key in keys)
    return [text for text in texts if isinstance(text, str) and text]


async def _references(
    db: AsyncSession, campaign_id: uuid.UUID
) -> dict[str, dict[uuid.UUID, str]]:
    """``{attachment id: {page or discussion id: its title}}`` for every live
    page or discussion whose text points at one of this campaign's stored
    files."""
    pages = (
        (
            await db.execute(
                select(LoreEntry).where(
                    LoreEntry.campaign_id == campaign_id,
                    LoreEntry.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    sources = [(page.id, page.title, _texts(page)) for page in pages]
    sources += await discussion_service.texts_naming(db, campaign_id, "/files/")
    found: dict[str, dict[uuid.UUID, str]] = {}
    for source_id, title, texts in sources:
        for text in texts:
            for cid, aid in _ATTACHMENT_REF.findall(text):
                if cid.lower() != str(campaign_id):
                    continue
                found.setdefault(aid.lower(), {})[source_id] = title
    return found


async def gather(db: AsyncSession, campaign_id: uuid.UUID) -> list[StoredFile]:
    """Every file *campaign_id* has stored, with whether anything uses it."""
    out: list[StoredFile] = []
    refs = await _references(db, campaign_id)

    attachment_rows = (
        await db.execute(
            select(LoreAttachment, LoreEntry)
            .join(LoreEntry, LoreEntry.id == LoreAttachment.lore_entry_id)
            .where(LoreEntry.campaign_id == campaign_id)
            .order_by(LoreAttachment.created_at)
        )
    ).all()
    picture_rows = (
        (
            await db.execute(
                select(LoreEntry).where(
                    LoreEntry.campaign_id == campaign_id,
                    LoreEntry.image_url.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )
    map_rows = (
        await db.execute(
            select(Map, Atlas.deleted_at)
            .join(Atlas, Atlas.id == Map.atlas_id)
            .where(Map.campaign_id == campaign_id, Map.image_path.is_not(None))
        )
    ).all()

    user_ids = {a.created_by for a, _e in attachment_rows if a.created_by}
    user_ids |= {e.image_added_by_id for e in picture_rows if e.image_added_by_id}
    user_ids |= {m.created_by for m, _gone in map_rows if m.created_by}
    names = await _names(db, user_ids)

    recorded: set[str] = set()
    for att, entry in attachment_rows:
        recorded.add(att.path)
        content = _content_of_attachment(att.kind)
        deleted = entry.deleted_at is not None
        cited = refs.get(str(att.id), {})
        item = StoredFile(
            fid=file_id(SOURCE_ATTACHMENT, att.id),
            source=SOURCE_ATTACHMENT,
            campaign_id=campaign_id,
            content=content,
            relative=att.path,
            bytes=att.bytes,
            added_by_id=att.created_by,
            added_by_name=names.get(att.created_by),
            added_at=att.created_at,
            source_url=att.source_url,
            fetched_at=att.fetched_at,
            entry_id=entry.id,
            entry_title=entry.title,
            entry_type=getattr(entry.entry_type, "value", entry.entry_type),
            entry_deleted=deleted,
            pages=att.pages,
        )
        if cited:
            item.in_use = True
        elif deleted:
            item.in_use, item.reason = False, "page_deleted"
        elif content != "image" or item.is_handout:
            item.in_use = True
        else:
            item.in_use, item.reason = False, "not_in_text"
        item.used_on = _used_on(entry, cited)
        out.append(item)

    for entry in picture_rows:
        relative = _page_picture_relative(campaign_id, entry.id)
        path = image_service.get_entry_image_path(campaign_id, entry.id)
        deleted = entry.deleted_at is not None
        out.append(
            StoredFile(
                fid=file_id(SOURCE_PAGE_PICTURE, entry.id),
                source=SOURCE_PAGE_PICTURE,
                campaign_id=campaign_id,
                content="image",
                relative=relative,
                bytes=_size_of(path),
                added_by_id=entry.image_added_by_id,
                added_by_name=names.get(entry.image_added_by_id),
                added_at=entry.image_added_at or _mtime(path),
                source_url=entry.image_source_url,
                fetched_at=entry.image_fetched_at,
                entry_id=entry.id,
                entry_title=entry.title,
                entry_type=getattr(entry.entry_type, "value", entry.entry_type),
                entry_deleted=deleted,
                in_use=not deleted,
                reason="page_deleted" if deleted else None,
                used_on=[]
                if deleted
                else [{"id": str(entry.id), "title": entry.title}],
            )
        )

    for m, atlas_deleted_at in map_rows:
        # A map in the trash, by itself or with its atlas.
        binned = m.deleted_at is not None or atlas_deleted_at is not None
        out.append(
            StoredFile(
                fid=file_id(SOURCE_MAP, m.id),
                source=SOURCE_MAP,
                campaign_id=campaign_id,
                content="image",
                relative=m.image_path,
                bytes=m.bytes
                or _size_of(files_service.absolute_path(campaign_id, m.image_path)),
                added_by_id=m.created_by,
                added_by_name=names.get(m.created_by),
                added_at=m.created_at,
                map_id=m.id,
                map_name=m.name,
                in_use=not binned,
                reason="map_deleted" if binned else None,
                thumb_ready=m.tiles_status == "ready",
                width=m.width,
                height=m.height,
            )
        )

    # Files on disk that no row names.
    files_dir = _private_root() / "campaigns" / str(campaign_id) / "files"
    if files_dir.is_dir():
        for path in sorted(files_dir.iterdir()):
            relative = f"campaigns/{campaign_id}/files/{path.name}"
            if (
                relative in recorded
                or not path.is_file()
                or path.is_symlink()
                or not _DISK_NAME.match(path.name)
            ):
                continue
            out.append(
                StoredFile(
                    fid=file_id(SOURCE_DISK, path.name),
                    source=SOURCE_DISK,
                    campaign_id=campaign_id,
                    content=_EXT_CONTENT[path.suffix],
                    relative=relative,
                    bytes=_size_of(path),
                    added_at=_mtime(path),
                    in_use=False,
                    reason="no_record",
                )
            )
    return out


def _used_on(entry: LoreEntry, cited: dict[uuid.UUID, str]) -> list[dict]:
    pages: dict[uuid.UUID, str] = {}
    if entry.deleted_at is None:
        pages[entry.id] = entry.title
    pages.update(cited)
    return [{"id": str(i), "title": t} for i, t in list(pages.items())[:_USED_ON_CAP]]


async def resolve(db: AsyncSession, campaign_id: uuid.UUID, fid: str) -> StoredFile:
    """One stored file of *campaign_id*, found by its id alone (no scan of the
    campaign's text), or :class:`StoredFileError` 404."""
    source, key = parse_file_id(fid)
    if source == SOURCE_ATTACHMENT:
        row = (
            await db.execute(
                select(LoreAttachment, LoreEntry)
                .join(LoreEntry, LoreEntry.id == LoreAttachment.lore_entry_id)
                .where(
                    LoreAttachment.id == uuid.UUID(key),
                    LoreEntry.campaign_id == campaign_id,
                )
            )
        ).first()
        if row is None:
            raise StoredFileError(404, "Wayside Table can't find that file.")
        att, entry = row
        return StoredFile(
            fid=fid,
            source=source,
            campaign_id=campaign_id,
            content=_content_of_attachment(att.kind),
            relative=att.path,
            bytes=att.bytes,
            added_by_id=att.created_by,
            added_at=att.created_at,
            source_url=att.source_url,
            fetched_at=att.fetched_at,
            entry_id=entry.id,
            entry_title=entry.title,
            entry_type=getattr(entry.entry_type, "value", entry.entry_type),
            entry_deleted=entry.deleted_at is not None,
            pages=att.pages,
        )
    if source == SOURCE_PAGE_PICTURE:
        entry = await db.scalar(
            select(LoreEntry).where(
                LoreEntry.id == uuid.UUID(key),
                LoreEntry.campaign_id == campaign_id,
                LoreEntry.image_url.is_not(None),
            )
        )
        if entry is None:
            raise StoredFileError(404, "Wayside Table can't find that file.")
        path = image_service.get_entry_image_path(campaign_id, entry.id)
        return StoredFile(
            fid=fid,
            source=source,
            campaign_id=campaign_id,
            content="image",
            relative=_page_picture_relative(campaign_id, entry.id),
            bytes=_size_of(path),
            added_by_id=entry.image_added_by_id,
            added_at=entry.image_added_at or _mtime(path),
            source_url=entry.image_source_url,
            fetched_at=entry.image_fetched_at,
            entry_id=entry.id,
            entry_title=entry.title,
            entry_type=getattr(entry.entry_type, "value", entry.entry_type),
            entry_deleted=entry.deleted_at is not None,
        )
    if source == SOURCE_MAP:
        m = await db.scalar(
            select(Map).where(
                Map.id == uuid.UUID(key),
                Map.campaign_id == campaign_id,
                Map.image_path.is_not(None),
            )
        )
        if m is None:
            raise StoredFileError(404, "Wayside Table can't find that file.")
        return StoredFile(
            fid=fid,
            source=source,
            campaign_id=campaign_id,
            content="image",
            relative=m.image_path,
            bytes=m.bytes or 0,
            added_by_id=m.created_by,
            added_at=m.created_at,
            map_id=m.id,
            map_name=m.name,
            thumb_ready=m.tiles_status == "ready",
            width=m.width,
            height=m.height,
        )
    # A file on disk with no row: it must still have none.
    relative = f"campaigns/{campaign_id}/files/{key}"
    path = _private_root() / relative
    if not path.is_file() or path.is_symlink():
        raise StoredFileError(404, "Wayside Table can't find that file.")
    named = await db.scalar(
        select(LoreAttachment.id).where(LoreAttachment.path == relative).limit(1)
    )
    if named is not None:
        raise StoredFileError(404, "Wayside Table can't find that file.")
    return StoredFile(
        fid=fid,
        source=source,
        campaign_id=campaign_id,
        content=_EXT_CONTENT[path.suffix],
        relative=relative,
        bytes=_size_of(path),
        added_at=_mtime(path),
        in_use=False,
        reason="no_record",
    )


async def campaign_used_bytes(db: AsyncSession, campaign_id: uuid.UUID) -> int:
    """Bytes of every stored file: what the campaign's storage is counted by.
    Thumbnails and map tiles are derived and are not counted."""
    return sum(f.bytes for f in await gather(db, campaign_id))


# -- Naming a file for a list ----------------------------------------------------


def describe(f: StoredFile, *, with_content_links: bool, base: str) -> dict:
    """*f* as the Files page's JSON. *base* is
    ``/api/campaigns/{cid}/stored-files``. Fields that point at content (a page
    title, a thumbnail, a view address) are left out when *with_content_links*
    is false: that is the admin's list, which shows sizes and owners only."""
    out: dict = {
        "id": f.fid,
        "source": f.source,
        "content": f.content,
        "bytes": f.bytes,
        "added_by": (
            {"id": str(f.added_by_id), "name": f.added_by_name}
            if f.added_by_id
            else None
        ),
        "added_at": f.added_at.isoformat() if f.added_at else None,
        "source_url": f.source_url,
        "fetched_at": f.fetched_at.isoformat() if f.fetched_at else None,
        "downloaded": f.source_url is not None,
        "in_use": f.in_use,
        "reason": f.reason,
        "pages": f.pages,
    }
    if with_content_links:
        out["page"] = (
            {"id": str(f.entry_id), "title": f.entry_title, "deleted": f.entry_deleted}
            if f.entry_id
            else None
        )
        out["is_handout"] = f.is_handout
        out["map"] = {"id": str(f.map_id), "name": f.map_name} if f.map_id else None
        out["used_on"] = f.used_on
        if f.can_thumbnail:
            preview = {"kind": "image", "thumbnail_url": f"{base}/{f.fid}/thumbnail"}
        elif f.content == "text":
            preview = {"kind": "text", "text_url": f"{base}/{f.fid}/text-preview"}
        elif f.content == "pdf":
            preview = {"kind": "pdf", "pages": f.pages}
        else:
            preview = {"kind": "icon"}
        out["preview"] = preview
        out["view_url"] = f"{base}/{f.fid}/content"
    return out


# -- Previews --------------------------------------------------------------------


def _thumb_dir(campaign_id: uuid.UUID) -> Path:
    return _private_root() / "campaigns" / str(campaign_id) / _THUMB_DIR


def _stamp(path: Path | None) -> str:
    try:
        info = path.stat()
    except (OSError, AttributeError):
        return "0"
    return f"{int(info.st_mtime)}{info.st_size}"


def _save_jpeg(img, dest: Path) -> None:
    from PIL import Image

    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        flat = Image.new("RGB", img.size, (255, 255, 255))
        flat.paste(img, mask=img.getchannel("A"))
        img = flat
    elif img.mode != "RGB":
        img = img.convert("RGB")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.{uuid.uuid4().hex}.tmp")
    try:
        img.save(tmp, "JPEG", quality=80, optimize=True)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def _picture_thumbnail(source: Path, dest: Path) -> None:
    from PIL import Image

    # From the header, before anything decodes. A picture over the bound
    # raises ImageTooLarge, which the caller turns into "no thumbnail" (an
    # icon), as it does for any file it cannot read.
    image_service.check_pixels(source, image_service.PICTURE_MAX_PIXELS)
    with image_service._one_picture_at_a_time():
        with Image.open(source) as img:
            if img.format == "JPEG":
                img.draft("RGB", (THUMB_SIDE * 2, THUMB_SIDE * 2))
            img.seek(0)
            img.thumbnail((THUMB_SIDE, THUMB_SIDE))
            _save_jpeg(img, dest)


def _map_thumbnail(tile_dir: Path, width: int, height: int, dest: Path) -> None:
    """A map's thumbnail from its tiles (zoom 0, 256 px each), each shrunk as it
    is read, so the original is never opened and the canvas is thumbnail-sized."""
    from PIL import Image

    tile = 256
    scale = min(1.0, THUMB_SIDE / max(width, height))
    canvas = Image.new(
        "RGB", (max(1, round(width * scale)), max(1, round(height * scale))), "white"
    )
    for column_dir in sorted(tile_dir.iterdir()) if tile_dir.is_dir() else []:
        if not column_dir.name.isdigit():
            continue
        x = int(column_dir.name)
        for tile_file in column_dir.iterdir():
            if tile_file.suffix != ".jpg" or not tile_file.stem.isdigit():
                continue
            y = int(tile_file.stem)
            try:
                with Image.open(tile_file) as t:
                    t.draft("RGB", (tile // 4, tile // 4))
                    size = max(1, round(tile * scale))
                    small = t.convert("RGB").resize((size, size), Image.BOX)
            except Exception:  # noqa: BLE001 - one bad tile leaves a gap
                continue
            canvas.paste(small, (round(x * tile * scale), round(y * tile * scale)))
    _save_jpeg(canvas, dest)


async def thumbnail_relative(f: StoredFile) -> str | None:
    """The thumbnail of *f* as a path under ``private/`` (making it the first
    time), or None if it has none (not a picture, a map still being cut, a
    file that cannot be read)."""
    if not f.can_thumbnail:
        return None
    if f.source == SOURCE_MAP:
        tile_dir = files_service.map_tile_dir(f.campaign_id, f.map_id)
        stamp = _stamp(tile_dir / "0") if tile_dir.exists() else "0"
    else:
        stamp = _stamp(_private_root() / f.relative)
    name = f"{f.fid}-{stamp}.jpg"
    dest = _thumb_dir(f.campaign_id) / name
    relative = f"campaigns/{f.campaign_id}/{_THUMB_DIR}/{name}"
    if dest.is_file():
        return relative
    try:
        if f.source == SOURCE_MAP:
            width, height = f.width, f.height
            if not width or not height:
                return None
            await image_service.run_off_loop(
                _map_thumbnail,
                files_service.map_tile_dir(f.campaign_id, f.map_id) / "0",
                width,
                height,
                dest,
            )
        else:
            await image_service.run_off_loop(
                _picture_thumbnail, _private_root() / f.relative, dest
            )
    except Exception:  # noqa: BLE001 - an unreadable file has no thumbnail
        return None
    _drop_stale_thumbnails(f, keep=name)
    return relative


def _drop_stale_thumbnails(f: StoredFile, keep: str) -> None:
    directory = _thumb_dir(f.campaign_id)
    try:
        for other in directory.glob(f"{f.fid}-*"):
            if other.name != keep:
                other.unlink(missing_ok=True)
    except OSError:
        pass


def _drop_thumbnails(f: StoredFile) -> None:
    try:
        for other in _thumb_dir(f.campaign_id).glob(f"{f.fid}-*"):
            other.unlink(missing_ok=True)
    except OSError:
        pass


def text_preview(f: StoredFile) -> list[str]:
    """The first lines of a plain-text file: at most
    :data:`TEXT_PREVIEW_LINES` lines of :data:`TEXT_PREVIEW_CHARS` characters
    in all, read from the first few KB only."""
    if f.content != "text" or f.relative is None:
        raise StoredFileError(404, "Wayside Table can't find that file.")
    try:
        with open(_private_root() / f.relative, "rb") as handle:
            raw = handle.read(4096)
    except OSError:
        raise StoredFileError(404, "Wayside Table can't find that file.") from None
    text = raw.decode("utf-8", "replace")[:TEXT_PREVIEW_CHARS]
    return text.splitlines()[:TEXT_PREVIEW_LINES]


# -- Removing --------------------------------------------------------------------


async def remove(db: AsyncSession, f: StoredFile) -> None:
    """Delete *f*'s row, or the page's or map's pointer to it. The caller has
    decided that it may, commits, and **then** calls :func:`remove_from_disk`:
    a commit that fails must not leave a row pointing at a file already gone
    (#1598)."""
    if f.source == SOURCE_ATTACHMENT:
        att = await db.get(LoreAttachment, uuid.UUID(parse_file_id(f.fid)[1]))
        if att is not None:
            await db.delete(att)
    elif f.source == SOURCE_PAGE_PICTURE:
        entry = await db.get(LoreEntry, f.entry_id)
        if entry is not None:
            entry.image_url = None
            entry.image_source_url = None
            entry.image_fetched_at = None
            entry.image_added_by_id = None
            entry.image_added_at = None
    elif f.source == SOURCE_MAP:
        m = await db.get(Map, f.map_id)
        if m is not None:
            m.image_path = None
            m.width = None
            m.height = None
            m.bytes = None
            m.tiles_status = "none"
            m.tiles_failure_reason = None
    await db.flush()


def remove_from_disk(f: StoredFile) -> None:
    """Remove *f*'s file and its thumbnails, once :func:`remove` has been
    committed. Never raises: the row is gone by now, and a file that stays is
    listed as an orphan or left for the sweep."""
    try:
        if f.source == SOURCE_PAGE_PICTURE:
            image_service.delete_image(f.campaign_id, f.entry_id)
        elif f.source == SOURCE_MAP:
            files_service.remove_map_files(f.campaign_id, f.map_id)
        else:
            (_private_root() / f.relative).unlink(missing_ok=True)
    except OSError:
        logger.warning("Could not remove stored file %s", f.fid, exc_info=True)
    _drop_thumbnails(f)


async def files_of_page(db: AsyncSession, entry: LoreEntry) -> list[StoredFile]:
    """What :func:`remove_from_disk` needs to clear the disk of a page that is
    about to be deleted for good: its picture and its attached files. Read
    before the delete, whose cascade takes the attachment rows."""
    files = [
        StoredFile(
            fid=file_id(SOURCE_PAGE_PICTURE, entry.id),
            source=SOURCE_PAGE_PICTURE,
            campaign_id=entry.campaign_id,
            content="image",
            relative=None,
            bytes=0,
            entry_id=entry.id,
        )
    ]
    rows = await db.execute(
        select(
            LoreAttachment.id,
            LoreAttachment.kind,
            LoreAttachment.path,
            LoreAttachment.bytes,
        ).where(LoreAttachment.lore_entry_id == entry.id)
    )
    for row in rows:
        files.append(
            StoredFile(
                fid=file_id(SOURCE_ATTACHMENT, row.id),
                source=SOURCE_ATTACHMENT,
                campaign_id=entry.campaign_id,
                content=_content_of_attachment(row.kind),
                relative=row.path,
                bytes=row.bytes or 0,
                entry_id=entry.id,
            )
        )
    return files


async def excerpts(db: AsyncSession, f: StoredFile) -> list[dict]:
    """Where text points at *f*: ``{id, title, lines}`` per page or discussion,
    the lines that hold the address, for the "removing this breaks these" view.
    Only an attachment is pointed at by text."""
    if f.source != SOURCE_ATTACHMENT:
        return [{"id": u["id"], "title": u["title"], "lines": []} for u in f.used_on]
    needle = str(parse_file_id(f.fid)[1])
    ids = [uuid.UUID(u["id"]) for u in f.used_on]
    pages = (
        (await db.execute(select(LoreEntry).where(LoreEntry.id.in_(ids))))
        .scalars()
        .all()
    )
    sources = [(page.id, page.title, _texts(page)) for page in pages]
    sources += [
        source
        for source in await discussion_service.texts_naming(db, f.campaign_id, needle)
        if source[0] in ids
    ]
    out = []
    for source_id, title, texts in sources:
        lines = [
            line.strip()[:300]
            for text in texts
            for line in text.splitlines()
            if needle in line.lower()
        ][:3]
        out.append({"id": str(source_id), "title": title, "lines": lines})
    return out


async def campaign_name(db: AsyncSession, campaign_id: uuid.UUID) -> str | None:
    return await db.scalar(select(Campaign.name).where(Campaign.id == campaign_id))


__all__ = [
    "StoredFile",
    "StoredFileError",
    "campaign_used_bytes",
    "describe",
    "file_id",
    "files_of_page",
    "gather",
    "parse_file_id",
    "remove",
    "remove_from_disk",
    "resolve",
    "text_preview",
    "thumbnail_relative",
]
