"""A wiki page's picture, files and handouts.

Part of what was one file, ``campaigns.py`` (#1669). Mounted under
``/api/campaigns`` with the others.
"""

from datetime import datetime, timezone
import uuid

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select as sel
from sqlalchemy.ext.asyncio import AsyncSession

from app.addons import policy
from app.auth.dependencies import require_campaign_member, require_gm
from app.auth.limits import FETCHES, UPLOADS
from app.database import get_db
from app.models.campaign import Campaign
from app.models.lore_entry import LoreAttachment, LoreEntry
from app.models.notification import NotificationKind
from app.models.session import Session
from app.models.shelf_reveal import ShelfReveal
from app.models.user import User
from app.routers.lore_common import _page_reader, _readable_entry, _refuse_edit
from app.services import (
    files_service,
    handout_service,
    image_service,
    lore_service,
    media_limits,
    notification_service,
    picture_import,
    wiki_audience,
    wiki_edit,
)
from app.services.audience_service import (
    AudienceError,
    AudienceIn,
    Roster,
    from_wire,
    load_roster,
    to_wire,
)


router = APIRouter()


async def _picture_page(
    db: AsyncSession, campaign_id: uuid.UUID, entry_id: uuid.UUID, user: User
):
    """The page whose picture *user* may upload or remove (D234, W16):
    anyone who may edit it directly under the campaign's Who may edit
    (``wiki_edit``). A save that would only be a suggestion can't carry a
    picture, so under "suggest" a player gets none — D233's rule."""
    reader = await _page_reader(db, campaign_id, user.id)
    entry = await _readable_entry(db, campaign_id, entry_id, reader)
    right = None if entry.proposed_by_bot and not reader.is_gm else reader.right(entry)
    if right != wiki_edit.EDIT:
        raise _refuse_edit(reader)
    return entry


