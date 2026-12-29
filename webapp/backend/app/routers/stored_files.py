"""The Files pages (#1181): Campaign → Settings → Files (GMs) and Admin → Files.

**Who sees what.**

* A **GM** sees every file in their own campaign, previews included, whatever
  page it is on and whoever it is shown to. A player and a non-member get a
  403 / 404 (``require_gm``). Nothing here is shown to players.
* An **admin** gets the **list only** across campaigns: size, campaign, who
  added it, where it came from, whether anything uses it. No page title, no
  thumbnail, no address to open. *Opening or previewing* another campaign's
  file is a separate, deliberate act: ``POST /api/admin/files/.../open``,
  which writes the audit log and answers with a short-lived address (Q181,
  17 Oct 2026). The same rule is what support access follows. An admin is not
  a campaign member for this purpose: ``require_gm`` asks for membership.
* Every byte goes out through ``X-Accel-Redirect`` from ``private/``, with
  ``Cache-Control: private, no-store``; there is no public address.

**GET never writes.** A thumbnail is derived data and its first request makes
the file; no row changes. The admin's open address is a token read from Redis
(``GET`` of a key, never a set), made by the ``POST``.
"""

from __future__ import annotations

import json
import secrets
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import redis_pool
from app.addons import storage
from app.auth.dependencies import require_admin, require_gm
from app.database import get_db
from app.models.campaign import Campaign
from app.models.user import User
from app.services import audit_service, files_service, image_service, media_limits
from app.services import stored_files
from app.services.stored_files import StoredFile, StoredFileError

router = APIRouter()

#: How long an admin's open address works, in seconds.
OPEN_TOKEN_SECONDS = 120
_TOKEN_KEY = "qb:files:open:{}"

ADMIN_SAYS = (
    "Opening or previewing another campaign's file is recorded in the audit log."
)


def _fail(exc: StoredFileError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.detail)


def _serve(relative: str) -> Response:
    """The authenticated, non-cacheable answer for a stored file: nginx serves
    the bytes from its ``internal`` location."""
    resp = Response(status_code=status.HTTP_200_OK)
    resp.headers["X-Accel-Redirect"] = files_service.internal_redirect_path(relative)
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


def _content_response(f: StoredFile) -> Response:
    """The full file of *f*. A picture stored publicly before #894 is not
    moved here (a GET never writes, #1206): it is served from where it is
    until the daily sweep moves it."""
    relative = f.relative
    if relative is None and f.source == stored_files.SOURCE_PAGE_PICTURE:
        relative = image_service.private_image_relative(f.campaign_id, f.entry_id)
        if relative is None:
            legacy = image_service.legacy_image_path(f.campaign_id, f.entry_id)
            if legacy is not None:
                resp = FileResponse(legacy)
                resp.headers["Cache-Control"] = "private, no-store"
                return resp
    if relative is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    return _serve(relative)


async def _thumbnail_response(f: StoredFile) -> Response:
    relative = await stored_files.thumbnail_relative(f)
    if relative is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    return _serve(relative)


def _text_response(f: StoredFile) -> dict:
    try:
        return {"lines": stored_files.text_preview(f)}
    except StoredFileError as exc:
        raise _fail(exc) from None


# -- Campaign → Settings → Files (GMs) -------------------------------------------

SOURCES = Literal["page_picture", "attachment", "map", "disk"]


