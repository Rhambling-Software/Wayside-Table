"""Character sheets and stat blocks (lane 11 PR 3, #737; contract §3.8,
routes #1–12; PR 11 adds #14, the rests; PR 12 #15–18, Show the table, Take
it back and Make a block; PR 15 #22–25, Start a character, with two additive
reads: the characters still being started (Members' "Carry on with …") and
one of them); PR 16 #26–28, Level up.

``router`` is mounted at ``/api/campaigns`` (like ``parties``);
``definitions_router`` at ``/api`` for route #1, which names no campaign.
The rules are :mod:`app.services.sheet_service`'s; this module translates.
Every error is ``{"detail": …}``; a 422 about values adds ``errors: [{path,
message}]``; a stale autosave is a 409 ``{detail, current}``, as Prep's.
"""

from __future__ import annotations

import json
import re
import uuid

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import (
    get_current_user,
    require_admin,
    require_campaign_member,
)
from app.auth.limits import AI, UPLOADS
from app.database import get_db
from app.models.campaign import Campaign
from app.models.game_system import GameSystem
from app.models.sheet import SheetDefinition
from app.models.user import User
from app.schemas.sheets import (
    ConvertApplyIn,
    CreationStart,
    EntryPost,
    FinishIn,
    LevelApplyIn,
    LevelUpIn,
    ProjectIn,
    ResourcesIn,
    RestIn,
    RestoreIn,
    RevealIn,
    RollIn,
    SheetCreate,
    SheetPatch,
    TakeBackIn,
)
from app.reference import pack_sheets
from app.services import sheet_definitions_service as defs
from app.sheets.importers import ImportRefused, pathbuilder
from app.services import (
    archive_zip,
    sheet_convert,
    sheet_creation,
    sheet_import,
    sheet_levelup,
    sheet_rest,
    sheet_reveal,
    sheet_service,
    sheet_upgrade,
)
from app.services.sheet_service import SheetChanged, SheetError

router = APIRouter(tags=["sheets"])
definitions_router = APIRouter(tags=["sheets"])


def _error(exc: SheetError) -> JSONResponse:
    content: dict = {"detail": exc.detail}
    if exc.errors:
        content["errors"] = exc.errors
    return JSONResponse(status_code=exc.status, content=content)


def _json(content, status_code: int = 200) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=jsonable_encoder(content))


# ── #1 A definition, by id ───────────────────────────────────────────────────


