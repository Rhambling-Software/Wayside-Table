"""Content pack and reference-lookup API routes (#553 §6).

Three audiences, one router, because they are three views of the same two
tables and splitting them across modules would put the visibility rules in
three places:

* **members** search and read. Nothing here can write.
* **admins** own instance-scope packs, and may disable, enable or remove *any*
  pack including a campaign's — a host has to be able to act on anything on the
  instance when a rightsholder writes in (#555).
* **GMs** own their own campaign's packs and nothing else. An instance pack is
  simply not there as far as the campaign routes are concerned: they answer
  404, not 403, because "there is no such pack in this campaign" is true and
  403 would confirm the existence of something the GM has no business knowing
  about from here.

The import endpoint accepts either a multipart upload or a JSON ``{"url": …}``
body, which FastAPI cannot express as one signature — ``Form`` parameters make
a JSON body a 422 before any handler runs. The request is therefore parsed by
hand in :func:`_read_import_request`, which is the price of the spec's single
endpoint and is cheaper than two endpoints that must be kept in step.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import (
    _reject_if_trashed,
    get_current_user,
    require_admin,
    require_gm,
)
from app.database import get_db
from app.models.campaign import CampaignMember, MemberRole
from app.models.content_pack import ContentPack, utcnow
from app.models.game_system import GameSystem
from app.models.reference_entry import ReferenceEntry
from app.models.user import User
from app.reference import adapters as adapter_registry
from app.reference.adapters.open5e import SRD_2014_NOTICE, SRD_2024_NOTICE
from app.reference import editions
from app.reference import affirmation as affirmation_module
from app.reference import browse as reference_browse
from app.reference import (
    browse_defs,
    export_service,
    facet_service,
    import_service,
    pack_state,
    search_service,
)
from app.services import audit_service, campaign_access
from app.version import APP_VERSION

router = APIRouter()

#: Starter packs are built by a repo script from a source whose licence permits
#: redistribution and attached to the release as assets (#553 §9, #1200).
#: Nothing is bundled in the image.
#:
#: The asset URL is built from the *running* version's tag, so a release
#: candidate fetches from its own release, the final from its own, and a
#: self-hoster pinned to an old tag keeps getting the packs that went with it.
#: The release has to exist before an asset can be attached to it, so the
#: assets cannot be named in the code that ships with that release; deriving
#: the URL from ``APP_VERSION`` is what lets the code be written first. The two
#: files are uploaded to each tag's release (docs/OPERATIONS.md, "Building the
#: starter packs"); a release without them answers the fetch with a 404, which
#: the import reports as a failed fetch.
STARTER_RELEASE_BASE = "https://git.rhoving.com/rbrooks/Wayside-Table/releases/download"

_ORC_STARTER_LICENCE = {
    "id": "orc",
    "name": "ORC License",
    "url": "https://paizo.com/orclicense",
    "redistributable": True,
    "notice": (
        "This product is licensed under the ORC License located at the Library "
        "of Congress at TX 9-307-067 and available online at various locations. "
        "The pack itself carries the full attribution to the Paizo Inc. "
        "products it draws on."
    ),
}

_SRD_STARTER_LICENCE = {
    "id": "cc-by-4.0",
    "name": "Creative Commons Attribution 4.0 International",
    "url": "https://creativecommons.org/licenses/by/4.0/legalcode",
    "redistributable": True,
    "notice": SRD_2024_NOTICE,
}

#: The SRD 5.1 starter's licence (D371): the same CC-BY-4.0, the 5.1 notice.
_SRD_2014_STARTER_LICENCE = {**_SRD_STARTER_LICENCE, "notice": SRD_2014_NOTICE}


def starter_url(filename: str) -> str:
    """Where this version's release keeps *filename*."""
    return f"{STARTER_RELEASE_BASE}/v{APP_VERSION}/{filename}"


def starters() -> tuple[dict, ...]:
    """The starter packs this version can fetch, built from APP_VERSION."""
    return (
        {
            "key": "pf2e-orc",
            "name": "Pathfinder 2e core reference (ORC)",
            "system_key": "pf2e",
            "licence": dict(_ORC_STARTER_LICENCE),
            "url": starter_url("pf2e-orc.qbpack"),
            "description": (
                "The Player Core's classes, ancestries, heritages, backgrounds, "
                "feats and equipment, with the remaster's creatures, spells, "
                "actions and conditions. Setting text is left out."
            ),
        },
        {
            "key": "open5e-srd",
            "name": "D&D 5e SRD 5.2.1 (2024)",
            "system_key": "dnd5e",
            "edition": "2024",
            "licence": dict(_SRD_STARTER_LICENCE),
            "url": starter_url("open5e-srd.qbpack"),
            "description": (
                "The 2024 rules: the 5.2.1 SRD's classes, species, backgrounds, "
                "feats and equipment, with its creatures, spells, conditions "
                "and rules."
            ),
        },
        {
            # D371: a campaign may play by the 2014 rules, so they have their
            # own starter, never mixed with the 2024 one.
            "key": "open5e-srd-2014",
            "name": "D&D 5e SRD 5.1 (2014)",
            "system_key": "dnd5e",
            "edition": "2014",
            "licence": dict(_SRD_2014_STARTER_LICENCE),
            "url": starter_url("open5e-srd-2014.qbpack"),
            "description": (
                "The 2014 rules: the 5.1 SRD's classes, races, backgrounds, "
                "feats and equipment, with its creatures, spells, conditions "
                "and rules."
            ),
        },
    )