@router.get("/campaigns/{campaign_id}/stored-files")
async def list_campaign_files(
    campaign_id: uuid.UUID,
    source: SOURCES | None = Query(default=None),
    content: Literal["image", "pdf", "text"] | None = Query(default=None),
    added_by: uuid.UUID | None = Query(default=None),
    page: uuid.UUID | None = Query(default=None),
    origin: Literal["downloaded", "uploaded"] | None = Query(default=None),
    unused: bool = Query(default=False),
    handout: bool = Query(default=False),
    sort: Literal["size", "date"] = Query(default="date"),
    order: Literal["asc", "desc"] = Query(default="desc"),
    _gm: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Every stored picture, map image, handout and attachment of this
    campaign (GM only), with its page, who added it and when, its size, its
    source address if it was downloaded, and whether anything still uses it.

    ``items`` are files in use; ``orphans`` are files nothing uses any more,
    listed apart so they can be cleared. Both honour the filters. The totals
    are over everything the campaign has stored, whatever the filters.
    ``limit_bytes`` is the campaign's storage limit, ``null`` when the server
    has none."""
    everything = await stored_files.gather(db, campaign_id)

    def keep(f: StoredFile) -> bool:
        return (
            (source is None or f.source == source)
            and (content is None or f.content == content)
            and (added_by is None or f.added_by_id == added_by)
            and (page is None or f.entry_id == page)
            and (
                origin is None or (f.source_url is not None) == (origin == "downloaded")
            )
            and (not handout or f.is_handout)
            and (not unused or not f.in_use)
        )

    shown = [f for f in everything if keep(f)]
    key = (
        (lambda f: f.bytes)
        if sort == "size"
        else (lambda f: f.added_at.timestamp() if f.added_at else 0.0)
    )
    shown.sort(key=key, reverse=(order == "desc"))
    base = f"/api/campaigns/{campaign_id}/stored-files"
    describe = lambda f: stored_files.describe(f, with_content_links=True, base=base)  # noqa: E731
    return {
        "items": [describe(f) for f in shown if f.in_use],
        "orphans": [describe(f) for f in shown if not f.in_use],
        "total_bytes": sum(f.bytes for f in everything),
        "orphan_bytes": sum(f.bytes for f in everything if not f.in_use),
        "file_count": len(everything),
        "limit_bytes": await storage.limit_of(campaign_id),
        "who_can_add": await media_limits.media_add_mode(db, campaign_id),
    }


@router.get("/campaigns/{campaign_id}/stored-files/{file_id}")
async def get_campaign_file(
    campaign_id: uuid.UUID,
    file_id: str,
    _gm: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """One file with the lines of page text that point at it, so a GM sees what
    removing it would break (GM only)."""
    everything = await stored_files.gather(db, campaign_id)
    found = next((f for f in everything if f.fid == file_id), None)
    if found is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    base = f"/api/campaigns/{campaign_id}/stored-files"
    out = stored_files.describe(found, with_content_links=True, base=base)
    out["excerpts"] = await stored_files.excerpts(db, found)
    return out


@router.get("/campaigns/{campaign_id}/stored-files/{file_id}/thumbnail")
async def campaign_file_thumbnail(
    campaign_id: uuid.UUID,
    file_id: str,
    _gm: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """The thumbnail of a picture or map (GM only), made once and kept."""
    try:
        f = await stored_files.resolve(db, campaign_id, file_id)
    except StoredFileError as exc:
        raise _fail(exc) from None
    return await _thumbnail_response(f)


@router.get("/campaigns/{campaign_id}/stored-files/{file_id}/text-preview")
async def campaign_file_text_preview(
    campaign_id: uuid.UUID,
    file_id: str,
    _gm: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """The first lines of a plain-text file (GM only)."""
    try:
        f = await stored_files.resolve(db, campaign_id, file_id)
    except StoredFileError as exc:
        raise _fail(exc) from None
    return _text_response(f)


@router.get("/campaigns/{campaign_id}/stored-files/{file_id}/content")
async def campaign_file_content(
    campaign_id: uuid.UUID,
    file_id: str,
    _gm: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """The file at full size (GM only): through the authenticated route, never
    cacheable."""
    try:
        f = await stored_files.resolve(db, campaign_id, file_id)
    except StoredFileError as exc:
        raise _fail(exc) from None
    return _content_response(f)


@router.delete("/campaigns/{campaign_id}/stored-files/{file_id}", response_model=None)
async def remove_campaign_file(
    campaign_id: uuid.UUID,
    file_id: str,
    confirm: bool = Query(default=False),
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Remove a file (GM only). A file something still uses is not removed
    until ``confirm=true``: the answer is a 409 that lists the pages and
    discussions that point at it, with the lines of their text, since removing
    it breaks them."""
    everything = await stored_files.gather(db, campaign_id)
    f = next((x for x in everything if x.fid == file_id), None)
    if f is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    if f.in_use and not confirm:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={
                "detail": "Something still uses this file. Remove it anyway?",
                "excerpts": await stored_files.excerpts(db, f),
            },
        )
    await stored_files.remove(db, f)
    await audit_service.log_event(
        db,
        event="files.removed",
        description="A stored file was removed from the Files page",
        actor_id=current_user.id,
        campaign_id=campaign_id,
        target_type="stored_file",
        target_id=f.fid,
        context={
            "source": f.source,
            "bytes": f.bytes,
            "in_use": f.in_use,
            "page_id": str(f.entry_id) if f.entry_id else None,
        },
    )
    await db.commit()
    stored_files.remove_from_disk(f)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# -- Admin → Files ---------------------------------------------------------------


