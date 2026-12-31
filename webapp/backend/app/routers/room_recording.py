"""Recording the room from one microphone, and naming its voices (#1541).

``docs/design/room-recording.md`` is the contract. Every route is GM-only
(``get_session_for_gm``, D395) and answers errors as ``{"detail": "..."}``.
"""

import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import ai_use
from app.auth.dependencies import get_current_user, get_session_for_gm
from app.auth.limits import AI
from app.database import get_db
from app.enqueue import enqueue
from app.models.room_recording import RoomRecordingPart, SessionVoice
from app.models.session import AudioProcessingStatus, Session, SessionStatus
from app.models.transcript_segment import TranscriptSegment
from app.models.user import User
from app.services import (
    campaign_access,
    recording_runs,
    reprocess_service,
    room_recording as rr,
)

router = APIRouter(tags=["room-recording"])


# ── Schemas ──────────────────────────────────────────────────────────────────


class PartOut(BaseModel):
    seq: int
    kind: str
    filename: str | None
    content_type: str
    size: int | None
    bytes_received: int
    seconds_received: float | None
    created_at: datetime
    closed_at: datetime | None


class RoomRecordingOut(BaseModel):
    parts: list[PartOut]
    open_seq: int | None
    live: bool
    total_bytes: int
    total_seconds: float
    max_bytes: int
    chunk_bytes: int


class PartCreate(BaseModel):
    kind: Literal["mic", "file"]
    content_type: str = Field(min_length=1, max_length=200)
    filename: str | None = Field(default=None, max_length=300)
    size: int | None = Field(default=None, ge=0)


class FinishIn(BaseModel):
    end_session: bool = False


class ClipOut(BaseModel):
    start: float
    end: float
    text: str


class VoiceOut(BaseModel):
    number: int
    seconds: float
    turns: int
    may_be_several: bool
    clips: list[ClipOut]
    assignment: str | None
    user_id: uuid.UUID | None


class VoicesOut(BaseModel):
    voices: list[VoiceOut]
    named_at: datetime | None
    can_write: bool


class VoiceAssignmentIn(BaseModel):
    number: int = Field(ge=1)
    assignment: Literal["member", "guest", "several", "noise"] | None = None
    user_id: uuid.UUID | None = None


class VoicesIn(BaseModel):
    voices: list[VoiceAssignmentIn] = Field(max_length=100)


class SegmentPatch(BaseModel):
    # null puts the line back to its voice ("Voice N").
    assignment: Literal["member", "guest", "noise"] | None
    user_id: uuid.UUID | None = None


# ── Recording and uploading ──────────────────────────────────────────────────