@router.post(
    "/{campaign_id}/lore/{entry_id}/image",
    status_code=status.HTTP_200_OK,
    dependencies=[UPLOADS],
)
async def upload_lore_image(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    file: UploadFile = File(...),
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Upload an image file for a lore entry: anyone who may edit the page
    directly (D234).

    Validates MIME type via file header, re-encodes through Pillow to strip
    EXIF and neutralise polyglot files, then saves to the media volume.
    Returns the authorised route's URL stored on the entry.
    """
    from app.services import image_service
    from app.services.image_service import ImageError, save_uploaded_image

    entry = await _picture_page(db, campaign_id, entry_id, current_user)
    await media_limits.require_may_add(db, campaign_id, current_user.id)

    from app.config import settings

    try:
        data = await files_service.read_upload(
            file, settings.media_max_upload_bytes, "Image"
        )
        await policy.require_for(
            db, "file.store", campaign_id, actor_id=current_user.id, size=len(data)
        )
        # Off the event loop: the decode blocks and waits on a lock (#1078).
        image_url = await image_service.run_off_loop(
            save_uploaded_image, data, campaign_id, entry_id
        )
    except (ImageError, files_service.AttachmentError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )

    entry.image_url = image_url
    _note_page_picture(entry, current_user.id)
    await db.commit()
    return {"image_url": image_url}


@router.get("/{campaign_id}/lore/{entry_id}/image", response_model=None)
async def download_lore_image(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """A page's picture (#894), for a reader who may read the page, the way
    its attachments are served (W7): ``X-Accel-Redirect`` to nginx's
    ``internal`` location, decided on every request. A page the reader
    can't see is the same 404 as one with no picture. A picture stored
    publicly before #894 is served from where it is until the daily sweep
    moves it (a GET never writes)."""
    reader = await _page_reader(db, campaign_id, current_user.id)
    try:
        entry = await _readable_entry(
            db, campaign_id, entry_id, reader, via_reveal=True
        )
    except HTTPException:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    relative = image_service.private_image_relative(campaign_id, entry_id)
    if relative is not None:
        resp: Response = Response(status_code=status.HTTP_200_OK)
        resp.headers["X-Accel-Redirect"] = files_service.internal_redirect_path(
            relative
        )
    else:
        # Not swept into the private store yet: serve it where it is. This is
        # a read; the daily sweep does the move (#1206).
        legacy = image_service.legacy_image_path(campaign_id, entry_id)
        if legacy is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Wayside Table can't find that. Check the link and try again.",
            )
        resp = FileResponse(legacy)
    narrower_than_table = entry.audience_kind != "table"
    resp.headers["Cache-Control"] = (
        "private, no-store" if narrower_than_table else "private, max-age=3600"
    )
    return resp


def _note_page_picture(
    entry: LoreEntry, user_id: uuid.UUID, source_url: str | None = None
) -> None:
    """Record who set a page's picture and when, and (for one brought in from
    a web address) where from and when it was fetched (#1181)."""
    now = datetime.now(timezone.utc)
    entry.image_added_by_id = user_id
    entry.image_added_at = now
    entry.image_source_url = source_url
    entry.image_fetched_at = now if source_url else None


class _ImageFromUrlRequest(BaseModel):
    url: str


@router.post(
    "/{campaign_id}/lore/{entry_id}/image/from-url",
    status_code=status.HTTP_200_OK,
    dependencies=[FETCHES],
)
async def import_lore_image_from_url(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    body: _ImageFromUrlRequest,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Fetch a remote image by URL and store it for a lore entry (GM only,
    in every edit mode: it makes the server fetch something — D234).

    Only https:// URLs are accepted. The resolved IP is checked against an
    SSRF blocklist (RFC 1918, loopback, link-local) both before and after
    the request to guard against DNS rebinding. The downloaded bytes go
    through the same Pillow re-encode pipeline as file uploads.
    Returns the authorised route's URL stored on the entry.
    """
    from app.services import image_service
    from app.services.image_service import ImageError, save_uploaded_image

    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that page. Check the link and try again.",
        )

    await media_limits.charge_fetch(campaign_id, current_user.id)
    try:
        data = await image_service.fetch_remote_image(body.url)
        await policy.require_for(
            db, "file.store", campaign_id, actor_id=current_user.id, size=len(data)
        )
        image_url = await image_service.run_off_loop(
            save_uploaded_image, data, campaign_id, entry_id
        )
    except ImageError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )

    entry.image_url = image_url
    _note_page_picture(entry, current_user.id, body.url.strip())
    await db.commit()
    return {"image_url": image_url}


@router.delete(
    "/{campaign_id}/lore/{entry_id}/image",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_lore_image(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Remove the stored image for a lore entry: anyone who may edit the page
    directly (D234)."""
    from app.services.image_service import delete_image

    entry = await _picture_page(db, campaign_id, entry_id, current_user)

    entry.image_url = None
    entry.image_source_url = None
    entry.image_fetched_at = None
    entry.image_added_by_id = None
    entry.image_added_at = None
    await db.commit()
    # Only now: a commit that fails must not have cost the page its picture.
    delete_image(campaign_id, entry_id)
    files_service.drop_small_copies(campaign_id, f"p-{entry_id}")


# ── Attachments and private files (lane 8 PR 5, #734, §3.8, W7) ────────────
#
# An attachment is a file on a page — a handout's PDF, or any other document.
# It is never served at a public URL: GET .../files/{attachment_id} answers
# with X-Accel-Redirect to nginx's `internal` location (nginx.conf), and only
# after this route has decided, on this request, that this caller may have
# it. See app.services.files_service and app.services.handout_service.


class AttachmentResponse(BaseModel):
    id: uuid.UUID
    lore_entry_id: uuid.UUID
    kind: str
    bytes: int
    pages: int | None
    created_at: datetime


def _attachment_response(a: LoreAttachment) -> AttachmentResponse:
    return AttachmentResponse(
        id=a.id,
        lore_entry_id=a.lore_entry_id,
        kind=a.kind,
        bytes=a.bytes,
        pages=a.pages,
        created_at=a.created_at,
    )


@router.post(
    "/{campaign_id}/lore/{entry_id}/attachments",
    response_model=AttachmentResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[UPLOADS],
)
async def upload_lore_attachment(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    file: UploadFile = File(...),
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> AttachmentResponse:
    """Attach a file (an image, a PDF or plain text) to a page: anyone who
    may edit it directly (the same rule as a page's picture, D234).

    A handout is a ``document`` page with an attachment — no new kind. PDFs
    are validated by magic bytes and their page count is read; nothing here
    executes anything inside the file.
    """
    from app.config import settings

    entry = await _picture_page(db, campaign_id, entry_id, current_user)
    await media_limits.require_may_add(db, campaign_id, current_user.id)
    try:
        data = await files_service.read_upload(file, settings.media_max_upload_bytes)
        attachment = await handout_service.add_attachment(
            db, entry, data, created_by=current_user.id
        )
    except files_service.AttachmentError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )
    await db.commit()
    return _attachment_response(attachment)


class PictureFromUrlRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2000)


class BroughtInPicture(AttachmentResponse):
    #: The stored address to write into the page's text instead of the outside
    #: one: ``/api/campaigns/{cid}/files/{id}``.
    url: str


@router.post(
    "/{campaign_id}/lore/{entry_id}/attachments/from-url",
    response_model=BroughtInPicture,
    status_code=status.HTTP_201_CREATED,
    dependencies=[FETCHES],
)
async def bring_picture_in_from_url(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    body: PictureFromUrlRequest,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> BroughtInPicture:
    """Bring a picture in from a web address (#1181): the server downloads it
    once and stores it as a picture attached to this page; the editor then
    writes ``url`` into the text in place of the outside address.

    Anyone who may edit the page directly may (the same rule as uploading a
    picture to it), and the campaign's "Who can add pictures and files" is
    asked as for any upload. A suggestion fetches nothing: this runs only when
    someone who may edit asks, so accepting a suggestion is where its outside
    pictures can be brought in (Wiki health lists them).

    The fetch is the page-picture fetcher: https, public addresses only, every
    redirect checked, size-capped, sniffed as JPEG, PNG, WebP or GIF (never
    SVG or HTML), re-encoded with metadata stripped. At most 30 a person and
    60 a campaign in ten minutes (429). The address and the time are kept on
    the file, for GMs and admins."""
    entry = await _picture_page(db, campaign_id, entry_id, current_user)
    await media_limits.require_may_add(db, campaign_id, current_user.id)
    try:
        attachment = await picture_import.fetch_and_attach(
            db, entry, body.url, current_user.id
        )
    except picture_import.BringInError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from None
    await db.commit()
    out = _attachment_response(attachment)
    return BroughtInPicture(
        **out.model_dump(), url=f"/api/campaigns/{campaign_id}/files/{attachment.id}"
    )


@router.get(
    "/{campaign_id}/lore/{entry_id}/attachments",
    response_model=list[AttachmentResponse],
)
async def list_lore_attachments(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[AttachmentResponse]:
    """A page's attachments — metadata only, never a download address: a
    file is fetched one at a time through ``GET .../files/{attachment_id}``,
    which checks the caller against the page's audience and any reveal."""
    reader = await _page_reader(db, campaign_id, current_user.id)
    await _readable_entry(db, campaign_id, entry_id, reader, via_reveal=True)
    attachments = await handout_service.list_attachments(db, entry_id)
    return [_attachment_response(a) for a in attachments]


@router.get("/{campaign_id}/files/{attachment_id}")
async def download_lore_attachment(
    campaign_id: uuid.UUID,
    attachment_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """The private files route (W7).

    Authorisation is decided here, on every request: the page's own audience,
    or — for a handout narrower than that — any of its **live** reveals. A
    revoked reveal stops granting access on the very next request. Answers
    with ``X-Accel-Redirect`` so nginx serves the bytes from its `internal`
    location (unreachable directly — see the nginx proof in this PR's
    description); the backend process itself never streams the file.
    """
    attachment = await db.get(LoreAttachment, attachment_id)
    if attachment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    entry = await lore_service.get_lore_entry(db, attachment.lore_entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )

    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(current_user.id)
    if not await handout_service.may_download(db, entry, viewer):
        # 404, not 403 — the same reasoning as a reference entry (D167):
        # confirming a file exists to someone outside its audience is itself
        # a leak.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )

    resp = Response(status_code=status.HTTP_200_OK)
    resp.headers["X-Accel-Redirect"] = files_service.internal_redirect_path(
        attachment.path
    )
    # nginx fills in Content-Type from the file's extension; this only says
    # how a client may cache what it gets.
    narrower_than_table = entry.audience_kind != "table"
    resp.headers["Cache-Control"] = (
        "private, no-store" if narrower_than_table else "private, max-age=3600"
    )
    return resp


# ── Reveals (lane 8 PR 5, #734, §3.8, W8) ───────────────────────────────────


class HandoutRevealCreate(BaseModel):
    audience: AudienceIn
    discord: bool = False
    piece_label: str | None = Field(default=None, max_length=200)
    session_id: uuid.UUID | None = None
    attachment_id: uuid.UUID | None = None


class HandoutRevealResponse(BaseModel):
    id: uuid.UUID
    lore_entry_id: uuid.UUID
    piece_label: str | None
    audience: dict
    session_id: uuid.UUID | None
    revealed_at: datetime


def _reveal_response(reveal: ShelfReveal, roster: Roster) -> HandoutRevealResponse:
    from app.services.audience_service import audience_of

    audience = audience_of(
        reveal.audience_kind,
        reveal.audience_user_id,
        reveal.audience_people,
        party_id=reveal.audience_party_id,
    )
    return HandoutRevealResponse(
        id=reveal.id,
        lore_entry_id=reveal.lore_entry_id,
        piece_label=reveal.piece_label,
        audience=to_wire(audience, roster),
        session_id=reveal.session_id,
        revealed_at=reveal.revealed_at,
    )


@router.post(
    "/{campaign_id}/lore/{entry_id}/reveals",
    response_model=HandoutRevealResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_handout_reveal(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    body: HandoutRevealCreate,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> HandoutRevealResponse:
    """Show a handout to *audience* (GM only). "Post it in the campaign's
    Discord channel" is checked by default in the drawing; here it is
    ``discord``, and a chosen audience is DMed instead of posted (6d:644)."""
    entry = await lore_service.get_lore_entry(db, entry_id, campaign_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    if body.session_id is not None:
        # The reveal is listed on that session's page for its audience, so it
        # has to be one of this campaign's sessions — never another's.
        shown_in = await db.get(Session, body.session_id)
        if shown_in is None or shown_in.campaign_id != campaign_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="That session isn't one of this campaign's.",
            )

    roster = await load_roster(db, campaign_id)
    try:
        audience = from_wire(body.audience, roster, writer_id=current_user.id)
    except AudienceError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail)

    campaign = await db.get(Campaign, campaign_id)
    try:
        await handout_service.check_can_show(
            db,
            campaign,
            entry,
            audience,
            discord=body.discord,
            attachment_id=body.attachment_id,
        )
    except handout_service.HandoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        )

    reveal = await handout_service.create_reveal(
        db,
        entry,
        audience,
        revealed_by=current_user.id,
        session_id=body.session_id,
        piece_label=body.piece_label,
    )

    # Committed before the bot hears of it: the bot reports the message id it
    # posted as back against this reveal (``POST /api/bot/reveals/{id}/message``
    # or ``.../dm-message``), which is how taking it back later knows what to
    # delete (D157, #896) — a report that beat the commit would 404 and be lost.
    await db.commit()

    if body.discord:
        try:
            await handout_service.dispatch_discord(
                db,
                campaign,
                entry,
                reveal,
                roster,
                attachment_id=body.attachment_id,
            )
        except handout_service.NotSent as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
            )

    # Last, so nobody is told of a handout that was taken back again.
    await notification_service.notify_campaign(
        db,
        kind=NotificationKind.handout_shown,
        campaign_id=campaign_id,
        subject_type="lore_entry",
        subject_id=entry.id,
        actor_id=current_user.id,
        recipients=roster.members_of(audience) - roster.gm_ids,
    )
    await db.commit()

    return _reveal_response(reveal, roster)


@router.get(
    "/{campaign_id}/lore/{entry_id}/reveals",
    response_model=list[HandoutRevealResponse],
)
async def list_handout_reveals(
    campaign_id: uuid.UUID,
    entry_id: uuid.UUID,
    _: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[HandoutRevealResponse]:
    """Who this handout has been shown to (GM only): the GM's own "who has
    this" list, per session and between."""
    if await lore_service.get_lore_entry(db, entry_id, campaign_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    roster = await load_roster(db, campaign_id)
    reveals = await handout_service.list_handout_reveals(db, entry_id)
    return [_reveal_response(r, roster) for r in reveals]


@router.post(
    "/{campaign_id}/reveals/{reveal_id}/revoke",
    response_model=HandoutRevealResponse,
)
async def revoke_handout_reveal(
    campaign_id: uuid.UUID,
    reveal_id: uuid.UUID,
    current_user: User = Depends(require_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> HandoutRevealResponse:
    """Take a handout reveal back down (the Undo, §2.10): "Bastian stops
    seeing it. Anything he wrote about it stays his."."""
    reveal = await handout_service.revoke_reveal(
        db, campaign_id, reveal_id, revoked_by=current_user.id
    )
    if reveal is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wayside Table can't find that. Check the link and try again.",
        )
    await db.commit()
    roster = await load_roster(db, campaign_id)
    return _reveal_response(reveal, roster)


# ── The handouts shown to me (#916, §3.8, IS-097) ──────────────────────────


class HandoutFileOut(BaseModel):
    id: uuid.UUID
    kind: str
    pages: int | None


class ShownHandout(BaseModel):
    reveal_id: uuid.UUID
    lore_entry_id: uuid.UUID
    title: str
    piece_label: str | None
    audience: dict
    revealed_at: datetime
    files: list[HandoutFileOut]


class HandoutGroup(BaseModel):
    # Null: shown between sessions (W8).
    session_id: uuid.UUID | None
    session_number: int | None = None
    session_title: str | None = None
    handouts: list[ShownHandout]


@router.get("/{campaign_id}/handouts", response_model=list[HandoutGroup])
async def list_my_handouts(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_campaign_member),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[HandoutGroup]:
    """The handouts shown to the reader (IS-097): every live reveal whose
    audience covers them, grouped by the session it was shown in — a null
    session is "between sessions" (W8) — groups newest first, and a torn
    letter's pieces each on their own line. A GM gets every live reveal.

    Titles only: the page itself is read through ``GET /lore/{id}``, which a
    live reveal opens to her (and rendered for her, so no GM block is ever
    sent)."""
    roster = await load_roster(db, campaign_id)
    viewer = roster.viewer(current_user.id)
    shown = await handout_service.list_revealed_to(db, campaign_id, viewer)
    files = await handout_service.attachments_by_entry(db, {e.id for _, e in shown})

    session_ids = {r.session_id for r, _ in shown if r.session_id is not None}
    sessions: dict = {}
    if session_ids:
        rows = await db.execute(sel(Session).where(Session.id.in_(session_ids)))
        sessions = {s.id: s for s in rows.scalars().all()}

    groups: dict = {}
    for reveal, entry in shown:  # newest first, so groups come out newest first
        group = groups.get(reveal.session_id)
        if group is None:
            s = sessions.get(reveal.session_id)
            group = HandoutGroup(
                session_id=reveal.session_id,
                session_number=getattr(s, "number", None),
                session_title=getattr(s, "title", None),
                handouts=[],
            )
            groups[reveal.session_id] = group
        group.handouts.append(
            ShownHandout(
                reveal_id=reveal.id,
                lore_entry_id=entry.id,
                title=wiki_audience.title_for(entry, viewer),
                piece_label=reveal.piece_label,
                audience=to_wire(handout_service._reveal_audience(reveal), roster),
                revealed_at=reveal.revealed_at,
                files=[
                    HandoutFileOut(id=a.id, kind=a.kind, pages=a.pages)
                    for a in files.get(entry.id, [])
                ],
            )
        )
    return list(groups.values())