# ── Schemas ───────────────────────────────────────────────────────────────────


class AffirmationResponse(BaseModel):
    version: str
    text: str
    text_sha256: str


class FormatResponse(BaseModel):
    id: str
    name: str
    extensions: list[str]


class ContentPackResponse(BaseModel):
    id: uuid.UUID
    scope: str
    campaign_id: uuid.UUID | None
    system_id: uuid.UUID
    system_key: str | None
    key: str
    name: str
    version: str | None
    publisher: str | None
    description: str | None
    language: str
    format: str
    source: dict
    licence: dict
    #: The licences its records carry themselves, each once, where they differ
    #: from the pack's own (#1741).
    record_licences: list[dict] = []
    counts: dict
    status: str
    #: Empty, like ``pending_update.detail``, ``affirmation``, ``imported_by``,
    #: ``disabled_by`` and the address in ``source``, for people who don't run
    #: this pack (#1737).
    status_detail: str | None
    #: ``{"state": "reading"|"failed", "version", "at", "detail"}`` while a newer
    #: file is read for a pack in use, and after that file failed (#1740).
    pending_update: dict | None = None
    default_visibility: str
    affirmation: dict
    imported_by: uuid.UUID | None
    imported_at: datetime
    created_at: datetime
    updated_at: datetime
    disabled_at: datetime | None
    disabled_by: uuid.UUID | None
    #: D371: which D&D 5e rules a 5e pack's content is from, read from its
    #: documents: "2024", "2014", "mixed", or None (not 5e, or no SRD).
    edition: str | None = None


class ImportResponse(BaseModel):
    pack: ContentPackResponse
    warnings: list[str]
    #: ``"sync"`` when the pack was imported inside this request, ``"queued"``
    #: when it is large enough to have gone to a worker — poll the pack for
    #: ``status`` in that case.
    mode: str
    #: Pack format v2: one entry per sheet definition the pack carried, as
    #: ``pack_sheets`` documents (also kept on ``pack.counts.sheet_definitions``,
    #: which is where to read it after a queued import finishes). Empty when
    #: the pack carried none, or when the import was queued.
    sheet_definitions: list[dict] = []


class ReferenceSearchResult(BaseModel):
    id: uuid.UUID
    kind: str
    slug: str
    name: str
    level: float | None
    traits: list[str]
    summary: str
    visibility: str
    has_stats: bool
    source: dict


class ReferenceKindCount(BaseModel):
    kind: str
    label: str
    count: int
    gm_only: int


class ReferencePackOption(BaseModel):
    id: uuid.UUID
    name: str
    scope: str


class ReferenceKindsResponse(BaseModel):
    kinds: list[ReferenceKindCount]
    packs: list[ReferencePackOption]
    gm_only_total: int


class ReferenceLevelRange(BaseModel):
    min: float | None
    max: float | None


class ReferencePageResponse(BaseModel):
    total: int
    page: int
    per_page: int
    capped: bool
    level_range: ReferenceLevelRange
    items: list[ReferenceSearchResult]


class ReferenceFilterChoice(BaseModel):
    value: str
    label: str
    count: int


class ReferenceFilterRange(BaseModel):
    min: float | None
    max: float | None


class ReferenceFilter(BaseModel):
    key: str
    label: str
    type: str  # range | choice | multi | flag
    unit: str | None
    replaces: str | None
    choices: list[ReferenceFilterChoice] | None
    range: ReferenceFilterRange | None
    count: int | None


class ReferenceSort(BaseModel):
    key: str
    label: str


class ReferenceFiltersResponse(BaseModel):
    filters: list[ReferenceFilter]
    sorts: list[ReferenceSort]


class ReferenceEntryResponse(BaseModel):
    id: uuid.UUID
    kind: str
    slug: str
    name: str
    level: float | None
    traits: list[str]
    summary: str
    body_md: str
    stats: dict | None
    extra: dict
    visibility: str
    source_ref: dict
    licence: dict
    source: dict


class ReferenceLibraryPack(BaseModel):
    id: uuid.UUID
    name: str


class ReferenceLibrarySystem(BaseModel):
    id: uuid.UUID
    key: str
    name: str
    packs: list[ReferenceLibraryPack]
    gm_visible: bool


class ReferenceLibraryResponse(BaseModel):
    systems: list[ReferenceLibrarySystem]


class DisableRequest(BaseModel):
    reason: str = ""


class StarterResponse(BaseModel):
    key: str
    name: str
    system_key: str
    licence: dict
    url: str
    description: str | None = None
    #: D371: "2024" or "2014" for a 5e starter, else None.
    edition: str | None = None


# ── Helpers ───────────────────────────────────────────────────────────────────


async def _system_keys(db: AsyncSession, packs: list[ContentPack]) -> dict:
    if not packs:
        return {}
    ids = {pack.system_id for pack in packs}
    rows = (
        await db.execute(
            select(GameSystem.id, GameSystem.key).where(GameSystem.id.in_(ids))
        )
    ).all()
    return {row.id: row.key for row in rows}


async def _editions(db: AsyncSession, packs: list[ContentPack], keys: dict) -> dict:
    """D371: each 5e pack's edition, by pack id."""
    dnd5e_ids = {system_id for system_id, key in keys.items() if key == "dnd5e"}
    if not dnd5e_ids:
        return {}
    return await editions.pack_editions(db, packs, dnd5e_ids)


async def _pack_response(db: AsyncSession, pack: ContentPack) -> ContentPackResponse:
    keys = await _system_keys(db, [pack])
    return _build_pack_response(
        pack,
        keys,
        await _editions(db, [pack], keys),
        await export_service.record_notices(db, [pack], gm=True),
    )


