"""A session's notes: one panel with an audience switch (D30, D97, D106).

* ``GET /sessions/{id}/notes`` — every note the reader may read.
* ``PUT /sessions/{id}/notes/{audience}`` — replace one, with the ``updated_at``
  the page loaded; a 409 carries the note as someone else left it.
* ``POST /sessions/{id}/notes/quick`` — Table mode's quick note: one line,
  stamped by the server with the recording's time (IS-381, D112).
* ``GET /sessions/{id}/notes/{audience}/versions`` and
  ``POST …/versions/{version_id}/put-back`` — the history of the table's note
  and the GMs' note, which #808's summaries share.

Who may do what is :func:`session_note_service.audience_error`: a player writes
"Just me and the GM" or "The table", a GM "GMs only" or "The table", and the
GMs can read everything. Any member of the campaign may reach these; anyone
else gets the 403 every member endpoint gives.

The old page's ``/my-notes`` and ``/my-note`` are still in
``routers/sessions.py``; the frontend no longer calls them.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, get_session_for_member
from app.database import get_db
from app.models.campaign import Campaign
from app.models.session import Session
from app.models.session_note import SHARED_AUDIENCES, SessionNote
from app.models.user import User
from app.schemas.session_note import (
    NoteAudience,
    NoteConflictResponse,
    NoteOut,
    NotePut,
    NotePutBackRequest,
    NotePutBackResponse,
    NoteVersionItem,
    PlayerNoteOut,
    QuickNoteIn,
    QuickNoteOut,
    SessionNotesResponse,
)
from app.schemas.visible_link import VisibleLink
from app.services import session_note_service, text_versions, wiki_links

router = APIRouter()


async def note_out(db: AsyncSession, note: SessionNote | None) -> NoteOut | None:
    """A note as the endpoints return it, with who saved it last."""
    if note is None:
        return None
    names = await text_versions.people(db, [note.updated_by_id])
    return NoteOut(
        content=note.content,
        updated_at=note.updated_at,
        updated_by=names.get(note.updated_by_id),
    )


async def conflict(
    db: AsyncSession, current: SessionNote | None, actor: User
) -> JSONResponse:
    """The 409: who saved first, and their note, so the page can offer it."""
    shaped = await note_out(db, current)
    if current is None:
        detail = "This note was removed while you were writing. Nothing was saved."
    elif shaped.updated_by is None:
        detail = "This note changed while you were writing. Nothing was saved."
    elif shaped.updated_by.id == actor.id:
        detail = (
            "You saved this note somewhere else while you were writing — "
            "from Discord, or another tab. Wayside Table didn't save over it."
        )
    else:
        detail = (
            f"{shaped.updated_by.name} saved this note while you were writing. "
            "Wayside Table didn't save over it."
        )
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=NoteConflictResponse(detail=detail, current=shaped).model_dump(
            mode="json"
        ),
    )


async def _allowed(
    db: AsyncSession, session: Session, user: User, audience: NoteAudience
) -> bool:
    """Raise the 403 or 422 for an audience this reader may not use; return
    whether they are a GM."""
    gm = await session_note_service.is_gm(db, session.campaign_id, user.id)
    refused = session_note_service.audience_error(audience.value, gm=gm)
    if refused is not None:
        raise HTTPException(status_code=refused[0], detail=refused[1])
    return gm


def _shared_only(audience: NoteAudience) -> None:
    if audience.value not in SHARED_AUDIENCES:
        raise HTTPException(
            status_code=422,
            detail="Only the table's note and the GMs' note keep their versions.",
        )


@router.get("/sessions/{session_id}/notes", response_model=SessionNotesResponse)
async def get_notes(
    session_id: uuid.UUID,
    session: Session = Depends(get_session_for_member),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> JSONResponse:
    """Every note on the session the reader may read (D97, D106).

    A player: ``mine`` and ``table``. A GM also gets ``gm`` and ``players`` —
    every player's own note, because nothing is hidden from the GMs.
    """
    seen = await session_note_service.view(db, session, current_user.id)
    body = SessionNotesResponse(
        mine=await note_out(db, seen.mine),
        table=await note_out(db, seen.table),
    )
    if seen.is_gm:
        body.gm = await note_out(db, seen.gm)
        body.players = [
            PlayerNoteOut(
                user={"id": user.id, "name": user.effective_display_name},
                content=note.content,
                updated_at=note.updated_at,
            )
            for note, user in seen.players
        ]
        body.links = [
            VisibleLink(**row)
            for row in await wiki_links.visible_links_for_user(
                db,
                session.campaign_id,
                current_user.id,
                *(p.content for p in body.players),
            )
        ]
    return JSONResponse(content=body.model_dump(mode="json", exclude_unset=True))


@router.put(
    "/sessions/{session_id}/notes/{audience}",
    response_model=NoteOut,
    responses={409: {"model": NoteConflictResponse}},
)
async def put_note(
    session_id: uuid.UUID,
    audience: NoteAudience,
    body: NotePut,
    session: Session = Depends(get_session_for_member),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Replace one note. Empty content clears it.

    * ``403`` — a player writing the GMs' note.
    * ``409`` — someone saved it since ``expected_updated_at``; the body's
      ``current`` is their note.
    * ``422`` — a GM writing ``mine``: a GM's notes are for GMs only or the
      table.

    A save of the table's or the GMs' note is kept as a version, with who.
    """
    await _allowed(db, session, current_user, audience)
    try:
        note = await session_note_service.save(
            db,
            session,
            audience.value,
            body.content,
            actor_id=current_user.id,
            source=body.source,
            check=True,
            expected_updated_at=body.expected_updated_at,
        )
    except session_note_service.NoteConflict as exc:
        return await conflict(db, exc.current, current_user)
    return await note_out(db, note)


