"""The Foundry connection's HTTP and WebSocket surface (#5, #6).

Mounted at ``/api``. The campaign routes are Wayside Table's own pages; the
``/foundry/...`` routes are Foundry's: the module's manifest and zip are public
(a Foundry server downloads them with no cookie), a page's picture is served to
whoever holds its signed link, and the socket authenticates by token, not by
cookie. Contract: ``docs/design/foundry-connection.md``.
"""

import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Literal

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    WebSocket,
    status,
)
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import (
    _reject_if_trashed,
    get_current_user,
    get_session_for_gm,
    is_campaign_owner,
    require_campaign_member,
    require_gm,
    require_owner,
)
from app.database import get_db
from app.limiter import limiter
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.campaign_character import CampaignCharacter
from app.models.foundry import FoundryToken, FoundryWorld
from app.models.lore_entry import LoreEntry
from app.models.scene import Scene
from app.models.session import Session
from app.models.user import User
from app.services.sheet_service import SheetChanged
from app.services import (
    foundry_clock,
    foundry_images,
    foundry_ledger,
    foundry_link,
    foundry_members,
    foundry_push,
    foundry_scenes,
    foundry_sheets,
    image_service,
)

logger = logging.getLogger(__name__)

router = APIRouter()


# ── Campaign routes ──────────────────────────────────────────────────────────