@definitions_router.get("/sheet-definitions/{definition_id}")
async def get_definition(
    definition_id: uuid.UUID,
    request: Request,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """A definition document, for the browser's evaluator. Cached for good
    by the browser: the ``ETag`` is the id and digest (ask with
    ``?v=<digest>`` from ``SheetOut.definition.digest`` to be sure of a
    built-in definition fixed in place)."""
    row = (
        await db.execute(
            select(SheetDefinition, GameSystem.key)
            .join(GameSystem, GameSystem.id == SheetDefinition.system_id)
            .where(SheetDefinition.id == definition_id)
        )
    ).first()
    if row is None:
        return JSONResponse(
            status_code=404,
            content={"detail": "Wayside Table can't find that sheet definition."},
        )
    definition, system_key = row
    etag = f'"{definition.id}.{definition.digest[:16]}"'
    headers = {
        "Cache-Control": "private, max-age=31536000, immutable",
        "ETag": etag,
    }
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    return JSONResponse(
        content=jsonable_encoder(
            {
                "id": definition.id,
                "system_key": system_key,
                "entity_kind": definition.entity_kind,
                "version": definition.version,
                "status": definition.status,
                "source": definition.source,
                "name": definition.name,
                "licence": definition.licence,
                "digest": definition.digest,
                "definition": definition.definition,
            }
        ),
        headers=headers,
    )


# ── #21 Every definition on the instance (Admin packs, IS-430) ───────────────


@definitions_router.get("/admin/sheet-definitions")
async def admin_definitions(
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Each definition — built in, from a pack, or generated — with its
    status, the pack it came from, how many sheets are made on it and its
    fixtures' verdict. Newest version first within a system and kind."""
    # The built-in rows are written at startup (#1178), not by this read.
    rows = await pack_sheets.admin_list(db)
    return _json(rows)


# ── #2 The campaign's definitions ────────────────────────────────────────────


@router.get("/{campaign_id}/sheet-definitions")
async def campaign_definitions(
    campaign_id: uuid.UUID,
    _user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Which definitions this campaign's sheets are made with: its system's,
    else the generic ones (L2)."""
    campaign = await db.get(Campaign, campaign_id)
    character = await defs.for_campaign(db, campaign, "character")
    creature = await defs.for_campaign(db, campaign, "creature")
    return _json(
        {
            "character": defs.summary(character, character.version),
            "creature": defs.summary(creature, creature.version),
            "generic": character.system_key == defs.GENERIC_KEY,
        }
    )


# ── #3, #4 A page's sheet ────────────────────────────────────────────────────


@router.get("/{campaign_id}/lore/{entry_id}/sheet")
async def get_page_sheet(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    try:
        ctx = await sheet_service.open_page_sheet(db, campaign_id, entry_id, user)
        return _json(await sheet_service.sheet_out(db, ctx))
    except SheetError as exc:
        return _error(exc)


@router.post("/{campaign_id}/lore/{entry_id}/sheet")
async def create_page_sheet(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    payload: SheetCreate,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Make the page's sheet: a GM, or the player of a player character's
    page. The kind comes from the page's type (IS-426)."""
    try:
        out = await sheet_service.create_sheet(
            db, campaign_id, entry_id, user, payload.model_dump(exclude_unset=True)
        )
    except SheetError as exc:
        return _error(exc)
    await db.commit()
    return _json(out, status.HTTP_201_CREATED)


# ── Pathbuilder import (#958, D82) ───────────────────────────────────────────


async def _import_answer(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID | None,
    user: User,
    read,
    *,
    commit: bool,
    expected_version: int | None = None,
    replace: bool = False,
    for_user_id: uuid.UUID | None = None,
    character_id: uuid.UUID | None = None,
    request_id: uuid.UUID | None = None,
):
    try:
        try:
            out = await sheet_import.run(
                db,
                campaign_id,
                entry_id,
                user,
                read,
                commit=commit,
                expected_version=expected_version,
                replace=replace,
                for_user_id=for_user_id,
                character_id=character_id,
                request_id=request_id,
            )
        except SheetChanged as exc:
            ctx = await sheet_service.open_page_sheet(db, campaign_id, entry_id, user)
            current = await sheet_service.sheet_out(db, ctx)
            return _json({"detail": exc.detail, "current": current}, 409)
    except SheetError as exc:
        return _error(exc)
    if commit:
        await db.commit()
    return _json(out)


async def _json_build_reader(request: Request):
    """The JSON import's body, ``{"json": <build or its text>, "code"?}``, read
    under the 1 MB cap as it arrives: the reader to import, or the refusal."""
    declared = request.headers.get("content-length")
    limit = pathbuilder.MAX_JSON_BYTES + 4096
    if declared and declared.isdigit() and int(declared) > limit:
        return _json({"detail": "That JSON is larger than 1 MB."}, 413)
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > limit:
            return _json({"detail": "That JSON is larger than 1 MB."}, 413)
        chunks.append(chunk)
    try:
        body = json.loads(b"".join(chunks) or b"null")
    except (ValueError, RecursionError):
        return _json({"detail": "That isn't JSON."}, 422)
    if not isinstance(body, dict) or "json" not in body:
        return _json(
            {
                "detail": 'Send {"json": <the build>, "code": "<Pathbuilder code>"}.',
                "errors": [{"path": "json", "message": "is required"}],
            },
            422,
        )
    code = body.get("code")
    try:
        pathbuilder.clean_code(code)
    except ImportRefused as exc:
        return _json({"detail": exc.detail}, exc.status)
    return sheet_import.reader_for_json(body["json"], code)


async def _pdf_build_reader(request: Request, code: str | None):
    """The PDF import's upload (multipart ``file``, up to 10 MB, judged before
    it is held): the reader to import, or the refusal."""
    try:
        pathbuilder.clean_code(code)
    except ImportRefused as exc:
        return _json({"detail": exc.detail}, exc.status)
    try:
        upload = await archive_zip.spool_upload(
            request, pathbuilder.MAX_PDF_BYTES, suffix=".pdf"
        )
    except HTTPException as exc:
        detail = {
            413: "That PDF is larger than 10 MB.",
            422: "Send the sheet as a .pdf file (multipart field 'file').",
        }.get(exc.status_code, exc.detail)
        return _json({"detail": detail}, exc.status_code)
    try:
        upload.file.seek(0)
        data = upload.file.read(pathbuilder.MAX_PDF_BYTES + 1)
    finally:
        upload.file.close()
    return sheet_import.reader_for_pdf(data, code)


@router.post(
    "/{campaign_id}/lore/{entry_id}/sheet/import/pathbuilder", dependencies=[UPLOADS]
)
async def import_pathbuilder_json(
    request: Request,
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    commit: bool = Query(default=False),
    expected_version: int | None = Query(default=None, ge=1),
    replace: bool = Query(default=False),
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Pathbuilder's build JSON in: ``{"json": <object or its text>, "code":
    "484225"?}``. Without ``commit`` it is a preview (nothing is saved) with
    the report of what was read and what was not; with ``commit=1`` it makes
    the page's sheet or updates it (D82). The server never fetches Pathbuilder:
    the browser does, and posts what it got."""
    read = await _json_build_reader(request)
    if isinstance(read, Response):
        return read
    return await _import_answer(
        db,
        campaign_id,
        entry_id,
        user,
        read,
        commit=commit,
        expected_version=expected_version,
        replace=replace,
    )


@router.post(
    "/{campaign_id}/lore/{entry_id}/sheet/import/pathbuilder/pdf",
    dependencies=[UPLOADS],
)
async def import_pathbuilder_pdf(
    request: Request,
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    code: str | None = Query(default=None, max_length=40),
    commit: bool = Query(default=False),
    expected_version: int | None = Query(default=None, ge=1),
    replace: bool = Query(default=False),
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Pathbuilder's fill of the official Pathfinder 2e character sheet, as a
    multipart upload (field ``file``, a ``.pdf``; the optional Pathbuilder
    ``code`` is a query parameter). Only the form fields are read (never
    rendered, nothing run); up to 10 MB, judged on ``Content-Length`` and as
    the body arrives, before the file is held. Same preview and ``commit=1``
    as the JSON route."""
    read = await _pdf_build_reader(request, code)
    if isinstance(read, Response):
        return read
    return await _import_answer(
        db,
        campaign_id,
        entry_id,
        user,
        read,
        commit=commit,
        expected_version=expected_version,
        replace=replace,
    )


@router.post("/{campaign_id}/characters/import/pathbuilder", dependencies=[UPLOADS])
async def import_pathbuilder_character_json(
    request: Request,
    campaign_id: uuid.UUID,
    commit: bool = Query(default=False),
    for_user_id: uuid.UUID | None = Query(default=None),
    character_id: uuid.UUID | None = Query(default=None),
    request_id: uuid.UUID | None = Query(default=None),
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """A new character from Pathbuilder's build JSON (#1388): the same body and
    preview as the page's import, and ``commit=1`` makes the page, links it to
    ``for_user_id`` (a GM's choice; yourself otherwise) or to a ``character_id``
    with no page yet, and makes the sheet, in one transaction."""
    read = await _json_build_reader(request)
    if isinstance(read, Response):
        return read
    return await _import_answer(
        db,
        campaign_id,
        None,
        user,
        read,
        commit=commit,
        for_user_id=for_user_id,
        character_id=character_id,
        request_id=request_id,
    )


@router.post("/{campaign_id}/characters/import/pathbuilder/pdf", dependencies=[UPLOADS])
async def import_pathbuilder_character_pdf(
    request: Request,
    campaign_id: uuid.UUID,
    code: str | None = Query(default=None, max_length=40),
    commit: bool = Query(default=False),
    for_user_id: uuid.UUID | None = Query(default=None),
    character_id: uuid.UUID | None = Query(default=None),
    request_id: uuid.UUID | None = Query(default=None),
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """A new character from Pathbuilder's filled-in sheet PDF (#1388); as the
    JSON route, with the PDF's limits."""
    read = await _pdf_build_reader(request, code)
    if isinstance(read, Response):
        return read
    return await _import_answer(
        db,
        campaign_id,
        None,
        user,
        read,
        commit=commit,
        for_user_id=for_user_id,
        character_id=character_id,
        request_id=request_id,
    )


# ── Convert a sheet from another system (#958, IS-424, D5) ───────────────────


@router.get("/{campaign_id}/lore/{entry_id}/sheet/convert")
async def convert_offer(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Whether this page's sheet is offered a conversion into the campaign's
    system, and if not why (``reason``); and whether the campaign has an AI to
    do it. Changes nothing."""
    try:
        return _json(await sheet_convert.offer(db, campaign_id, entry_id, user))
    except SheetError as exc:
        return _error(exc)


@router.post("/{campaign_id}/lore/{entry_id}/sheet/convert/draft", dependencies=[AI])
async def convert_draft(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Ask the campaign's AI to convert the page's sheet into the campaign's
    system, and answer the draft with what converted (a confidence and a note
    each), what did not, and the entries matched to the rules. **Saves
    nothing**: 422 with no AI, with the same system, or no definition to
    convert into; 503 when the model is unavailable."""
    try:
        return _json(await sheet_convert.draft(db, campaign_id, entry_id, user))
    except SheetError as exc:
        return _error(exc)


@router.post("/{campaign_id}/lore/{entry_id}/sheet/convert/apply")
async def convert_apply(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    payload: ConvertApplyIn,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Convert the page's sheet to the draft the person accepted. The model is
    not asked again; every value is checked afresh. 409 when the sheet moved on
    (``current`` is the sheet), or when ``replace`` is not true; 422 when
    something no longer fits."""
    try:
        try:
            out = await sheet_convert.apply(
                db,
                campaign_id,
                entry_id,
                user,
                data=payload.data,
                entries=payload.entries,
                sources=payload.sources,
                expected_version=payload.expected_version,
                replace=payload.replace,
            )
        except SheetChanged as exc:
            ctx = await sheet_service.open_page_sheet(db, campaign_id, entry_id, user)
            return _json(
                {
                    "detail": exc.detail,
                    "current": await sheet_service.sheet_out(db, ctx),
                },
                409,
            )
    except SheetError as exc:
        return _error(exc)
    await db.commit()
    return _json(out)


# ── #13 Sheets this reader may add to (IS-433) ───────────────────────────────


@router.get("/{campaign_id}/sheets/editable")
async def editable_sheets(
    campaign_id: uuid.UUID,
    kind: str | None = Query(default=None, max_length=40),
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """The characters and blocks the reader may edit that have a list taking
    a record of ``kind`` — a rules result's "Add to a sheet ▾" menu. Each
    names those lists (``fields: [{path, label}]``); adding is route #6."""
    rows = await sheet_service.editable_sheets(db, campaign_id, user, kind=kind)
    return _json(rows)


# ── #5 Autosave ──────────────────────────────────────────────────────────────


@router.patch("/{campaign_id}/sheets/{sheet_id}")
async def patch_sheet(
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    payload: SheetPatch,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    try:
        ctx = await sheet_service.open_sheet(
            db, campaign_id, sheet_id, user, for_update=True
        )
        try:
            out = await sheet_service.patch_sheet(
                db, ctx, payload.model_dump(exclude_unset=True)
            )
        except SheetChanged as exc:
            current = await sheet_service.sheet_out(db, ctx)
            return _json({"detail": exc.detail, "current": current}, 409)
    except SheetError as exc:
        return _error(exc)
    await db.commit()
    return _json(out)


# ── #6 Add a row from content ────────────────────────────────────────────────


@router.post("/{campaign_id}/sheets/{sheet_id}/entries")
async def add_sheet_entry(
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    payload: EntryPost,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    try:
        ctx = await sheet_service.open_sheet(
            db, campaign_id, sheet_id, user, for_update=True
        )
        out = await sheet_service.add_entry(
            db, ctx, payload.model_dump(exclude_unset=True)
        )
    except SheetError as exc:
        return _error(exc)
    await db.commit()
    return _json(out, status.HTTP_201_CREATED)


# ── #7, #8 The hot half ──────────────────────────────────────────────────────


@router.post("/{campaign_id}/sheets/{sheet_id}/resources")
async def change_resources(
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    payload: ResourcesIn,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """HP, conditions, slots and tracks at the table (IS-414): no version."""
    try:
        ctx = await sheet_service.open_sheet(
            db, campaign_id, sheet_id, user, for_update=True
        )
        out = await sheet_service.apply_resources(
            db, ctx, [op.model_dump() for op in payload.ops]
        )
    except SheetError as exc:
        return _error(exc)
    await db.commit()
    return _json(out)


@router.get("/{campaign_id}/sheets/{sheet_id}/resources")
async def read_resources(
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    since_rev: int | None = Query(default=None),
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """The table's poll: 304 while ``resources_rev`` is still *since_rev*."""
    # Asked every few seconds by every open sheet, and nearly always unchanged,
    # so it is answered before the sheet is opened (#1152). That tells a member
    # of the campaign nothing but that the number they sent is still the number.
    if since_rev is not None and since_rev == await sheet_service.resources_rev(
        db, campaign_id, sheet_id
    ):
        return Response(status_code=status.HTTP_304_NOT_MODIFIED)
    try:
        ctx = await sheet_service.open_sheet(db, campaign_id, sheet_id, user)
    except SheetError as exc:
        return _error(exc)
    return _json(await sheet_service.read_resources(db, ctx))


# ── #14 Rest… (D209) ─────────────────────────────────────────────────────────


@router.get("/{campaign_id}/sheets/{sheet_id}/rests")
async def list_rests(
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """The Rest… dialog: each rest the definition has (not the session
    start's), whether this sheet can take it and why not, and what it would
    give back now. ``spend`` describes a rest's dice to spend (5e)."""
    try:
        ctx = await sheet_service.open_sheet(db, campaign_id, sheet_id, user)
        out = await sheet_rest.list_rests(db, ctx)
    except SheetError as exc:
        return _error(exc)
    return _json(out)


@router.post("/{campaign_id}/sheets/{sheet_id}/rest")
async def take_rest(
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    payload: RestIn,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Take a rest: the hot half as #7 answers it, plus what changed
    (``changes``). No version. ``preview`` changes nothing."""
    try:
        ctx = await sheet_service.open_sheet(
            db, campaign_id, sheet_id, user, for_update=not payload.preview
        )
        out = await sheet_rest.take_rest(
            db,
            ctx,
            payload.rest,
            preview=payload.preview,
            spend=payload.spend.model_dump() if payload.spend else None,
        )
    except SheetError as exc:
        return _error(exc)
    if not payload.preview:
        await db.commit()
    return _json(out)


# ── #9, #10 Versions ─────────────────────────────────────────────────────────


@router.get("/{campaign_id}/sheets/{sheet_id}/versions")
async def list_versions(
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    try:
        ctx = await sheet_service.open_sheet(db, campaign_id, sheet_id, user)
        return _json(await sheet_service.list_versions(db, ctx))
    except SheetError as exc:
        return _error(exc)


@router.post("/{campaign_id}/sheets/{sheet_id}/versions/{version_id}/restore")
async def restore_version(
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    version_id: uuid.UUID,
    payload: RestoreIn,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Put back: that version's source half, as a new ``restore`` version."""
    try:
        ctx = await sheet_service.open_sheet(
            db, campaign_id, sheet_id, user, for_update=True
        )
        try:
            out = await sheet_service.restore(
                db, ctx, version_id, payload.expected_version
            )
        except SheetChanged as exc:
            current = await sheet_service.sheet_out(db, ctx)
            return _json({"detail": exc.detail, "current": current}, 409)
    except SheetError as exc:
        return _error(exc)
    await db.commit()
    return _json(out)


# ── Update to version n (#958, D83) ──────────────────────────────────────────


@router.get("/{campaign_id}/sheets/{sheet_id}/upgrade")
async def preview_upgrade(
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    to: int = Query(ge=2),
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """What Update to version ``to`` would change on this sheet, saving
    nothing. The GM's (403 for anyone else); 404 no such version; 422 no
    way to update from this sheet's version."""
    try:
        ctx = await sheet_service.open_sheet(db, campaign_id, sheet_id, user)
        return _json(await sheet_upgrade.preview_upgrade(db, ctx, to))
    except SheetError as exc:
        return _error(exc)


@router.post("/{campaign_id}/sheets/{sheet_id}/upgrade")
async def apply_upgrade(
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    to: int = Query(ge=2),
    expected_version: int = Query(),
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Update the sheet to version ``to``, as a new ``migration`` version
    (put-back-able). 409 ``{detail, current}`` if the sheet has moved on."""
    try:
        ctx = await sheet_service.open_sheet(
            db, campaign_id, sheet_id, user, for_update=True
        )
        try:
            out = await sheet_upgrade.apply_upgrade(db, ctx, to, expected_version)
        except SheetChanged as exc:
            current = await sheet_service.sheet_out(db, ctx)
            return _json({"detail": exc.detail, "current": current}, 409)
    except SheetError as exc:
        return _error(exc)
    await db.commit()
    return _json(out)


# ── #11 Export ───────────────────────────────────────────────────────────────


@router.get("/{campaign_id}/sheets/{sheet_id}/export")
async def export_sheet(
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    format: str = Query(default="questboard"),
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Wayside Table JSON, as this reader may read the sheet. (Print is the
    page's print styles; Foundry and Pathbuilder are deferred, D200.)"""
    if format != "questboard":
        return JSONResponse(
            status_code=422, content={"detail": "Sheets export as Wayside Table JSON."}
        )
    try:
        ctx = await sheet_service.open_sheet(db, campaign_id, sheet_id, user)
        out = await sheet_service.export(db, ctx)
    except SheetError as exc:
        return _error(exc)
    slug = re.sub(r"[^A-Za-z0-9]+", "-", out.get("name") or "sheet").strip("-")
    return JSONResponse(
        content=jsonable_encoder(out),
        headers={
            "Content-Disposition": (
                f'attachment; filename="{(slug or "sheet")[:80]}.wayside-sheet.json"'
            )
        },
    )


# ── #12 The picker ───────────────────────────────────────────────────────────


def _f_params(request: Request) -> dict[str, str]:
    """The request's ``f_<key>`` filters, keyed without the prefix (stage 3)."""
    return {
        key[2:]: value
        for key, value in request.query_params.items()
        if key.startswith("f_")
    }


@router.get("/{campaign_id}/sheets/{sheet_id}/picker")
async def sheet_picker(
    request: Request,
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    q: str | None = Query(default=None, max_length=200),
    kind: str | None = Query(default=None, max_length=40),
    field: str | None = Query(default=None, max_length=200),
    level_max: float | None = Query(default=None),
    category: str | None = Query(default=None, max_length=40),
    ancestry_id: uuid.UUID | None = Query(default=None),
    class_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    per_page: int | None = Query(default=None, ge=1, le=100),
    page: int = Query(default=1, ge=1),
    sort: str | None = Query(default=None, max_length=40),
    all_: bool = Query(default=False, alias="all"),
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Route #12. Without ``f_*`` and ``all`` it lists what belongs to this
    character (D291); with either, stage 3's filters apply instead (#1243).
    Always answers ``fits``, ``fits_label``, ``filters`` and ``total``."""
    size = per_page or limit
    try:
        ctx = await sheet_service.open_sheet(db, campaign_id, sheet_id, user)
        out = await sheet_service.picker(
            db,
            ctx,
            q=q,
            kind=kind,
            field=field,
            level_max=level_max,
            limit=size,
            category=category,
            ancestry_id=ancestry_id,
            class_id=class_id,
            offset=(page - 1) * size,
            f_params=_f_params(request),
            sort=sort,
            show_all=all_,
        )
        out = {**out, "page": page, "per_page": size}
    except SheetError as exc:
        return _error(exc)
    return _json(out)


# ── #15–17 Show the table, Take it back (D206) ───────────────────────────────


@router.get("/{campaign_id}/sheets/{sheet_id}/reveal")
async def read_reveal(
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """The Show the table dialog: each group, whether the party reads it
    now, the ones never shown; the targets; the session being played."""
    try:
        ctx = await sheet_service.open_sheet(db, campaign_id, sheet_id, user)
        return _json(await sheet_reveal.read(db, ctx))
    except SheetError as exc:
        return _error(exc)


@router.post("/{campaign_id}/sheets/{sheet_id}/reveal")
async def show_the_table(
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    payload: RevealIn,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """The groups become the party's for good; while a session is being
    played, the party's lines are shown at the table now as well."""
    try:
        ctx = await sheet_service.open_sheet(
            db, campaign_id, sheet_id, user, for_update=True
        )
        out = await sheet_reveal.show(db, ctx, payload.groups, list(payload.targets))
    except SheetError as exc:
        return _error(exc)
    await db.commit()
    return _json(out)


@router.post("/{campaign_id}/sheets/{sheet_id}/reveal/take-back")
async def take_it_back(
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    payload: TakeBackIn,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """The groups (all when none are named) back to the GMs'; every live
    showing of the block taken down, as a handout's is (D238)."""
    try:
        ctx = await sheet_service.open_sheet(
            db, campaign_id, sheet_id, user, for_update=True
        )
        out = await sheet_reveal.take_back(db, ctx, payload.groups)
    except SheetError as exc:
        return _error(exc)
    await db.commit()
    return _json(out)


# ── #18 Make a block (IS-421) ────────────────────────────────────────────────


@router.post("/{campaign_id}/sheets/{sheet_id}/project")
async def make_a_block(
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    payload: ProjectIn,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """A new NPC page, the GMs' alone, whose block is copied from this
    character's sheet as it is now."""
    try:
        ctx = await sheet_service.open_sheet(db, campaign_id, sheet_id, user)
        out = await sheet_reveal.project(db, ctx, payload.title)
    except SheetError as exc:
        return _error(exc)
    await db.commit()
    return _json(out, status.HTTP_201_CREATED)


# ── #22–25 Start a character (wave B, PR 15) ─────────────────────────────────


@router.get("/{campaign_id}/sheets/creations")
async def list_creations(
    campaign_id: uuid.UUID,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Members' "Carry on with …" (Q7): the characters still being started
    that this reader may carry on (their own; every one for a GM). Those left
    for 30 days are not listed; a daily task deletes them (#1206)."""
    out = await sheet_creation.waiting(db, campaign_id, user)
    return _json(out)


@router.post("/{campaign_id}/sheets/creations")
async def start_creation(
    campaign_id: uuid.UUID,
    payload: CreationStart,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Route #22: start a character (D202: its page is made at Finish).
    201 with ``{sheet, steps}``; 200 when the page already had one being
    started, which is carried on."""
    try:
        out, made = await sheet_creation.start(
            db, campaign_id, user, payload.model_dump(exclude_unset=True)
        )
    except SheetError as exc:
        return _error(exc)
    await db.commit()
    return _json(out, status.HTTP_201_CREATED if made else status.HTTP_200_OK)


@router.get("/{campaign_id}/sheets/{sheet_id}/creation")
async def read_creation(
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """A character being started, as route #22 answers: its page reloads
    from here."""
    try:
        ctx = await sheet_service.open_sheet(db, campaign_id, sheet_id, user)
        return _json(await sheet_creation.read(db, ctx))
    except SheetError as exc:
        return _error(exc)


@router.post("/{campaign_id}/sheets/{sheet_id}/roll")
async def roll_generator(
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    payload: RollIn,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Route #23: the server rolls, and keeps every die (D85: creation and
    levelling only)."""
    try:
        ctx = await sheet_service.open_sheet(
            db, campaign_id, sheet_id, user, for_update=True
        )
        out = await sheet_creation.roll(db, ctx, payload.model_dump())
    except SheetError as exc:
        return _error(exc)
    await db.commit()
    return _json(out)


@router.post("/{campaign_id}/sheets/{sheet_id}/finish")
async def finish_creation(
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    payload: FinishIn,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Route #24: 422 names the steps still to do; otherwise the page is
    made (when there is none), the character linked or made, and the sheet
    is the character's."""
    try:
        ctx = await sheet_service.open_sheet(
            db, campaign_id, sheet_id, user, for_update=True
        )
        try:
            out = await sheet_creation.finish(db, ctx, payload.expected_version)
        except SheetChanged as exc:
            current = await sheet_service.sheet_out(db, ctx)
            return _json({"detail": exc.detail, "current": current}, 409)
    except SheetError as exc:
        return _error(exc)
    await db.commit()
    return _json(out)


@router.delete("/{campaign_id}/sheets/{sheet_id}")
async def delete_creation(
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Route #25: only a character still being started (409 otherwise)."""
    try:
        ctx = await sheet_service.open_sheet(
            db, campaign_id, sheet_id, user, for_update=True
        )
        await sheet_creation.discard(db, ctx)
    except SheetError as exc:
        return _error(exc)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── #26–28 Level up (wave B, PR 16) ──────────────────────────────────────────


@router.get("/{campaign_id}/sheets/{sheet_id}/options")
async def level_options(
    request: Request,
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    kind: str | None = Query(default=None, max_length=40),
    category: str | None = Query(default=None, max_length=60),
    level: int | None = Query(default=None, ge=1, le=30),
    step: str | None = Query(default=None, max_length=60),
    q: str | None = Query(default=None, max_length=200),
    per_page: int = Query(default=20, ge=1, le=100),
    page: int = Query(default=1, ge=1),
    sort: str | None = Query(default=None, max_length=40),
    all_: bool = Query(default=False, alias="all"),
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Route #26: the feats a level's step may take, each ``eligible`` or
    with ``why`` not (its level, its prerequisites, already taken), as
    ``results`` with ``fits``, ``fits_label``, ``filters`` and ``total``.
    ``f_*`` or ``all=1`` list a page of the whole kind instead (#1243)."""
    try:
        ctx = await sheet_service.open_sheet(db, campaign_id, sheet_id, user)
        out = await sheet_levelup.options(
            db,
            ctx,
            kind=kind,
            category=category,
            level=level,
            step=step,
            q=q,
            f_params=_f_params(request),
            sort=sort,
            show_all=all_,
            page=page,
            per_page=per_page,
        )
    except SheetError as exc:
        return _error(exc)
    return _json(out)


@router.post("/{campaign_id}/sheets/{sheet_id}/level-up/preview")
async def level_up_preview(
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    payload: LevelUpIn,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Route #27: the level's steps, what is chosen, and What changes.
    Changes nothing."""
    try:
        ctx = await sheet_service.open_sheet(db, campaign_id, sheet_id, user)
        out = await sheet_levelup.preview(db, ctx, payload.model_dump())
    except SheetError as exc:
        return _error(exc)
    return _json(out)


@router.post("/{campaign_id}/sheets/{sheet_id}/level-up/apply")
async def level_up_apply(
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    payload: LevelApplyIn,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Route #28, Reach level n: a ``level_before`` version, the level, a
    ``level_up`` version and a milestone on the last played session (D210).
    409 with ``current`` when the sheet moved on."""
    try:
        ctx = await sheet_service.open_sheet(
            db, campaign_id, sheet_id, user, for_update=True
        )
        try:
            out = await sheet_levelup.apply(db, ctx, payload.model_dump())
        except SheetChanged as exc:
            current = await sheet_service.sheet_out(db, ctx)
            return _json({"detail": exc.detail, "current": current}, 409)
    except SheetError as exc:
        return _error(exc)
    await db.commit()
    return _json(out)


# ── #29, #30 A milestone campaign's GM hands the level over (D255, #1007) ────


@router.put("/{campaign_id}/sheets/{sheet_id}/level-waiting")
async def let_them_level_up(
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Route #29: a GM of a campaign that levels by milestones marks the
    character's next level as waiting, and its player may then level up. The
    player is told in the bell. No version. 403 for anyone but a GM; 409 in an
    XP campaign, at the last level, or for a character nobody plays."""
    try:
        ctx = await sheet_service.open_sheet(
            db, campaign_id, sheet_id, user, for_update=True
        )
        out = await sheet_levelup.offer(db, ctx)
    except SheetError as exc:
        return _error(exc)
    await db.commit()
    return _json(out)


@router.delete("/{campaign_id}/sheets/{sheet_id}/level-waiting")
async def take_the_level_back(
    campaign_id: uuid.UUID,
    sheet_id: uuid.UUID,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Route #30: the GM takes the mark back; nothing is waiting. No version."""
    try:
        ctx = await sheet_service.open_sheet(
            db, campaign_id, sheet_id, user, for_update=True
        )
        out = await sheet_levelup.take_back(db, ctx)
    except SheetError as exc:
        return _error(exc)
    await db.commit()
    return _json(out)