@router.get("/admin/files")
async def list_all_files(
    campaign_id: uuid.UUID | None = Query(default=None),
    unused: bool = Query(default=False),
    downloaded: bool | None = Query(default=None),
    sort: Literal["size", "date"] = Query(default="size"),
    order: Literal["asc", "desc"] = Query(default="desc"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Stored files across campaigns, by size (admin only): **the list only**.

    Size, campaign, who added it, where it came from, whether anything uses
    it. No page title, no preview, no address to open a file at: that is
    ``POST /api/admin/files/{campaign_id}/{file_id}/open``, which is audited.
    The answer says so in ``notice``."""
    query = select(Campaign.id, Campaign.name).order_by(Campaign.name)
    if campaign_id is not None:
        query = query.where(Campaign.id == campaign_id)
    campaigns = (await db.execute(query)).all()
    rows: list[dict] = []
    total = 0
    for cid, name in campaigns:
        for f in await stored_files.gather(db, cid):
            total += f.bytes
            if unused and f.in_use:
                continue
            if downloaded is not None and (f.source_url is not None) != downloaded:
                continue
            item = stored_files.describe(f, with_content_links=False, base="")
            item["campaign"] = {"id": str(cid), "name": name}
            rows.append(item)
    key = (lambda r: r["bytes"]) if sort == "size" else (lambda r: r["added_at"] or "")
    rows.sort(key=key, reverse=(order == "desc"))
    return {
        "items": rows[offset : offset + limit],
        "total": len(rows),
        "total_bytes": total,
        "notice": ADMIN_SAYS,
    }


class OpenRequest(BaseModel):
    mode: Literal["preview", "open"] = "preview"


@router.post("/admin/files/{campaign_id}/{file_id}/open")
async def open_campaign_file(
    campaign_id: uuid.UUID,
    file_id: str,
    body: OpenRequest,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Open or preview another campaign's file, as a deliberate, audited act
    (admin only; Q181). Writes the audit log, then answers with short-lived
    addresses (``expires_in`` seconds) that only this admin can use.

    ``mode`` ``preview`` gives the thumbnail (and a text file's first lines);
    ``open`` gives the file at full size as well."""
    try:
        f = await stored_files.resolve(db, campaign_id, file_id)
    except StoredFileError as exc:
        raise _fail(exc) from None
    token = secrets.token_urlsafe(32)
    try:
        r = redis_pool.client()
        await r.setex(
            _TOKEN_KEY.format(token),
            OPEN_TOKEN_SECONDS,
            json.dumps(
                {
                    "admin": str(admin.id),
                    "campaign": str(campaign_id),
                    "file": f.fid,
                    "mode": body.mode,
                }
            ),
        )
    except Exception:  # noqa: BLE001 - no token, no open, and no audit row
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Wayside Table can't open the file right now. Try again in a few minutes.",
        ) from None
    await audit_service.log_event(
        db,
        event="files.opened_by_admin",
        description=(
            "An admin previewed a campaign's file"
            if body.mode == "preview"
            else "An admin opened a campaign's file"
        ),
        actor_id=admin.id,
        campaign_id=campaign_id,
        target_type="stored_file",
        target_id=f.fid,
        context={"mode": body.mode, "source": f.source, "bytes": f.bytes},
    )
    await db.commit()
    base = f"/api/admin/files/opened/{token}"
    return {
        "audited": True,
        "notice": ADMIN_SAYS,
        "expires_in": OPEN_TOKEN_SECONDS,
        "mode": body.mode,
        "content": f.content,
        "thumbnail_url": f"{base}/thumbnail" if f.can_thumbnail else None,
        "text_url": f"{base}/text-preview" if f.content == "text" else None,
        "content_url": base if body.mode == "open" else None,
    }


async def _opened(
    token: str, admin: User, db: AsyncSession, *, needs_open: bool
) -> StoredFile:
    """The file an admin's open token names, if the token is theirs and alive."""
    try:
        raw = await redis_pool.client().get(_TOKEN_KEY.format(token))
    except Exception:  # noqa: BLE001
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Wayside Table can't open the file right now. Try again in a few minutes.",
        ) from None
    if raw is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    grant = json.loads(raw)
    if grant.get("admin") != str(admin.id) or (
        needs_open and grant.get("mode") != "open"
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    try:
        return await stored_files.resolve(
            db, uuid.UUID(grant["campaign"]), grant["file"]
        )
    except StoredFileError as exc:
        raise _fail(exc) from None


@router.get("/admin/files/opened/{token}")
async def opened_file_content(
    token: str,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """The full file an admin opened (the ``open`` audit row was written when
    the address was made)."""
    f = await _opened(token, admin, db, needs_open=True)
    return _content_response(f)


@router.get("/admin/files/opened/{token}/thumbnail")
async def opened_file_thumbnail(
    token: str,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    f = await _opened(token, admin, db, needs_open=False)
    return await _thumbnail_response(f)


@router.get("/admin/files/opened/{token}/text-preview")
async def opened_file_text_preview(
    token: str,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    f = await _opened(token, admin, db, needs_open=False)
    return _text_response(f)