@router.get("/campaigns/{campaign_id}/foundry")
async def get_foundry_status(
    campaign_id: uuid.UUID,
    user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    campaign = await db.get(Campaign, campaign_id)
    return await foundry_link.build_status(
        db,
        foundry_link.redis_client(),
        campaign_id,
        can_unpair=is_campaign_owner(campaign, user),
    )


@router.post(
    "/campaigns/{campaign_id}/foundry/pairing-code",
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("10/minute")
async def create_pairing_code(
    request: Request,
    campaign_id: uuid.UUID,
    user: User = Depends(require_gm),
) -> dict:
    try:
        code, expires = await foundry_link.create_pairing_code(
            foundry_link.redis_client(), campaign_id, user.id
        )
    except (RedisError, RuntimeError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Wayside Table couldn't make a pairing code. Try again in a minute.",
        )
    return {"code": code, "expires_at": expires.isoformat()}


@router.delete(
    "/campaigns/{campaign_id}/foundry/gms/{token_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_foundry_gm(
    campaign_id: uuid.UUID,
    token_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """The campaign's owner, or the Wayside Table user whose code paired this GM."""
    await _reject_if_trashed(db, campaign_id)
    campaign = await db.get(Campaign, campaign_id)
    owner = is_campaign_owner(campaign, user)
    if not owner:
        is_gm = (
            await db.execute(
                select(CampaignMember).where(
                    CampaignMember.campaign_id == campaign_id,
                    CampaignMember.user_id == user.id,
                    CampaignMember.role == MemberRole.gm,
                )
            )
        ).scalar_one_or_none() is not None
        if not is_gm:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only a GM of this campaign can do this.",
            )

    token = (
        await db.execute(
            select(FoundryToken).where(
                FoundryToken.id == token_id,
                FoundryToken.campaign_id == campaign_id,
                FoundryToken.revoked_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if token is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="That GM isn't paired."
        )
    if not owner and token.paired_by_user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the campaign's owner, or the person who paired this GM, can remove them.",
        )
    await foundry_link.revoke_token(db, token)
    await db.commit()
    await foundry_push.end_holder(foundry_link.redis_client(), campaign_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/campaigns/{campaign_id}/foundry", status_code=status.HTTP_204_NO_CONTENT
)
async def unpair_foundry_world(
    campaign_id: uuid.UUID,
    _owner: User = Depends(require_owner),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    await foundry_link.unpair_world(db, campaign_id)
    await db.commit()
    await foundry_push.end_holder(foundry_link.redis_client(), campaign_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── Sending things to the world (docs/design/foundry-push.md) ───────────────

SourceType = Literal["generation_result", "lore_entry", "reference_entry"]


class PushRequest(BaseModel):
    source_type: SourceType
    source_id: uuid.UUID
    source_index: int = Field(default=0, ge=0, le=1000)
    #: Send even though nothing changed since the last send (the actor may have
    #: been deleted in Foundry). Optional; the button's "Send again".
    force: bool = False
    #: ``active_scene`` (D384, #152) also puts a hidden token on the GM's open
    #: map; only while a session is being played and the world is open.
    target: Literal["directory", "active_scene"] = "directory"


@router.post("/campaigns/{campaign_id}/foundry/push", status_code=202)
@limiter.limit("30/minute")
async def push_to_foundry(
    request: Request,
    response: Response,
    campaign_id: uuid.UUID,
    body: PushRequest,
    user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    try:
        result = await foundry_push.push_source(
            db,
            foundry_link.redis_client(),
            campaign_id,
            user,
            source_type=body.source_type,
            source_id=body.source_id,
            source_index=body.source_index,
            force=body.force,
            target=body.target,
        )
    except foundry_push.PushError as err:
        raise HTTPException(status_code=err.status_code, detail=err.detail)
    if not result.created:
        response.status_code = status.HTTP_200_OK
    out: dict = {
        "command": (
            foundry_push.command_out(result.command, brief=True)
            if result.command is not None
            else None
        ),
        "delivery": result.delivery,
    }
    if result.warning:
        out["warning"] = result.warning
    return out


@router.get("/campaigns/{campaign_id}/foundry/commands")
async def list_foundry_commands(
    campaign_id: uuid.UUID,
    which: Literal["waiting", "recent"] = Query("waiting", alias="status"),
    _gm: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    rows = await foundry_push.list_commands(db, campaign_id, which)
    return {"commands": [foundry_push.command_out(c) for c in rows]}


@router.delete(
    "/campaigns/{campaign_id}/foundry/commands/{command_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def cancel_foundry_command(
    campaign_id: uuid.UUID,
    command_id: uuid.UUID,
    _gm: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    try:
        await foundry_push.cancel_command(
            db, campaign_id, command_id, datetime.now(timezone.utc)
        )
    except foundry_push.PushError as err:
        raise HTTPException(status_code=err.status_code, detail=err.detail)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/campaigns/{campaign_id}/foundry/push-status")
async def foundry_push_status(
    campaign_id: uuid.UUID,
    source_type: SourceType,
    source_id: uuid.UUID,
    source_index: int = Query(0, ge=0, le=1000),
    _gm: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    return await foundry_push.push_status(
        db, campaign_id, source_type, source_id, source_index
    )


# ── The world's characters (docs/design/foundry-members.md) ─────────────────


@router.get("/campaigns/{campaign_id}/foundry/actors")
async def list_foundry_actors(
    campaign_id: uuid.UUID,
    _gm: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    ready = await foundry_push.readiness(db, campaign_id)
    return await foundry_members.actors_view(
        db, foundry_link.redis_client(), campaign_id, ready
    )


@router.post("/campaigns/{campaign_id}/foundry/actors/refresh", status_code=202)
@limiter.limit("20/minute")
async def refresh_foundry_actors(
    request: Request,
    campaign_id: uuid.UUID,
    _gm: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    ready = await foundry_push.readiness(db, campaign_id)
    if (
        ready.world is None
        or ready.mismatch
        or not foundry_members.fields_for(ready.adapter)
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=foundry_members.MSG_UNSUPPORTED
        )
    redis = foundry_link.redis_client()
    if not await foundry_push.holder_connected(redis, campaign_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=foundry_members.MSG_NOT_OPEN
        )
    try:
        await foundry_members.ask_for_actors(redis, campaign_id)
    except RedisError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Wayside Table couldn't reach the Foundry world. Try again in a minute.",
        )
    return {"detail": foundry_members.MSG_ASKED}


class CharacterFoundryLink(BaseModel):
    document_id: str | None = Field(default=None, min_length=1, max_length=64)


@router.put("/campaigns/{campaign_id}/characters/{character_id}/foundry")
async def set_character_foundry_link(
    campaign_id: uuid.UUID,
    character_id: uuid.UUID,
    body: CharacterFoundryLink,
    _gm: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    try:
        unlinked = await foundry_members.set_link(
            db, campaign_id, character_id, body.document_id
        )
    except foundry_members.MemberError as err:
        raise HTTPException(status_code=err.status_code, detail=err.detail)
    await db.commit()
    links = await foundry_members.load_member_links(db, campaign_id)
    character = await db.get(CampaignCharacter, character_id)
    return {
        "foundry": links.for_character(character) if character is not None else None,
        "unlinked_character_id": str(unlinked) if unlinked else None,
    }


class FoundryUserLink(BaseModel):
    member_id: uuid.UUID | None = None


@router.put("/campaigns/{campaign_id}/foundry/users/{foundry_user_id}")
async def set_foundry_user_link(
    campaign_id: uuid.UUID,
    foundry_user_id: str,
    body: FoundryUserLink,
    _gm: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Say which member a Foundry user is, or (``member_id`` null) that no one
    is (D368). A member the GM names wins over the automatic link and survives
    a refresh; unlinking hands the user back to automatic matching."""
    if not foundry_members.USER_ID_RE.match(foundry_user_id):
        raise HTTPException(status_code=422, detail="That isn't a Foundry user ID.")
    try:
        await foundry_members.set_user_link(
            db, campaign_id, foundry_user_id, body.member_id
        )
    except foundry_members.MemberError as err:
        raise HTTPException(status_code=err.status_code, detail=err.detail)
    await db.commit()
    users = await foundry_members.users_view(db, campaign_id)
    return {"user": next((u for u in users if u["user_id"] == foundry_user_id), None)}


# ── Character sheets (docs/design/foundry-sheets.md) ────────────────────────


def _sheet_error(err: foundry_sheets.SheetFoundryError) -> HTTPException:
    return HTTPException(status_code=err.status_code, detail=err.detail)


class SheetSend(BaseModel):
    force: bool = False


class SheetChoice(BaseModel):
    choice: Literal["quest_board", "foundry"]
    confirm: bool = False
    expected_version: int | None = Field(default=None, ge=1)


class SheetUpdate(BaseModel):
    confirm: bool = False
    expected_version: int | None = Field(default=None, ge=1)
    expected_hash: str | None = Field(default=None, min_length=1, max_length=100)


@router.get("/campaigns/{campaign_id}/characters/{character_id}/foundry/sheet")
async def get_character_foundry_sheet(
    campaign_id: uuid.UUID,
    character_id: uuid.UUID,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    try:
        return await foundry_sheets.state(
            db, foundry_link.redis_client(), campaign_id, character_id, user
        )
    except foundry_sheets.SheetFoundryError as err:
        raise _sheet_error(err)


@router.get("/campaigns/{campaign_id}/lore/{entry_id}/foundry-sheet")
async def get_page_foundry_sheet(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    return await foundry_sheets.state_for_page(
        db, foundry_link.redis_client(), campaign_id, entry_id, user
    )


@router.post(
    "/campaigns/{campaign_id}/characters/{character_id}/foundry/send",
    status_code=202,
)
@limiter.limit("30/minute")
async def send_character_to_foundry(
    request: Request,
    response: Response,
    campaign_id: uuid.UUID,
    character_id: uuid.UUID,
    body: SheetSend,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    try:
        out = await foundry_sheets.send(
            db,
            foundry_link.redis_client(),
            campaign_id,
            character_id,
            user,
            force=body.force,
        )
    except foundry_sheets.SheetFoundryError as err:
        raise _sheet_error(err)
    if not out["created"]:
        response.status_code = status.HTTP_200_OK
    command = out["command"]
    return {
        "command": (
            foundry_push.command_out(command, brief=True)
            if command is not None
            else None
        ),
        "delivery": out["delivery"],
    }


@router.post("/campaigns/{campaign_id}/characters/{character_id}/foundry/choose")
@limiter.limit("30/minute")
async def choose_character_foundry(
    request: Request,
    campaign_id: uuid.UUID,
    character_id: uuid.UUID,
    body: SheetChoice,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    try:
        return await foundry_sheets.choose(
            db,
            foundry_link.redis_client(),
            campaign_id,
            character_id,
            user,
            choice=body.choice,
            confirm=body.confirm,
            expected_version=body.expected_version,
        )
    except foundry_sheets.SheetFoundryError as err:
        raise _sheet_error(err)
    except SheetChanged as err:
        raise HTTPException(status_code=409, detail=err.detail)


@router.get("/campaigns/{campaign_id}/characters/{character_id}/foundry/diff")
async def character_foundry_diff(
    campaign_id: uuid.UUID,
    character_id: uuid.UUID,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    try:
        return await foundry_sheets.diff(db, campaign_id, character_id, user)
    except foundry_sheets.SheetFoundryError as err:
        raise _sheet_error(err)


@router.post("/campaigns/{campaign_id}/characters/{character_id}/foundry/update")
@limiter.limit("30/minute")
async def update_character_from_foundry(
    request: Request,
    campaign_id: uuid.UUID,
    character_id: uuid.UUID,
    body: SheetUpdate,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    try:
        return await foundry_sheets.update_from_foundry(
            db,
            campaign_id,
            character_id,
            user,
            expected_version=body.expected_version,
            expected_hash=body.expected_hash,
            confirm=body.confirm,
        )
    except foundry_sheets.SheetFoundryError as err:
        raise _sheet_error(err)
    except SheetChanged as err:
        raise HTTPException(status_code=409, detail=err.detail)


# ── The module, served per server (D334) ─────────────────────────────────────


@router.get("/foundry/module.json")
async def foundry_manifest() -> Response:
    return Response(
        content=json.dumps(foundry_link.build_manifest(), indent=2),
        media_type="application/json",
    )


@router.get("/foundry/quest-board.zip")
async def foundry_zip() -> Response:
    return Response(
        content=foundry_link.build_module_zip(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="quest-board.zip"'},
    )


# ── A page's picture, for Foundry (#150, D363) ───────────────────────────────

#: One body for every reason a picture is not served, so a caller cannot tell a
#: wrong token from a binned page or an unpaired campaign.
_NO_PICTURE = "Wayside Table can't find that picture."


def _no_picture() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_NO_PICTURE)


@router.get("/foundry/img/{name}", response_model=None)
@limiter.limit("120/minute")
async def foundry_picture(
    request: Request,
    name: str,
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """One wiki page's stored picture, to a Foundry world that was sent its
    link (``{token}.{ext}``). No sign-in: the token is the credential, and it serves that one
    page's picture and nothing else.

    The token is checked first (length, alphabet, one HMAC) and the database
    is not touched until it passes. A campaign with no paired world serves
    nothing, and a link carries its pairing's tag, so unpairing revokes every
    link for good, whatever is paired next (#1775). The file is found from
    the two ids in the token and never from a path; a GM-typed outside address
    is never served (Foundry loads those itself)."""
    split = foundry_images.split_name(name)
    if split is None:
        raise _no_picture()
    token, ext = split
    ids = foundry_images.parse(token, ext)
    if ids is None:
        raise _no_picture()
    campaign_id, entry_id, version = ids

    found = await db.execute(
        select(LoreEntry.image_url, FoundryWorld.picture_tag)
        .join(Campaign, Campaign.id == LoreEntry.campaign_id)
        .join(FoundryWorld, FoundryWorld.campaign_id == Campaign.id)
        .where(
            LoreEntry.id == entry_id,
            LoreEntry.campaign_id == campaign_id,
            LoreEntry.deleted_at.is_(None),
            Campaign.deleted_at.is_(None),
        )
    )
    image_url, tag = found.one_or_none() or (None, None)
    # The page's picture *now*: a file left on disk after the GM removed it or
    # set an outside address, or an old version's link, is not served.
    if not foundry_images.is_stored_picture(
        image_url, campaign_id, entry_id
    ) or version != foundry_images.link_version(image_url, tag):
        raise _no_picture()

    path = image_service.get_entry_image_path(campaign_id, entry_id)
    if path is None:
        raise _no_picture()
    try:
        with path.open("rb") as handle:
            media_type = image_service.allowed_image_type(handle.read(4096))
    except (OSError, image_service.ImageError):
        raise _no_picture()
    # The link's extension must be the file's real type.
    if foundry_images.media_type_for(ext) != media_type:
        raise _no_picture()
    return FileResponse(
        path,
        media_type=media_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=300",
            "Access-Control-Allow-Origin": "*",
            "Content-Disposition": "inline",
        },
    )


# ── The socket ───────────────────────────────────────────────────────────────


@router.websocket("/foundry/ws")
async def foundry_socket(websocket: WebSocket) -> None:
    """Any Origin is accepted and recorded; the token is the authentication."""
    await websocket.accept()
    logger.info(
        "Foundry socket opened (origin=%s)", websocket.headers.get("origin", "none")
    )
    session = foundry_link.FoundrySession(
        websocket,
        session_factory=websocket.app.state.foundry_session_factory,
        redis=foundry_link.redis_client(),
        origin=websocket.headers.get("origin"),
    )
    await session.run()


# ── A scene and its Foundry map (#689, D383, D386) ──────────────────────────


@router.get("/campaigns/{campaign_id}/foundry/maps")
async def list_foundry_maps(
    campaign_id: uuid.UUID,
    _gm: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """The connected world's maps for the chooser. ``connected`` is false (and
    the list empty) when no world is open: the page then shows nothing of maps."""
    return await foundry_scenes.maps_view(db, foundry_link.redis_client(), campaign_id)


@router.get("/sessions/{session_id}/foundry/scene-offer")
async def get_foundry_scene_offer(
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """The scene Foundry just showed the players, if it is paired with one of
    this campaign's scenes. The GM's table offers it; nothing switches itself."""
    return {
        "offer": await foundry_scenes.offer(
            db,
            foundry_link.redis_client(),
            session.campaign_id,
            datetime.now(timezone.utc),
        )
    }


class ViewScene(BaseModel):
    scene_id: uuid.UUID


@router.post("/sessions/{session_id}/foundry/view-scene")
@limiter.limit("120/minute")
async def view_foundry_scene(
    request: Request,
    body: ViewScene,
    session: Session = Depends(get_session_for_gm),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """The table opened a scene: show its paired map to the GM in Foundry, and
    to nobody else. ``queued`` is false, with no error, for a scene that is not
    paired or while no world is open."""
    scene = await db.get(Scene, body.scene_id)
    if (
        scene is None
        or scene.campaign_id != session.campaign_id
        or scene.deleted_at is not None
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that scene. Check the link and try again.",
        )
    try:
        queued = await foundry_scenes.queue_view(
            db, foundry_link.redis_client(), session.campaign_id, scene, user.id
        )
    except RedisError:
        queued = False
    return {"queued": queued}


# ── Foundry's clock and a finished session (#1382, D388) ────────────────────


@router.post("/sessions/{session_id}/foundry/span/dismiss", status_code=204)
async def dismiss_foundry_span(
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """A GM's "Keep": Foundry's suggested span is not offered again for this
    session. The session's own dates are untouched."""
    await foundry_clock.dismiss_span(db, session)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── The party ledger and Foundry (#1464, D373, D374) ─────────────────────────


class SuggestionAccept(BaseModel):
    # "remove" or "pool" for an item Foundry no longer has; empty is the
    # suggestion's own (add, move, remove).
    action: Literal["add", "remove", "pool", "move"] | None = None


def _ledger_error(err: foundry_ledger.LedgerSyncError) -> HTTPException:
    return HTTPException(status_code=err.status, detail=err.detail)


async def _page_character(
    db: AsyncSession, campaign_id: uuid.UUID, entry_id: uuid.UUID
) -> CampaignCharacter | None:
    return await db.scalar(
        select(CampaignCharacter).where(
            CampaignCharacter.campaign_id == campaign_id,
            CampaignCharacter.lore_entry_id == entry_id,
        )
    )


@router.get("/campaigns/{campaign_id}/foundry/suggestions")
async def list_foundry_suggestions(
    campaign_id: uuid.UUID,
    _gm: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[dict]:
    """What Foundry shows that the party ledger doesn't, for the GM to decide."""
    return await foundry_ledger.pending(db, campaign_id)


@router.get("/campaigns/{campaign_id}/lore/{entry_id}/foundry-suggestions")
async def list_page_foundry_suggestions(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    _gm: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """One character's suggestions, on their sheet (GM only), and why the last
    change to their Foundry coins or items didn't go, if it didn't."""
    character = await _page_character(db, campaign_id, entry_id)
    if character is None:
        return {"suggestions": [], "problem": None}
    return {
        "suggestions": await foundry_ledger.pending(db, campaign_id, character.id),
        "problem": await foundry_ledger.problem_for(db, campaign_id, character.id),
    }


@router.post("/campaigns/{campaign_id}/foundry/suggestions/{suggestion_id}/accept")
@limiter.limit("60/minute")
async def accept_foundry_suggestion(
    request: Request,
    campaign_id: uuid.UUID,
    suggestion_id: uuid.UUID,
    body: SuggestionAccept,
    user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    try:
        return await foundry_ledger.accept(
            db, campaign_id, suggestion_id, user, body.action
        )
    except foundry_ledger.LedgerSyncError as err:
        raise _ledger_error(err)


@router.post("/campaigns/{campaign_id}/foundry/suggestions/{suggestion_id}/dismiss")
@limiter.limit("60/minute")
async def dismiss_foundry_suggestion(
    request: Request,
    campaign_id: uuid.UUID,
    suggestion_id: uuid.UUID,
    user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    try:
        return await foundry_ledger.dismiss(db, campaign_id, suggestion_id, user)
    except foundry_ledger.LedgerSyncError as err:
        raise _ledger_error(err)


@router.get("/campaigns/{campaign_id}/lore/{entry_id}/ledger-items")
async def list_page_ledger_items(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[dict]:
    """The party ledger's lines a character holds, for their sheet. Read from
    the ledger each time (edited there, never on the sheet)."""
    character = await _page_character(db, campaign_id, entry_id)
    if character is None:
        return []
    return await foundry_ledger.held_views(db, campaign_id, character.id, user)