def _build_pack_response(
    pack: ContentPack,
    keys: dict,
    pack_editions: dict | None = None,
    notices: dict | None = None,
    *,
    runs_it: bool = True,
) -> ContentPackResponse:
    """*runs_it*: whether the reader is an admin or a GM of the pack's campaign.
    Everyone else is told what the pack is and whether it is on, not who loaded
    it, from which address, or why it failed."""
    source = pack.source or {}
    pending = pack.pending_update
    if not runs_it:
        # A fetched pack's file name is the end of its address.
        told = ("bytes",) if source.get("url") else ("bytes", "filename")
        source = {key: source[key] for key in told if key in source}
        pending = {**pending, "detail": None} if pending else None
    return ContentPackResponse(
        id=pack.id,
        scope=pack.scope,
        campaign_id=pack.campaign_id,
        system_id=pack.system_id,
        system_key=keys.get(pack.system_id),
        key=pack.key,
        name=pack.name,
        version=pack.version,
        publisher=pack.publisher,
        description=pack.description,
        language=pack.language,
        format=pack.format,
        source=source,
        licence=pack.licence or {},
        record_licences=(notices or {}).get(pack.id, []),
        counts=pack.counts or {},
        status=pack.status,
        status_detail=pack.status_detail if runs_it else None,
        pending_update=pending,
        default_visibility=pack.default_visibility,
        affirmation=(pack.affirmation or {}) if runs_it else {},
        imported_by=pack.imported_by if runs_it else None,
        imported_at=pack.imported_at,
        created_at=pack.created_at,
        updated_at=pack.updated_at,
        disabled_at=pack.disabled_at,
        disabled_by=pack.disabled_by if runs_it else None,
        edition=(pack_editions or {}).get(pack.id),
    )


async def _require_membership(
    db: AsyncSession, campaign_id: uuid.UUID, user: User
) -> None:
    """Same gate the campaign-scoped routes use, for a query-parameter id."""
    await _reject_if_trashed(db, campaign_id)
    member = await db.scalar(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == user.id,
        )
    )
    if member is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You aren't a member of this campaign. Ask its GM for an invite link.",
        )
    await campaign_access.check_id(db, campaign_id)


async def _require_gm_of(db: AsyncSession, campaign_id: uuid.UUID, user: User) -> None:
    """Same gate as :func:`_require_membership`, plus the ``gm`` role — for
    "Make it ours" (lane 8 PR 5), which writes a new page."""
    await _reject_if_trashed(db, campaign_id)
    member = await db.scalar(
        select(CampaignMember).where(
            CampaignMember.campaign_id == campaign_id,
            CampaignMember.user_id == user.id,
        )
    )
    if member is None or member.role != MemberRole.gm:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a GM can do this.",
        )
    await campaign_access.check_id(db, campaign_id)


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"true", "1", "yes", "on"}