@router.get("/sessions/{session_id}/room-recording", response_model=RoomRecordingOut)
async def get_room_recording(
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    return rr.recording_out(await rr.list_parts(db, session.id))


@router.post(
    "/sessions/{session_id}/room-recording/parts",
    response_model=PartOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_part(
    body: PartCreate,
    session: Session = Depends(get_session_for_gm),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    if body.size is not None and body.size > rr.MAX_BYTES:
        raise rr.too_large("This recording is too large for Wayside Table to take.")
    if body.kind == "file" and body.filename:
        suffix = (
            "." + body.filename.rsplit(".", 1)[-1].lower()
            if "." in body.filename
            else ""
        )
        if suffix not in rr.FILE_EXTENSIONS:
            raise HTTPException(status_code=415, detail=rr.WRONG_FILE)
    if rr.extension_for(body.content_type) is None:
        raise HTTPException(
            status_code=415,
            detail=(
                rr.WRONG_FILE
                if body.kind == "file"
                else "This browser records in a format Wayside Table can't use."
            ),
        )
    # Locked, so a Discord recording can't be handed over between the check and
    # the new part (#1608).
    await _lock(db, session)
    rr.check_can_record(session, body.kind)
    parts = await rr.list_parts(db, session.id)
    if any(p.closed_at is None for p in parts):
        raise rr.conflict("A part of this recording is still open. Close it first.")
    if sum(int(p.bytes_received or 0) for p in parts) >= rr.MAX_BYTES:
        raise rr.too_large("This recording is too large for Wayside Table to take.")
    # A recording that has begun is always finished (D420): sound arrived within
    # the last day, and before the campaign became read-only if it is.
    begun = [
        p
        for p in parts
        if p.bytes_received
        and p.created_at > datetime.now(timezone.utc) - timedelta(days=1)
        # A file that was sent first says nothing about recording now.
        and (p.kind == "mic" or body.kind == "file")
    ]
    read_only = await campaign_access.read_only_since(db, session.campaign_id)
    if read_only and not any(p.created_at < read_only for p in begun):
        await campaign_access.refuse(db, session.campaign_id)
    if not begun:
        await ai_use.recording_start(
            db,
            session.campaign_id,
            actor_id=user.id,
            session_id=session.id,
            live=body.kind == "mic",
        )
    part = RoomRecordingPart(
        session_id=session.id,
        seq=await rr.next_part_seq(db, session.id),
        kind=body.kind,
        filename=body.filename,
        size=body.size,
        content_type=body.content_type.split(";", 1)[0].strip().lower()
        if body.kind == "file"
        else body.content_type,
        created_by_id=user.id,
    )
    db.add(part)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise rr.conflict("A part of this recording is still open. Close it first.")
    await db.refresh(part)
    return rr.part_out(part)


def _part_conflict(detail: str, part: RoomRecordingPart) -> JSONResponse:
    """A refused piece, with the part as it is: how much of it is here, and
    whether it was closed."""
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={"detail": detail, "part": jsonable_encoder(rr.part_out(part))},
    )


async def _locked_part(
    db: AsyncSession, session_id: uuid.UUID, seq: int
) -> RoomRecordingPart:
    part = await db.scalar(
        select(RoomRecordingPart)
        .where(RoomRecordingPart.session_id == session_id, RoomRecordingPart.seq == seq)
        .with_for_update()
    )
    if part is None:
        raise HTTPException(
            status_code=404,
            detail="Wayside Table can't find that part of the recording.",
        )
    return part


def _write_chunk(path, expected: int, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    size = path.stat().st_size if path.exists() else 0
    if size < expected:
        raise FileNotFoundError("part file shorter than recorded")
    with path.open("r+b" if size else "wb") as fh:
        fh.seek(expected)
        fh.truncate(expected)  # a write that died halfway is not kept
        fh.write(data)


@router.put(
    "/sessions/{session_id}/room-recording/parts/{seq}",
    response_model=PartOut,
)
async def append_chunk(
    request: Request,
    seq: int,
    offset: int = Query(ge=0),
    seconds: float | None = Query(default=None, ge=0, le=7 * 24 * 3600),
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > rr.CHUNK_BYTES:
        raise rr.too_large("Send the recording in pieces of 8 MB or less.")
    body = bytearray()
    async for piece in request.stream():
        body += piece
        if len(body) > rr.CHUNK_BYTES:
            raise rr.too_large("Send the recording in pieces of 8 MB or less.")
    data = bytes(body)
    # Only once the piece is here: a slow connection must not hold the session.
    # The session before the part, as everything else here locks them.
    await _lock(db, session)
    part = await _locked_part(db, session.id, seq)
    if part.closed_at is not None:
        return _part_conflict("This part of the recording is closed.", part)
    if session.audio_processing_status is not None:
        raise rr.conflict("This session's recording has already been sent.")
    have = int(part.bytes_received or 0)
    if offset != have:
        return _part_conflict(
            f"Wayside Table has {have} bytes of this part. Send from {have}.", part
        )
    parts = await rr.list_parts(db, session.id)
    if sum(int(p.bytes_received or 0) for p in parts) + len(data) > rr.MAX_BYTES:
        raise rr.too_large("This recording is too large for Wayside Table to take.")
    path = rr.part_path(session.id, part)
    if data and have == 0 and not rr.looks_like_audio(data):
        await db.delete(part)
        await db.commit()
        path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=415,
            detail=(
                rr.WRONG_FILE
                if part.kind == "file"
                else "This browser records in a format Wayside Table can't use."
            ),
        )
    if data:
        try:
            await asyncio.to_thread(_write_chunk, path, have, data)
        except FileNotFoundError:
            raise rr.conflict(
                "Wayside Table lost part of this recording. Start a new part."
            )
        part.bytes_received = have + len(data)
    if seconds is not None:
        part.seconds_received = seconds
    await db.commit()
    await db.refresh(part)
    return rr.part_out(part)


@router.post(
    "/sessions/{session_id}/room-recording/parts/{seq}/close",
    response_model=PartOut,
)
async def close_part(
    seq: int,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    part = await _locked_part(db, session.id, seq)
    if part.closed_at is None:
        part.closed_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(part)
    return rr.part_out(part)


async def _lock(db: AsyncSession, session: Session) -> None:
    """Hold the session row for this request and read it fresh, so two
    finishes (or two "Write the summary"s) can't both pass the state checks
    and both queue a run."""
    await db.execute(
        select(Session.id).where(Session.id == session.id).with_for_update()
    )
    await db.refresh(session)


async def _refuse_if_finished(db: AsyncSession, session: Session) -> None:
    """In a read-only campaign, voices are named to finish a recording that had
    begun. Once its summary has been written, naming them again is a change."""
    if (
        session.voices_named_at is not None
        and session.audio_processing_status != AudioProcessingStatus.failed
    ):
        await campaign_access.refuse(db, session.campaign_id)


def _refuse_discord_recording(session: Session) -> None:
    """A Discord recording (``recording_source`` discord, or NULL from before
    #1541 with audio on disk) is not this endpoint's to take over or clear:
    clearing it would orphan real people's WAVs from retention."""
    if session.recording_source != "room" and session.audio_file_path:
        raise rr.conflict("This session already has a Discord recording.")


@router.delete(
    "/sessions/{session_id}/room-recording/parts/{seq}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def discard_part(
    seq: int,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    """Throw away one part and keep the others (#1727): cancelling a file must
    not take the microphone's recording with it."""
    await _lock(db, session)
    if session.audio_processing_status is not None:
        raise rr.conflict("This session's recording has already been sent.")
    if session.transcript_updated_at is not None:
        raise rr.conflict("This session already has a transcript.")
    _refuse_discord_recording(session)
    part = await _locked_part(db, session.id, seq)
    # Before the commit: once the row is gone its number, and so its file
    # name, can be given to the next part.
    await asyncio.to_thread(rr.part_path(session.id, part).unlink, missing_ok=True)
    await db.delete(part)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/sessions/{session_id}/room-recording/finish",
    status_code=status.HTTP_202_ACCEPTED,
)
async def finish_recording(
    body: FinishIn,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    await _lock(db, session)
    if session.audio_processing_status == AudioProcessingStatus.trashed:
        raise rr.conflict(
            "This session's recording is in the trash. Ask an administrator to "
            "restore it first."
        )
    if session.audio_processing_status not in (None, AudioProcessingStatus.failed):
        if session.recording_source == "room":
            # Finished already: the first answer was lost on the way (#1728).
            return {"status": "processing"}
        raise rr.conflict("This session's recording has already been sent.")
    if session.transcript_updated_at is not None:
        raise rr.conflict("This session already has a transcript.")
    if session.recording_source not in (None, "room"):
        raise rr.conflict("This session already has a Discord recording.")
    _refuse_discord_recording(session)
    parts = await rr.list_parts(db, session.id)
    now = datetime.now(timezone.utc)
    for part in parts:
        if part.closed_at is None:
            part.closed_at = now
    if not any(int(p.bytes_received or 0) > 0 for p in parts):
        raise rr.conflict("There is nothing recorded yet. Record or add a file first.")

    previous = reprocess_service.snapshot(session)
    session.recording_source = "room"
    session.audio_file_path = str(rr.session_dir(session.id))
    session.audio_processing_status = AudioProcessingStatus.processing
    session.audio_processing_started_at = now
    session.audio_processing_error = None
    # Write-once, as the Discord handoff has it (#798).
    if session.audio_received_at is None:
        session.audio_received_at = now
    # Only a microphone's part was made as it was recorded. A file was made when
    # it was uploaded, which says nothing about when its audio starts (#1611).
    first = next(p for p in parts if p.bytes_received)
    if session.recording_t0 is None and first.kind == "mic":
        session.recording_t0 = first.created_at
    if body.end_session and session.status in (
        SessionStatus.confirmed,
        SessionStatus.in_progress,
    ):
        from app.services import session_service

        try:
            await session_service.complete_session(db, session)
        except ValueError:
            pass  # Completed or canceled at this moment. The audio still counts.
    await db.commit()

    from app.tasks.room_tasks import process_room_audio

    await reprocess_service.publish(
        db,
        session,
        previous,
        lambda: enqueue(
            process_room_audio, str(session.id), run=recording_runs.name_of(session)
        ),
        "start transcribing this recording",
    )
    return {"status": "processing"}


@router.delete(
    "/sessions/{session_id}/room-recording",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def discard_recording(
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    await _lock(db, session)
    if session.audio_processing_status not in (None, AudioProcessingStatus.failed):
        raise rr.conflict("This session's recording has already been sent.")
    if session.transcript_updated_at is not None:
        raise rr.conflict("This session already has a transcript.")
    _refuse_discord_recording(session)
    await rr.clear_recording(db, session)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── Naming the voices ────────────────────────────────────────────────────────


async def _voices_out(db: AsyncSession, session: Session) -> dict:
    voices = await rr.list_voices(db, session.id)
    return {
        "voices": [rr.voice_out(v) for v in voices],
        "named_at": session.voices_named_at,
        "can_write": bool(voices) and rr.can_name(session),
    }


def _require_nameable(session: Session, voices: list[SessionVoice]) -> None:
    if session.recording_source != "room" or not voices:
        raise rr.conflict("This session has no voices to name.")
    if rr.is_approved(session):
        raise rr.conflict(
            "This session is approved, so its voices can't be named any more."
        )
    if session.audio_processing_status == AudioProcessingStatus.processing:
        raise rr.conflict("Wayside Table is still working on this session.")
    if not rr.can_name(session):
        raise rr.conflict("This session's voices can't be named yet.")


@router.get("/sessions/{session_id}/voices", response_model=VoicesOut)
async def get_voices(
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    # The clips quote the transcript: while it's in the bin, nobody reads
    # it (#680), so its voices are held back too.
    if session.transcript_trashed_at is not None:
        raise rr.conflict(
            "The transcript is in the trash, so its voices can't be shown."
        )
    return await _voices_out(db, session)


@router.put("/sessions/{session_id}/voices", response_model=VoicesOut)
async def save_voices(
    body: VoicesIn,
    session: Session = Depends(get_session_for_gm),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    await _lock(db, session)
    voices = await rr.list_voices(db, session.id)
    _require_nameable(session, voices)
    await _refuse_if_finished(db, session)
    before = await rr.save_assignments(db, session, voices, body.voices)
    newly_several = {
        v.number
        for v in voices
        if v.assignment == "several" and before.get(v.number, "several") != "several"
    }
    if newly_several:
        await rr.lines_to_voice(db, session, newly_several, created_by_id=user.id)
    await db.commit()
    return await _voices_out(db, session)


@router.post(
    "/sessions/{session_id}/voices/write-summary",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[AI],
)
async def write_summary(
    body: VoicesIn,
    session: Session = Depends(get_session_for_gm),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    await _lock(db, session)
    voices = await rr.list_voices(db, session.id)
    _require_nameable(session, voices)
    await _refuse_if_finished(db, session)
    named_before = await rr.save_assignments(db, session, voices, body.voices)
    # Voices the payload did not mention keep what they had.
    for voice in voices:
        named_before.setdefault(voice.number, voice.assignment)
    await rr.apply_names(db, session, voices, named_before, created_by_id=user.id)
    previous = reprocess_service.snapshot(session)
    now = datetime.now(timezone.utc)
    session.voices_named_at = now
    session.audio_processing_status = AudioProcessingStatus.processing
    session.audio_processing_started_at = now
    session.audio_processing_error = None
    await db.commit()

    from app.tasks.room_tasks import summarise_session

    await reprocess_service.publish(
        db,
        session,
        previous,
        lambda: enqueue(
            summarise_session, str(session.id), run=recording_runs.name_of(session)
        ),
        "start the summary",
    )
    return {"status": "summarising"}


@router.get("/sessions/{session_id}/voices/{number}/clips/{index}")
async def get_clip(
    number: int,
    index: int,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> Response:
    voice = await db.scalar(
        select(SessionVoice).where(
            SessionVoice.session_id == session.id, SessionVoice.number == number
        )
    )
    clips = list(voice.clips or []) if voice else []
    if voice is None or not 0 <= index < len(clips):
        raise HTTPException(
            status_code=404, detail="Wayside Table can't find that clip."
        )
    gone = HTTPException(
        status_code=404,
        detail="The audio for this session is gone, so Wayside Table can't play the clip.",
    )
    if session.transcript_trashed_at is not None:
        raise gone
    if session.audio_processing_status in (
        AudioProcessingStatus.trashed,
        AudioProcessingStatus.approved,
    ):
        raise gone
    source = rr.joined_path(session.id)
    if not source.exists():
        raise gone
    clip = clips[index]
    try:
        data = await asyncio.to_thread(
            rr.cut_clip, source, float(clip["start"]), float(clip["end"])
        )
    except Exception:  # noqa: BLE001
        raise gone
    return Response(
        content=data,
        media_type="audio/mpeg",
        headers={"Cache-Control": "private, max-age=600"},
    )


@router.get("/sessions/{session_id}/transcript-segments")
async def voice_lines(
    voice: int,
    session: Session = Depends(get_session_for_gm),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """The lines of one voice, in order, with who each is named as (#1541).

    For the transcript's per-line picker on a "More than one person" voice.
    GM-only, like the transcript before approval.
    """
    if session.recording_source != "room":
        raise rr.conflict("This session's lines can't be named one by one.")
    if session.transcript_trashed_at is not None:
        raise rr.conflict(
            "The transcript is in the trash, so its lines can't be shown."
        )
    from app.services.speaker_service import GUEST_OWNER_ID, voice_owner_id

    rows = (
        await db.scalars(
            select(TranscriptSegment)
            .where(
                TranscriptSegment.session_id == session.id,
                TranscriptSegment.voice_number == voice,
            )
            .order_by(TranscriptSegment.seq)
        )
    ).all()
    discord_ids = {
        r.track_owner_id
        for r in rows
        if r.track_owner_id
        and r.track_owner_id not in (GUEST_OWNER_ID, voice_owner_id(voice))
        and not r.track_owner_id.startswith("room:")
    }
    by_discord: dict[str, uuid.UUID] = {}
    if discord_ids:
        from app.models.platform_link import PlatformLink, PlatformType

        for link in (
            await db.scalars(
                select(PlatformLink).where(
                    PlatformLink.platform == PlatformType.discord,
                    PlatformLink.platform_user_id.in_(discord_ids),
                )
            )
        ).all():
            by_discord[link.platform_user_id] = link.user_id

    def who(owner: str | None) -> tuple[str | None, str | None]:
        if not owner or owner == voice_owner_id(voice):
            return None, None
        if owner == GUEST_OWNER_ID:
            return "guest", None
        if owner.startswith("room:"):
            return "member", owner.split(":", 1)[1]
        user_id = by_discord.get(owner)
        return ("member", str(user_id)) if user_id else (None, None)

    out = []
    for r in rows:
        assignment, user_id = who(r.track_owner_id)
        out.append(
            {
                "seq": r.seq,
                "start": r.start_seconds,
                "text": r.text,
                "assignment": assignment,
                "user_id": user_id,
            }
        )
    return {"segments": out}


@router.patch("/sessions/{session_id}/transcript-segments/{seq}")
async def name_line(
    seq: int,
    body: SegmentPatch,
    session: Session = Depends(get_session_for_gm),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    """Name one line of a "More than one person" voice (#1541)."""
    await _lock(db, session)
    if session.recording_source != "room":
        raise rr.conflict("This session's lines can't be named one by one.")
    if rr.is_approved(session):
        raise rr.conflict(
            "This session is approved, so its lines can't be changed any more."
        )
    if session.audio_processing_status == AudioProcessingStatus.processing:
        raise rr.conflict("Wayside Table is still working on this session.")
    if not rr.can_name(session):
        raise rr.conflict("This session's lines can't be named now.")
    await _refuse_if_finished(db, session)
    row = await db.scalar(
        select(TranscriptSegment).where(
            TranscriptSegment.session_id == session.id, TranscriptSegment.seq == seq
        )
    )
    if row is None:
        raise HTTPException(
            status_code=404, detail="Wayside Table can't find that line."
        )
    voice = (
        await db.scalar(
            select(SessionVoice).where(
                SessionVoice.session_id == session.id,
                SessionVoice.number == row.voice_number,
            )
        )
        if row.voice_number is not None
        else None
    )
    if voice is None or voice.assignment != "several":
        raise rr.conflict(
            'Only a line of a voice marked "More than one person" can be named '
            "on its own."
        )
    from app.services.speaker_service import (
        GUEST_LABEL,
        GUEST_OWNER_ID,
        resolve_member_identities,
        voice_label,
        voice_owner_id,
    )

    before = await rr.transcript_lines(db, session.id)
    if body.assignment == "member":
        if body.user_id is None:
            raise HTTPException(
                status_code=422, detail="Choose a member of this campaign."
            )
        # The same gate naming a whole voice has: an erased member's name never
        # goes back onto a line of this session.
        erased = {
            str(n.get("member_user_id"))
            for n in (session.erasure_notes or [])
            if isinstance(n, dict) and n.get("member_user_id")
        }
        if str(body.user_id) in erased:
            raise HTTPException(
                status_code=409,
                detail="That member was erased from this session, so Wayside Table "
                "can't name a line as them.",
            )
        idents = await resolve_member_identities(
            db, session.campaign_id, [body.user_id], session_id=session.id
        )
        ident = idents.get(body.user_id)
        if ident is None:
            raise HTTPException(
                status_code=422, detail="Choose a member of this campaign."
            )
        row.speaker_label = ident.label
        row.track_owner_id = ident.owner_id
    elif body.assignment == "guest":
        row.speaker_label = GUEST_LABEL
        row.track_owner_id = GUEST_OWNER_ID
    elif body.assignment is None:
        row.speaker_label = voice_label(row.voice_number)
        row.track_owner_id = voice_owner_id(row.voice_number)
    removed = body.assignment == "noise"
    out = {
        "seq": row.seq,
        "start": row.start_seconds,
        "end": row.end_seconds,
        "text": row.text,
        "speaker": None if removed else row.speaker_label,
        "voice_number": row.voice_number,
        "removed": removed,
    }
    if removed:
        voice.removed_lines = (voice.removed_lines or []) + [
            rr.stash_entry(row, by_line=True)
        ]
        await db.delete(row)
    await db.flush()
    await rr.rebuild_transcript(db, session, before, created_by_id=user.id)
    await db.commit()
    return out