@router.post(
    "/sessions/{session_id}/notes/quick",
    response_model=QuickNoteOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_quick_note(
    session_id: uuid.UUID,
    body: QuickNoteIn,
    session: Session = Depends(get_session_for_member),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> QuickNoteOut:
    """Table mode's quick note (IS-381): one line, added to the end of a note.

    A GM's goes into the GMs' note (D112: D54 as amended by D97, the same place
    the bot's ``/note`` sends a GM's line); a player's into their own.

    **The server stamps it.** While the bot is recording this session, the line
    is prefixed ``[h:mm:ss] `` with the time into the recording, read from the
    bot's status; otherwise it has no stamp. Needs no concurrency token:
    nothing already written is replaced.

    * ``422`` — the line is blank.
    """
    line = " ".join(body.text.split())
    if not line:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Write something to note first.",
        )
    gm = await session_note_service.is_gm(db, session.campaign_id, current_user.id)
    audience = session_note_service.quick_note_audience(gm=gm)
    campaign = await db.get(Campaign, session.campaign_id)
    seconds = await session_note_service.recording_stamp(
        session, campaign.guild_id if campaign else None
    )
    if seconds is not None:
        line = f"[{session_note_service.format_stamp(seconds)}] {line}"
    note = await session_note_service.append_quick(
        db, session, audience, line, actor_id=current_user.id
    )
    return QuickNoteOut(
        line=line,
        stamped_at_seconds=seconds,
        audience=NoteAudience(audience),
        note=await note_out(db, note),
    )


async def _versions(db: AsyncSession, versions) -> list[NoteVersionItem]:
    names = await text_versions.people(db, (v.created_by for v in versions))
    return [
        _version_item(version, names, showing=index == 0)
        for index, version in enumerate(versions)
    ]


def _version_item(version, names: dict, *, showing: bool) -> NoteVersionItem:
    return NoteVersionItem(
        id=version.id,
        source=version.source,
        created_at=version.created_at,
        created_by=names.get(version.created_by),
        restored_from_id=version.restored_from_id,
        showing=showing,
        preview=text_versions.preview(version.text),
        text=version.text,
    )


@router.get(
    "/sessions/{session_id}/notes/{audience}/versions",
    response_model=list[NoteVersionItem],
)
async def list_note_versions(
    session_id: uuid.UUID,
    audience: NoteAudience,
    session: Session = Depends(get_session_for_member),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> list[NoteVersionItem]:
    """Every save of the table's note, or of the GMs' note (GMs only), newest
    — the one showing — first. Empty when there is no note yet."""
    _shared_only(audience)
    await _allowed(db, session, current_user, audience)
    note = await session_note_service.get_note(
        db, session.id, audience.value, current_user.id
    )
    return await _versions(db, await session_note_service.list_versions(db, note))


@router.post(
    "/sessions/{session_id}/notes/{audience}/versions/{version_id}/put-back",
    response_model=NotePutBackResponse,
    responses={409: {"model": NoteConflictResponse}},
)
async def put_back_note_version(
    session_id: uuid.UUID,
    audience: NoteAudience,
    version_id: uuid.UUID,
    body: NotePutBackRequest,
    session: Session = Depends(get_session_for_member),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Show an earlier version of the table's note, or the GMs', again.

    A version that already reads as the note does is a no-op: ``changed:
    false``, nothing written.

    * ``404`` — no such note, or the version is not its.
    * ``409`` — someone saved the note since ``expected_updated_at``; the
      body's ``current`` is their note.
    """
    _shared_only(audience)
    await _allowed(db, session, current_user, audience)
    note = await session_note_service.get_note(
        db, session.id, audience.value, current_user.id
    )
    if note is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This session has no such note to put a version back into.",
        )
    try:
        result = await session_note_service.put_back(
            db,
            note,
            version_id,
            actor_id=current_user.id,
            expected_updated_at=body.expected_updated_at,
        )
    except session_note_service.NoteConflict as exc:
        return await conflict(db, exc.current, current_user)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="That version doesn't belong to this note.",
        )
    version = None
    if result.written is not None:
        names = await text_versions.people(db, [current_user.id])
        version = _version_item(result.written, names, showing=True)
    return NotePutBackResponse(
        changed=result.written is not None,
        version=version,
        note=await note_out(db, note),
    )