async def _read_upload(upload) -> bytes:
    """Read an upload, refusing anything past the cap without buffering it all."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > import_service.MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=(
                    f"That file is larger than {import_service.MAX_UPLOAD_BYTES} "
                    "bytes."
                ),
            )
        chunks.append(chunk)
    return b"".join(chunks)


class _ImportRequest(BaseModel):
    data: bytes | None = None
    url: str | None = None
    filename: str = "content-pack"
    format: str | None = None
    system_key: str | None = None
    affirmed: bool = False
    affirmation_version: str | None = None
    default_visibility: str | None = None


async def _read_import_request(request: Request) -> _ImportRequest:
    """Accept either a multipart upload or a JSON body carrying a URL."""
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type == "application/json":
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="The request body isn't valid JSON.",
            )
        if not isinstance(body, dict):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="The request body must be a JSON object.",
            )

        def _text(name: str) -> str | None:
            value = body.get(name)
            if value is None:
                return None
            if not isinstance(value, str):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"The {name} must be text.",
                )
            return value.strip() or None

        return _ImportRequest(
            url=_text("url"),
            format=_text("format"),
            system_key=_text("system_key"),
            affirmed=_as_bool(body.get("affirmed")),
            affirmation_version=_text("affirmation_version"),
            default_visibility=_text("default_visibility"),
        )

    form = await request.form()

    def _field(name: str) -> str | None:
        value = form.get(name)
        return value.strip() or None if isinstance(value, str) else None

    upload = form.get("file")
    data: bytes | None = None
    filename = "content-pack"
    if upload is not None and hasattr(upload, "read"):
        data = await _read_upload(upload)
        filename = getattr(upload, "filename", None) or filename
    return _ImportRequest(
        data=data,
        url=_field("url"),
        filename=filename,
        format=_field("format"),
        system_key=_field("system_key"),
        affirmed=_as_bool(_field("affirmed")),
        affirmation_version=_field("affirmation_version"),
        default_visibility=_field("default_visibility"),
    )


async def _run_import(
    db: AsyncSession,
    payload: _ImportRequest,
    *,
    scope: str,
    campaign_id: uuid.UUID | None,
    user: User,
    default_visibility: str,
) -> ImportResponse | JSONResponse:
    """Shared body of the admin and GM import endpoints.

    Returns a :class:`JSONResponse` rather than raising for the missing-or-stale
    affirmation, because that one refusal carries a second key beside ``detail``
    and ``HTTPException`` can only put things *inside* it. Everything else here
    is an ordinary ``HTTPException`` with a string.
    """
    if payload.default_visibility:
        if payload.default_visibility not in ("members", "gm"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="The default_visibility must be “members” or “gm”.",
            )
        default_visibility = payload.default_visibility

    data = payload.data
    if data is None:
        if not payload.url:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Send a file or a URL.",
            )
        # Affirmation first: nothing is fetched on behalf of an unaffirmed
        # request, so the endpoint cannot be used as a blind URL fetcher.
        try:
            affirmation_module.check(payload.affirmed, payload.affirmation_version)
        except affirmation_module.AffirmationRequired as exc:
            return JSONResponse(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                content=exc.payload,
            )
        try:
            data, filename = await import_service.fetch_pack(payload.url)
        except import_service.PackFetchError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc
    else:
        filename = payload.filename

    try:
        with import_service.first_import_alone():
            pack, warnings, mode = await import_service.import_pack(
                db,
                data=data,
                filename=filename,
                url=payload.url,
                scope=scope,
                campaign_id=campaign_id,
                system_key=payload.system_key,
                format_hint=payload.format,
                default_visibility=default_visibility,
                user=user,
                affirmed=payload.affirmed,
                affirmation_version=payload.affirmation_version,
            )
    except affirmation_module.AffirmationRequired as exc:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=exc.payload
        )
    except import_service.PackClash as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    except import_service.PackImportError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc

    await db.commit()
    return ImportResponse(
        pack=await _pack_response(db, pack),
        warnings=warnings,
        mode=mode,
        sheet_definitions=(pack.counts or {}).get("sheet_definitions", []),
    )


async def _get_pack_or_404(
    db: AsyncSession, pack_id: uuid.UUID, *, lock: bool = False
) -> ContentPack:
    """*lock* it to change it: an import may be writing the same pack."""
    if lock:
        pack = await pack_state.locked(db, pack_id)
    else:
        pack = await db.get(ContentPack, pack_id)
    if pack is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that content pack. Check the link and try again.",
        )
    return pack


async def _disable(
    db: AsyncSession, pack: ContentPack, *, reason: str, user: User
) -> ContentPack:
    await pack_state.turn_off(
        db, pack, detail=reason or None, by=user.id, when=utcnow()
    )
    await audit_service.log_event(
        db,
        event="content_pack.disable",
        description=f"Disabled content pack '{pack.name}'"
        + (f": {reason}" if reason else ""),
        actor_id=user.id,
        campaign_id=pack.campaign_id,
        target_type="content_pack",
        target_id=str(pack.id),
        context={"scope": pack.scope, "key": pack.key, "reason": reason or None},
    )
    await db.commit()
    return pack


async def _enable(db: AsyncSession, pack: ContentPack, *, user: User) -> ContentPack:
    try:
        await pack_state.turn_on(db, pack, detail=None, when=utcnow())
    except pack_state.PackStateError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    await audit_service.log_event(
        db,
        event="content_pack.enable",
        description=f"Re-enabled content pack '{pack.name}'",
        actor_id=user.id,
        campaign_id=pack.campaign_id,
        target_type="content_pack",
        target_id=str(pack.id),
        context={"scope": pack.scope, "key": pack.key},
    )
    await db.commit()
    return pack


async def _remove(db: AsyncSession, pack: ContentPack, *, user: User) -> None:
    counts = pack.counts or {}
    await audit_service.log_event(
        db,
        event="content_pack.remove",
        description=(
            f"Removed content pack '{pack.name}' "
            f"({counts.get('records', 0)} records)"
        ),
        actor_id=user.id,
        campaign_id=pack.campaign_id,
        target_type="content_pack",
        target_id=str(pack.id),
        context={"scope": pack.scope, "key": pack.key, "counts": counts},
    )
    await pack_state.remove(db, pack)
    await db.commit()


async def _export(db: AsyncSession, pack: ContentPack, *, user: User) -> Response:
    payload, manifest = await export_service.export_pack(db, pack)
    await audit_service.log_event(
        db,
        event="content_pack.export",
        description=(
            f"Exported content pack '{pack.name}' "
            f"({manifest['counts']['records']} records, "
            f"{len(manifest['withheld'])} withheld)"
        ),
        actor_id=user.id,
        campaign_id=pack.campaign_id,
        target_type="content_pack",
        target_id=str(pack.id),
        context={
            "scope": pack.scope,
            "key": pack.key,
            "included": manifest["counts"]["records"],
            "withheld": len(manifest["withheld"]),
        },
    )
    await db.commit()
    return Response(
        content=payload,
        media_type="application/zip",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{export_service.export_filename(pack)}"'
            ),
            "X-Content-Pack-Withheld": str(len(manifest["withheld"])),
        },
    )


# ── Members ───────────────────────────────────────────────────────────────────


@router.get(
    "/content-packs/affirmation",
    response_model=AffirmationResponse,
    tags=["content-packs"],
)
async def get_affirmation(
    _: User = Depends(get_current_user),
) -> AffirmationResponse:
    """The text an importer must agree to, and the hash the server records."""
    return AffirmationResponse(**affirmation_module.current())


@router.get(
    "/content-packs/formats",
    response_model=list[FormatResponse],
    tags=["content-packs"],
)
async def list_formats(
    _: User = Depends(get_current_user),
) -> list[FormatResponse]:
    """The formats this Wayside Table can read, in detection order."""
    return [FormatResponse(**entry) for entry in adapter_registry.list_formats()]


@router.get(
    "/content-packs",
    response_model=list[ContentPackResponse],
    tags=["content-packs"],
)
async def list_content_packs(
    scope: str = Query(default="instance", pattern="^(instance|campaign)$"),
    campaign_id: uuid.UUID | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[ContentPackResponse]:
    """List packs. Read-only; importing and removing live on the scoped routes."""
    stmt = select(ContentPack).where(ContentPack.scope == scope)
    if scope == "campaign":
        if campaign_id is not None:
            await _require_membership(db, campaign_id, current_user)
            stmt = stmt.where(ContentPack.campaign_id == campaign_id)
        elif not current_user.is_admin:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Send a campaign_id to list a campaign's packs.",
            )
    packs = list((await db.execute(stmt.order_by(ContentPack.name))).scalars().all())
    keys = await _system_keys(db, packs)
    pack_editions = await _editions(db, packs, keys)
    runs_them = current_user.is_admin
    if scope == "campaign" and not runs_them:
        _member, runs_them = await search_service.campaign_standing(
            db, campaign_id, current_user
        )
    notices = await export_service.record_notices(db, packs, gm=runs_them)
    return [
        _build_pack_response(pack, keys, pack_editions, notices, runs_it=runs_them)
        for pack in packs
    ]


@router.get(
    "/game-systems/{system_key}/reference",
    response_model=list[ReferenceSearchResult],
    tags=["content-packs"],
)
async def search_reference(
    system_key: str,
    q: str | None = Query(default=None, max_length=200),
    kind: str | None = Query(default=None, max_length=40),
    level_min: float | None = Query(default=None),
    level_max: float | None = Query(default=None),
    campaign_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=search_service.DEFAULT_LIMIT, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[ReferenceSearchResult]:
    """Search the reference content visible to this caller for this system."""
    if campaign_id is not None:
        await _require_membership(db, campaign_id, current_user)
    results = await search_service.search(
        db,
        system_key=system_key,
        q=q,
        kind=kind,
        level_min=level_min,
        level_max=level_max,
        campaign_id=campaign_id,
        user=current_user,
        limit=limit,
    )
    return [ReferenceSearchResult(**row) for row in results]


@router.get(
    "/game-systems/{system_key}/reference/kinds",
    response_model=ReferenceKindsResponse,
    tags=["content-packs"],
)
async def reference_kinds(
    system_key: str,
    campaign_id: uuid.UUID | None = Query(default=None),
    pack_id: uuid.UUID | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ReferenceKindsResponse:
    """The kinds of reference record this caller can browse, with counts (#1240)."""
    if campaign_id is not None:
        await _require_membership(db, campaign_id, current_user)
    counts = await search_service.kind_counts(
        db,
        system_key=system_key,
        campaign_id=campaign_id,
        user=current_user,
        pack_id=pack_id,
    )
    packs = await search_service.visible_packs(
        db, system_key=system_key, campaign_id=campaign_id, user=current_user
    )
    counts.sort(key=lambda row: reference_browse.kind_sort_key(row[0]))
    return ReferenceKindsResponse(
        kinds=[
            ReferenceKindCount(
                kind=kind,
                label=reference_browse.kind_label(system_key, kind),
                count=n,
                gm_only=gm,
            )
            for kind, n, gm in counts
            if n > 0
        ],
        packs=[ReferencePackOption(**p) for p in packs],
        gm_only_total=sum(gm for _k, _n, gm in counts),
    )


def _selection(
    request: Request, system_key: str, kind: str | None, sort: str | None
) -> browse_defs.Selection:
    """The request's ``f_<key>`` filters and ``sort``, validated against the
    kind's browse definition (#1242). A filter the kind does not have, or a
    value that is not of its shape, is a 400 with a plain sentence."""
    params = {
        key[2:]: value
        for key, value in request.query_params.items()
        if key.startswith("f_")
    }
    try:
        return browse_defs.parse_selection(system_key, kind, params, sort)
    except browse_defs.BrowseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get(
    "/game-systems/{system_key}/reference/filters",
    response_model=ReferenceFiltersResponse,
    tags=["content-packs"],
)
async def reference_filters(
    request: Request,
    system_key: str,
    kind: str = Query(max_length=40),
    q: str | None = Query(default=None, max_length=200),
    level_min: float | None = Query(default=None),
    level_max: float | None = Query(default=None),
    campaign_id: uuid.UUID | None = Query(default=None),
    pack_id: uuid.UUID | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ReferenceFiltersResponse:
    """The game system's own filters for one kind, with counts (#1242, D310-D311).

    Takes the query, the level and the ``f_*`` that ``/page`` takes. A choice's
    count leaves out its own filter; a filter no visible record can fill is
    left out.
    """
    if campaign_id is not None:
        await _require_membership(db, campaign_id, current_user)
    selection = _selection(request, system_key, kind, None)
    body = await facet_service.filters_response(
        db,
        system_key=system_key,
        kind=kind,
        selection=selection,
        q=q,
        level_min=level_min,
        level_max=level_max,
        campaign_id=campaign_id,
        user=current_user,
        pack_id=pack_id,
    )
    return ReferenceFiltersResponse(**body)


@router.get(
    "/game-systems/{system_key}/reference/page",
    response_model=ReferencePageResponse,
    tags=["content-packs"],
)
async def reference_page(
    request: Request,
    system_key: str,
    q: str | None = Query(default=None, max_length=200),
    kind: str | None = Query(default=None, max_length=40),
    level_min: float | None = Query(default=None),
    level_max: float | None = Query(default=None),
    campaign_id: uuid.UUID | None = Query(default=None),
    pack_id: uuid.UUID | None = Query(default=None),
    sort: str | None = Query(default=None, max_length=40),
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=50, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ReferencePageResponse:
    """One numbered page of a kind, A-Z, or of a ranked search (#1240).

    Without a query every record is reachable; with one, only the best
    ``search_service.CANDIDATES`` are, and ``capped`` says so. ``f_<key>`` and
    ``sort`` apply the game system's own filters and sorts (#1242).
    """
    if campaign_id is not None:
        await _require_membership(db, campaign_id, current_user)
    selection = _selection(request, system_key, kind, sort)
    return await _build_reference_page(
        db,
        system_key=system_key,
        q=q,
        kind=kind,
        level_min=level_min,
        level_max=level_max,
        campaign_id=campaign_id,
        user=current_user,
        pack_id=pack_id,
        page=page,
        per_page=per_page,
        selection=selection,
    )


async def _build_reference_page(
    db: AsyncSession,
    *,
    page: int,
    per_page: int,
    admin_pack_id: uuid.UUID | None = None,
    **filters: Any,
) -> ReferencePageResponse:
    """The numbered page both the reference route and the admin's browse of one
    pack return, so the paging and capping rules are one piece of code."""
    has_query = bool((filters.get("q") or "").split())
    if admin_pack_id is not None:
        filters["admin_pack_id"] = admin_pack_id
    matched = await search_service.count(db, **filters)
    capped = has_query and matched > search_service.CANDIDATES
    total = min(matched, search_service.CANDIDATES) if has_query else matched
    offset = (page - 1) * per_page
    results = (
        await search_service.search(
            db,
            **filters,
            limit=per_page,
            ceiling=per_page,
            offset=offset,
            uncapped_offset=True,
        )
        if offset < total
        else []
    )
    lo, hi = await search_service.level_range(
        db,
        system_key=filters["system_key"],
        kind=filters.get("kind"),
        campaign_id=filters.get("campaign_id"),
        user=filters.get("user"),
        pack_id=filters.get("pack_id"),
        admin_pack_id=admin_pack_id,
    )
    return ReferencePageResponse(
        total=total,
        page=page,
        per_page=per_page,
        capped=capped,
        level_range=ReferenceLevelRange(min=lo, max=hi),
        items=[ReferenceSearchResult(**row) for row in results],
    )


@router.get(
    "/reference/library",
    response_model=ReferenceLibraryResponse,
    tags=["content-packs"],
)
async def reference_library(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ReferenceLibraryResponse:
    """The server's rules library (#1241, D305): each game system with an active
    instance pack that holds a record, and those packs. Never a campaign's pack.
    ``gm_visible`` says whether this caller sees that system's GM-only records
    (D306). Declared before ``/reference/{entry_id}`` so the literal wins."""
    has_records = (
        select(ReferenceEntry.id)
        .where(ReferenceEntry.pack_id == ContentPack.id)
        .exists()
    )
    rows = (
        await db.execute(
            select(GameSystem, ContentPack.id, ContentPack.name)
            .join(ContentPack, ContentPack.system_id == GameSystem.id)
            .where(
                GameSystem.is_active.is_(True),
                ContentPack.scope == "instance",
                ContentPack.status == "active",
                has_records,
            )
            .order_by(GameSystem.name, GameSystem.id, ContentPack.name, ContentPack.id)
        )
    ).all()
    systems: dict[uuid.UUID, ReferenceLibrarySystem] = {}
    for system, pack_id, pack_name in rows:
        if system.id not in systems:
            systems[system.id] = ReferenceLibrarySystem(
                id=system.id,
                key=system.key,
                name=system.name,
                packs=[],
                gm_visible=await search_service.library_gm(db, current_user, system.id),
            )
        systems[system.id].packs.append(
            ReferenceLibraryPack(id=pack_id, name=pack_name)
        )
    return ReferenceLibraryResponse(systems=list(systems.values()))


@router.get(
    "/reference/{entry_id}",
    response_model=ReferenceEntryResponse,
    tags=["content-packs"],
)
async def get_reference_entry(
    entry_id: uuid.UUID,
    campaign_id: uuid.UUID | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ReferenceEntryResponse:
    """One full record, if the caller may see it.

    404 rather than 403 for a record the caller may not see: a GM-only record
    should not be discoverable by the difference between two status codes.
    """
    if campaign_id is not None:
        await _require_membership(db, campaign_id, current_user)
    entry = await search_service.get_entry(
        db, entry_id, user=current_user, campaign_id=campaign_id
    )
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that reference entry. Check the link and try again.",
        )
    return ReferenceEntryResponse(**entry)


class MakeOursRequest(BaseModel):
    campaign_id: uuid.UUID
    title: str = Field(min_length=1, max_length=300)


class MakeOursResponse(BaseModel):
    lore_entry_id: uuid.UUID


@router.post(
    "/reference/{entry_id}/make-ours",
    response_model=MakeOursResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["content-packs"],
)
async def make_reference_entry_ours(
    entry_id: uuid.UUID,
    body: MakeOursRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> MakeOursResponse:
    """ "Make it ours" (IS-068, IS-123): a new campaign page that starts from
    a rules-pack entry ("Marsh viper") and keeps a link back
    (``source_reference_entry_id``), so the page can say "Based on Marsh
    viper" and needs no new endpoint of its own to read the source again —
    ``GET /reference/{id}`` already does. GM only, since it writes a page.
    """
    await _require_gm_of(db, body.campaign_id, current_user)

    entry = await search_service.get_entry(
        db, entry_id, user=current_user, campaign_id=body.campaign_id
    )
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that reference entry. Check the link and try again.",
        )

    title = body.title.strip()
    if not title:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Give the page a name."
        )

    from app.reference import make_ours
    from app.services import lore_service
    from app.services.audience_service import AUDIENCE_GM, Audience

    # D166: a page made from a Prep-adjacent tool starts at GMs only, the
    # same default quick-added quests use — a GM decides when the players
    # meet "their own" version of a rules-pack creature or item.
    lore_entry = await lore_service.create_lore_entry_draft(
        db,
        campaign_id=body.campaign_id,
        creator_id=current_user.id,
        entry_type=make_ours.page_type(entry["kind"]),
        title=title,
        body=make_ours.page_body(entry),
        linked_session_id=None,
        audience=Audience(AUDIENCE_GM),
    )
    lore_entry.summary = entry["summary"] or None
    lore_entry.source_reference_entry_id = entry_id
    await db.commit()
    return MakeOursResponse(lore_entry_id=lore_entry.id)


# ── Admin (instance scope, plus authority over every pack) ────────────────────


@router.get(
    "/admin/content-packs/starters",
    response_model=list[StarterResponse],
    tags=["content-packs"],
)
async def list_starters(
    _: User = Depends(require_admin),
) -> list[StarterResponse]:
    """Starter packs an admin may fetch, from this version's own release."""
    return [StarterResponse(**starter) for starter in starters()]


@router.post(
    "/admin/content-packs/starters/{starter_key}",
    response_model=ImportResponse,
    tags=["content-packs"],
)
async def import_starter(
    starter_key: str,
    request: Request,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ImportResponse | JSONResponse:
    """Fetch and import a starter pack. The affirmation is still required."""
    starter = next((s for s in starters() if s["key"] == starter_key), None)
    if starter is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"There's no starter pack named {starter_key!r}.",
        )
    payload = await _read_import_request(request)
    payload.url = starter["url"]
    payload.system_key = payload.system_key or starter["system_key"]
    return await _run_import(
        db,
        payload,
        scope="instance",
        campaign_id=None,
        user=current_user,
        default_visibility="members",
    )


@router.post(
    "/admin/content-packs",
    response_model=ImportResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["content-packs"],
)
async def import_instance_pack(
    request: Request,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ImportResponse | JSONResponse:
    """Import an instance-scope pack: visible to every campaign of its system."""
    payload = await _read_import_request(request)
    return await _run_import(
        db,
        payload,
        scope="instance",
        campaign_id=None,
        user=current_user,
        default_visibility="members",
    )


# ── Admin browsing of one pack (#1241, D307) ──────────────────────────────────


async def _pack_system_key(db: AsyncSession, pack: ContentPack) -> str:
    system = await db.get(GameSystem, pack.system_id)
    return system.key if system is not None else ""


@router.get(
    "/admin/content-packs/{pack_id}/browse/kinds",
    response_model=ReferenceKindsResponse,
    tags=["content-packs"],
)
async def admin_browse_kinds(
    pack_id: uuid.UUID,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ReferenceKindsResponse:
    """The kinds in one pack, with counts: any status, GM-only records included."""
    pack = await _get_pack_or_404(db, pack_id)
    system_key = await _pack_system_key(db, pack)
    counts = await search_service.kind_counts(
        db, system_key=system_key, admin_pack_id=pack.id
    )
    counts.sort(key=lambda row: reference_browse.kind_sort_key(row[0]))
    return ReferenceKindsResponse(
        kinds=[
            ReferenceKindCount(
                kind=kind,
                label=reference_browse.kind_label(system_key, kind),
                count=n,
                gm_only=gm,
            )
            for kind, n, gm in counts
            if n > 0
        ],
        packs=[ReferencePackOption(id=pack.id, name=pack.name, scope=pack.scope)],
        gm_only_total=sum(gm for _k, _n, gm in counts),
    )


@router.get(
    "/admin/content-packs/{pack_id}/browse/filters",
    response_model=ReferenceFiltersResponse,
    tags=["content-packs"],
)
async def admin_browse_filters(
    request: Request,
    pack_id: uuid.UUID,
    kind: str = Query(max_length=40),
    q: str | None = Query(default=None, max_length=200),
    level_min: float | None = Query(default=None),
    level_max: float | None = Query(default=None),
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ReferenceFiltersResponse:
    """The filters of one kind in one pack, as ``/reference/filters`` (#1242)."""
    pack = await _get_pack_or_404(db, pack_id)
    system_key = await _pack_system_key(db, pack)
    selection = _selection(request, system_key, kind, None)
    body = await facet_service.filters_response(
        db,
        system_key=system_key,
        kind=kind,
        selection=selection,
        q=q,
        level_min=level_min,
        level_max=level_max,
        user=current_user,
        admin_pack_id=pack.id,
    )
    return ReferenceFiltersResponse(**body)


@router.get(
    "/admin/content-packs/{pack_id}/browse/page",
    response_model=ReferencePageResponse,
    tags=["content-packs"],
)
async def admin_browse_page(
    request: Request,
    pack_id: uuid.UUID,
    q: str | None = Query(default=None, max_length=200),
    kind: str | None = Query(default=None, max_length=40),
    level_min: float | None = Query(default=None),
    level_max: float | None = Query(default=None),
    sort: str | None = Query(default=None, max_length=40),
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=50, ge=1, le=100),
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ReferencePageResponse:
    """One numbered page of one pack, as ``/reference/page`` pages."""
    pack = await _get_pack_or_404(db, pack_id)
    system_key = await _pack_system_key(db, pack)
    selection = _selection(request, system_key, kind, sort)
    return await _build_reference_page(
        db,
        system_key=system_key,
        selection=selection,
        q=q,
        kind=kind,
        level_min=level_min,
        level_max=level_max,
        user=current_user,
        page=page,
        per_page=per_page,
        admin_pack_id=pack.id,
    )


@router.get(
    "/admin/content-packs/{pack_id}/browse/{entry_id}",
    response_model=ReferenceEntryResponse,
    tags=["content-packs"],
)
async def admin_browse_entry(
    pack_id: uuid.UUID,
    entry_id: uuid.UUID,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ReferenceEntryResponse:
    """One full record of one pack, whatever the pack's status."""
    pack = await _get_pack_or_404(db, pack_id)
    entry = await search_service.get_entry(
        db, entry_id, user=current_user, admin_pack_id=pack.id
    )
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that reference entry. Check the link and try again.",
        )
    return ReferenceEntryResponse(**entry)


@router.get(
    "/admin/content-packs/{pack_id}",
    response_model=ContentPackResponse,
    tags=["content-packs"],
)
async def get_pack_admin(
    pack_id: uuid.UUID,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ContentPackResponse:
    """One pack of any scope, including its ``status`` while it is importing."""
    return await _pack_response(db, await _get_pack_or_404(db, pack_id))


@router.delete(
    "/admin/content-packs/{pack_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["content-packs"],
)
async def remove_pack_admin(
    pack_id: uuid.UUID,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Remove a pack of any scope, and every record in it."""
    await _remove(db, await _get_pack_or_404(db, pack_id, lock=True), user=current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/admin/content-packs/{pack_id}/disable",
    response_model=ContentPackResponse,
    tags=["content-packs"],
)
async def disable_pack_admin(
    pack_id: uuid.UUID,
    body: DisableRequest,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ContentPackResponse:
    """Take a pack out of every search result without deleting it."""
    pack = await _disable(
        db,
        await _get_pack_or_404(db, pack_id, lock=True),
        reason=(body.reason or "").strip(),
        user=current_user,
    )
    return await _pack_response(db, pack)


@router.post(
    "/admin/content-packs/{pack_id}/enable",
    response_model=ContentPackResponse,
    tags=["content-packs"],
)
async def enable_pack_admin(
    pack_id: uuid.UUID,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ContentPackResponse:
    """Put a disabled pack back into search results."""
    pack = await _get_pack_or_404(db, pack_id, lock=True)
    pack = await _enable(db, pack, user=current_user)
    return await _pack_response(db, pack)


@router.get("/admin/content-packs/{pack_id}/export", tags=["content-packs"])
async def export_pack_admin(
    pack_id: uuid.UUID,
    current_user: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Export a pack as a native ``.qbpack``. Non-redistributable records are
    withheld and listed in the manifest."""
    return await _export(db, await _get_pack_or_404(db, pack_id), user=current_user)


# ── GM (campaign scope) ───────────────────────────────────────────────────────


def _refuse_if_blocked(pack: ContentPack, user: User) -> None:
    if pack_state.is_blocked_for(pack, user):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "An administrator turned this pack off. Ask them to turn it back "
                "on before you export or remove it."
            ),
        )


async def _campaign_pack_or_404(
    db: AsyncSession, campaign_id: uuid.UUID, pack_id: uuid.UUID, *, lock: bool = False
) -> ContentPack:
    if lock:
        pack = await pack_state.locked(db, pack_id)
    else:
        pack = await db.get(ContentPack, pack_id)
    if pack is None or pack.scope != "campaign" or pack.campaign_id != campaign_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This campaign has no such content pack.",
        )
    return pack


@router.post(
    "/campaigns/{campaign_id}/content-packs",
    response_model=ImportResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["content-packs"],
)
async def import_campaign_pack(
    campaign_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ImportResponse | JSONResponse:
    """Import a pack visible only in this campaign. GM-only by default."""
    payload = await _read_import_request(request)
    return await _run_import(
        db,
        payload,
        scope="campaign",
        campaign_id=campaign_id,
        user=current_user,
        default_visibility="gm",
    )


@router.get(
    "/campaigns/{campaign_id}/content-packs/{pack_id}",
    response_model=ContentPackResponse,
    tags=["content-packs"],
)
async def get_campaign_pack(
    campaign_id: uuid.UUID,
    pack_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ContentPackResponse:
    """One of this campaign's packs, including ``status`` while it imports."""
    pack = await _campaign_pack_or_404(db, campaign_id, pack_id)
    return await _pack_response(db, pack)


@router.delete(
    "/campaigns/{campaign_id}/content-packs/{pack_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["content-packs"],
)
async def remove_campaign_pack(
    campaign_id: uuid.UUID,
    pack_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Remove one of this campaign's packs, and every record in it."""
    pack = await _campaign_pack_or_404(db, campaign_id, pack_id, lock=True)
    _refuse_if_blocked(pack, current_user)
    await _remove(db, pack, user=current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/campaigns/{campaign_id}/content-packs/{pack_id}/export",
    tags=["content-packs"],
)
async def export_campaign_pack(
    campaign_id: uuid.UUID,
    pack_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Export one of this campaign's packs as a native ``.qbpack``."""
    pack = await _campaign_pack_or_404(db, campaign_id, pack_id)
    _refuse_if_blocked(pack, current_user)
    return await _export(db, pack, user=current_user)
