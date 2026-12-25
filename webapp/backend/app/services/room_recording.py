"""Recording the room from one microphone, and naming its voices (#1541).

The contract is ``docs/design/room-recording.md``. This module holds what the
router and the two Celery tasks share: where the parts live, the rules for
adding to them, joining them into one WAV, turning a diarized transcription
into numbered voices with clips, and applying the names a GM gave them.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import subprocess
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.room_recording import RoomRecordingPart, SessionVoice
from app.models.session import AudioProcessingStatus, Session, SessionStatus
from app.models.transcript_segment import TranscriptSegment
from app.retention import readable_transcript
from app.services import transcript_relabel
from app.services.audio_path_service import get_audio_root

logger = logging.getLogger(__name__)

CHUNK_BYTES = 8 * 1024 * 1024
MAX_BYTES = 2 * 1024 * 1024 * 1024

#: A line shorter than this is not a clip (a "yes", a laugh): too little to
#: tell a voice by.
CLIP_MIN_SECONDS = 1.5
CLIP_MAX_SECONDS = 8.0
CLIPS_PER_VOICE = 2

# A microphone sends a piece every few seconds. Its audio this far behind the
# clock means the device has gone, or can't reach Wayside Table (#1728).
LIVE_WITHIN = timedelta(minutes=2)

ROOM_DIR = "room"
JOINED_NAME = "room.wav"

#: The content types a part may declare, and the extension each is stored as.
CONTENT_TYPE_EXTENSIONS = {
    "audio/webm": "webm",
    "video/webm": "webm",
    "audio/ogg": "ogg",
    "application/ogg": "ogg",
    "audio/opus": "opus",
    "audio/mp4": "mp4",
    "video/mp4": "mp4",
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/x-m4a": "m4a",
    "audio/m4a": "m4a",
    "audio/aac": "m4a",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/wave": "wav",
    "audio/vnd.wave": "wav",
    "audio/flac": "flac",
    "audio/x-flac": "flac",
}

#: What a file's name may end in (checked when its part is created).
FILE_EXTENSIONS = frozenset(
    {".mp3", ".m4a", ".wav", ".opus", ".ogg", ".flac", ".webm", ".mp4", ".aac"}
)

#: What libmagic may call a file's first bytes. Audio-only containers are
#: sometimes called video.
_MAGIC_MIMES = frozenset(
    {
        "audio/mpeg",
        "audio/mp3",
        "audio/x-wav",
        "audio/wav",
        "audio/vnd.wave",
        "audio/ogg",
        "audio/opus",
        "audio/flac",
        "audio/x-flac",
        "audio/mp4",
        "audio/x-m4a",
        "audio/m4a",
        "audio/aac",
        "audio/x-hx-aac-adts",
        "audio/webm",
        "video/webm",
        "video/mp4",
        "application/ogg",
    }
)

WRONG_FILE = (
    "Wayside Table can't use this file. Choose an .mp3, .m4a, .wav or .opus file."
)


# ── Where things live ────────────────────────────────────────────────────────


def session_dir(session_id: uuid.UUID) -> Path:
    return get_audio_root() / str(session_id)


def room_dir(session_id: uuid.UUID) -> Path:
    return session_dir(session_id) / ROOM_DIR


def joined_path(session_id: uuid.UUID) -> Path:
    return room_dir(session_id) / JOINED_NAME


def room_audio_files(session_id: uuid.UUID) -> list[Path]:
    """A room recording's audio: its parts and the joined WAV.

    Member erasure deletes them all: one mixed track can't lose one person's
    voice (#1541). The transcript and the rest of the session stay.
    """
    folder = room_dir(session_id)
    if not folder.is_dir():
        return []
    return [item for item in folder.iterdir() if item.is_file()]


def extension_for(content_type: str) -> str | None:
    """The stored extension for a declared content type, parameters ignored."""
    base = (content_type or "").split(";", 1)[0].strip().lower()
    return CONTENT_TYPE_EXTENSIONS.get(base)


def part_path(session_id: uuid.UUID, part: RoomRecordingPart) -> Path:
    ext = extension_for(part.content_type) or "bin"
    return room_dir(session_id) / f"part-{part.seq:03d}.{ext}"


def has_audio_signature(first_bytes: bytes) -> bool:
    """The magic number of one of the containers a part may be: Matroska/WebM,
    Ogg, RIFF/WAVE, MP4/M4A, MP3 (ID3 or a frame sync) or FLAC."""
    b = first_bytes[:16]
    return bool(
        b.startswith((b"\x1a\x45\xdf\xa3", b"OggS", b"fLaC", b"ID3"))
        or (b[:4] == b"RIFF" and b[8:12] == b"WAVE")
        or b[4:8] == b"ftyp"
        or (len(b) >= 2 and b[0] == 0xFF and b[1] & 0xE0 == 0xE0)
    )


def looks_like_audio(first_bytes: bytes) -> bool:
    """A part's first bytes look like audio: a known container's magic number,
    or libmagic naming audio (or an audio-only container it calls video).

    Light on purpose: ffprobe is what decides, before the parts are joined.
    """
    if has_audio_signature(first_bytes):
        return True
    import magic

    try:
        mime = magic.from_buffer(first_bytes[:4096], mime=True)
    except Exception:  # noqa: BLE001
        return False
    # Not "any audio/*": libmagic calls a playlist ("#EXTM3U") audio/x-mpegurl.
    return mime in _MAGIC_MIMES


# ── ffmpeg and ffprobe never guess what a user's bytes are ───────────────────

#: The demuxer a stored part's extension pins ffmpeg to. A file's content must
#: not choose its own demuxer: an HLS or concat playlist would make ffmpeg
#: fetch URLs or read local files named inside it.
INPUT_FORMATS = {
    "webm": "webm",
    "ogg": "ogg",
    "opus": "ogg",
    "mp4": "mp4",
    "m4a": "mp4",
    "mp3": "mp3",
    "wav": "wav",
    "flac": "flac",
    "aac": "aac",
}

#: What ``format_name`` ffprobe may report for a pinned input.
ALLOWED_FORMAT_NAMES = frozenset(
    {"matroska", "webm", "ogg", "mov", "mp4", "m4a", "mp3", "wav", "flac", "aac"}
)


def input_format(path: Path) -> str:
    """The demuxer to pin for *path*, from its stored extension."""
    fmt = INPUT_FORMATS.get(path.suffix.lstrip(".").lower())
    if fmt is None:
        raise RuntimeError(
            "Wayside Table couldn't read the recording. Check that it plays, then "
            "try again."
        )
    if fmt == "mp4" and _is_raw_aac(path):
        return "aac"
    return fmt


def _is_raw_aac(path: Path) -> bool:
    """Whether *path* is a bare AAC stream, as an ``.aac`` file usually is.

    Browsers send ``audio/aac`` for it and for AAC in an MP4 file, so both are
    stored as ``.m4a`` (#1628). The first bytes tell them apart: an ADTS frame,
    or the ID3 tag that can come before one. Neither demuxer opens other files.
    """
    try:
        with path.open("rb") as handle:
            head = handle.read(3)
    except OSError:
        return False
    return head == b"ID3" or (
        len(head) >= 2 and head[0] == 0xFF and head[1] & 0xF6 == 0xF0
    )


def input_args(path: Path, fmt: str | None = None) -> list[str]:
    """ffmpeg/ffprobe input options for *path*: only the ``file`` protocol, the
    demuxer pinned, and an absolute ``file:`` path."""
    return [
        "-protocol_whitelist",
        "file",
        "-f",
        fmt or input_format(path),
        "-i",
        "file:" + str(path.resolve()),
    ]


def probe_part(path: Path) -> None:
    """Refuse a part that is not audio in an allowed container.

    Raises ``RuntimeError`` with the usual message when ffprobe cannot read it
    as the container its extension says, reports a container outside the
    allowed set, or finds no audio stream.
    """
    unreadable = RuntimeError(
        "Wayside Table couldn't read the recording. Check that it plays, then "
        "try again."
    )
    fmt = input_format(path)
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-protocol_whitelist",
        "file",
        "-f",
        fmt,
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        "file:" + str(path.resolve()),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise unreadable from exc
    if proc.returncode != 0:
        raise unreadable
    import json

    try:
        info = json.loads(proc.stdout or "{}")
    except ValueError as exc:
        raise unreadable from exc
    names = set(str((info.get("format") or {}).get("format_name") or "").split(","))
    if not names & ALLOWED_FORMAT_NAMES:
        raise unreadable
    if not any(s.get("codec_type") == "audio" for s in info.get("streams") or []):
        raise unreadable


# ── Errors ───────────────────────────────────────────────────────────────────


def conflict(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


def too_large(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=detail
    )


# ── Rules for adding to a recording ──────────────────────────────────────────


def check_can_record(session: Session, kind: str) -> None:
    """Whether *session* may take a new part of *kind* (409 when it may not)."""
    if session.transcript_updated_at is not None or (session.transcript or "").strip():
        raise conflict(
            "This session already has a transcript. Wayside Table can't add "
            "another recording to it."
        )
    if session.audio_processing_status is not None:
        raise conflict(
            "This session already has a recording. Wayside Table is working on it "
            "or has finished with it."
        )
    if session.audio_file_path and session.recording_source != "room":
        raise conflict("This session already has a Discord recording.")
    if kind == "mic":
        if session.status not in (SessionStatus.confirmed, SessionStatus.in_progress):
            raise conflict(
                "Wayside Table can record the room once the session is confirmed "
                "or started."
            )
    elif session.status not in (
        SessionStatus.confirmed,
        SessionStatus.in_progress,
        SessionStatus.completed,
    ):
        raise conflict(
            "Wayside Table can take a recording once the session is confirmed, "
            "started or played."
        )


async def list_parts(
    db: AsyncSession, session_id: uuid.UUID
) -> list[RoomRecordingPart]:
    return list(
        (
            await db.execute(
                select(RoomRecordingPart)
                .where(RoomRecordingPart.session_id == session_id)
                .order_by(RoomRecordingPart.seq)
            )
        )
        .scalars()
        .all()
    )


def part_out(part: RoomRecordingPart) -> dict:
    return {
        "seq": part.seq,
        "kind": part.kind,
        "filename": part.filename,
        "content_type": part.content_type,
        "size": part.size,
        "bytes_received": int(part.bytes_received or 0),
        "seconds_received": part.seconds_received,
        "created_at": part.created_at,
        "closed_at": part.closed_at,
    }


def fed_to(part: RoomRecordingPart) -> datetime:
    """The moment *part*'s audio reaches to."""
    return part.created_at + timedelta(seconds=float(part.seconds_received or 0.0))


def is_live(part: RoomRecordingPart | None) -> bool:
    """Whether a microphone is feeding *part* now (#1728): its audio reaches to
    within ``LIVE_WITHIN`` of this moment. A device that lost its connection
    stops counting as live until it catches up."""
    if part is None or part.kind != "mic" or part.closed_at is not None:
        return False
    return fed_to(part) > datetime.now(timezone.utc) - LIVE_WITHIN


async def live_part(
    db: AsyncSession, session_id: uuid.UUID
) -> RoomRecordingPart | None:
    """The part a microphone is feeding for this session now, if there is one."""
    part = await db.scalar(
        select(RoomRecordingPart)
        .where(
            RoomRecordingPart.session_id == session_id,
            RoomRecordingPart.closed_at.is_(None),
        )
        .order_by(RoomRecordingPart.seq)
        .limit(1)
    )
    return part if is_live(part) else None


async def under_way(db: AsyncSession, session: Session) -> bool:
    """Whether the room is being recorded for *session*, or was and is waiting
    to be sent (#1608).

    The parts say so. ``recording_source`` only becomes "room" when the
    recording is finished, so until then the session itself looks untouched.
    """
    if session.transcript_updated_at is not None:
        return False
    if session.audio_processing_status == AudioProcessingStatus.failed:
        return False
    if session.audio_file_path and session.recording_source != "room":
        return False  # its recording is Discord's
    parts = await list_parts(db, session.id)
    return any(part.bytes_received or is_live(part) for part in parts)


def recording_out(parts: list[RoomRecordingPart]) -> dict:
    open_part = next((p for p in parts if p.closed_at is None), None)
    return {
        "parts": [part_out(p) for p in parts],
        "open_seq": open_part.seq if open_part else None,
        "live": is_live(open_part),
        "total_bytes": sum(int(p.bytes_received or 0) for p in parts),
        "total_seconds": sum(float(p.seconds_received or 0.0) for p in parts),
        "max_bytes": MAX_BYTES,
        "chunk_bytes": CHUNK_BYTES,
    }


def remove_room_files(session_id: uuid.UUID) -> None:
    """Delete the room directory: parts and the joined WAV."""
    shutil.rmtree(room_dir(session_id), ignore_errors=True)


# ── Joining the parts ────────────────────────────────────────────────────────

# Hours of audio are decoded and resampled here; the limit only stops a hung
# ffmpeg from holding the worker.
_FFMPEG_JOIN_TIMEOUT = 3600


def join_parts(inputs: list[Path], output: Path) -> None:
    """Join *inputs*, in order, into one 16 kHz mono s16 WAV at *output*.

    Each input is resampled to the one format first, so parts recorded by
    different browsers (or a part and a file) still join.
    """
    if not inputs:
        raise RuntimeError("There is no audio to join.")
    output.parent.mkdir(parents=True, exist_ok=True)
    for path in inputs:
        probe_part(path)
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-y"]
    for path in inputs:
        cmd += input_args(path)
    chains = [
        f"[{i}:a:0]aresample=16000,aformat=sample_fmts=s16:channel_layouts=mono[a{i}]"
        for i in range(len(inputs))
    ]
    labels = "".join(f"[a{i}]" for i in range(len(inputs)))
    graph = ";".join(chains) + f";{labels}concat=n={len(inputs)}:v=0:a=1[out]"
    cmd += [
        "-filter_complex",
        graph,
        "-map",
        "[out]",
        "-c:a",
        "pcm_s16le",
        "-ar",
        "16000",
        "-ac",
        "1",
        str(output),
    ]
    proc = subprocess.run(
        cmd, capture_output=True, text=True, timeout=_FFMPEG_JOIN_TIMEOUT
    )
    if proc.returncode != 0 or not output.exists() or output.stat().st_size < 100:
        logger.warning(
            "ffmpeg could not join the room recording: %s", proc.stderr[-500:]
        )
        raise RuntimeError(
            "Wayside Table couldn't read the recording. Check that it plays, then "
            "try again."
        )


def cut_clip(source: Path, start: float, end: float) -> bytes:
    """``[start, end)`` of *source* as MP3 bytes (a clip the GM listens to)."""
    duration = max(0.1, min(end - start, CLIP_MAX_SECONDS))
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-protocol_whitelist",
        "file",
        "-loglevel",
        "error",
        "-ss",
        f"{max(0.0, start):.3f}",
        "-t",
        f"{duration:.3f}",
        *input_args(source, "wav"),
        "-ac",
        "1",
        "-c:a",
        "libmp3lame",
        "-b:a",
        "48k",
        "-f",
        "mp3",
        "pipe:1",
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=120)
    if proc.returncode != 0 or not proc.stdout:
        raise RuntimeError("ffmpeg could not cut the clip")
    return proc.stdout


# ── From a diarized transcription to voices ──────────────────────────────────


#: The label of lines the server heard but gave no speaker.
UNKNOWN_SPEAKER = "UNKNOWN"


def split_by_speaker(segments) -> list[dict]:
    """Segment dicts, split wherever a segment's words change speaker.

    A word the server gave no speaker goes with the word before it in the
    segment (the one after, for the first). A segment with no speaker at all is
    kept as :data:`UNKNOWN_SPEAKER`: nothing that was said is lost (#1610).

    *segments* are ``asr.Segment`` objects from a diarized request. A segment
    whose words all share one speaker (the usual case) comes through as one
    dict with the segment's own text; a segment where the speaker changes
    becomes one dict per run, its text the run's words, so each line belongs to
    one voice. Each dict carries ``speaker`` (the server's label), ``start``,
    ``end``, ``text`` and ``words`` in the pipeline's shape.
    """
    from app.services.audio_service import words_as_dicts

    out: list[dict] = []
    for seg in segments:
        words = list(seg.words)
        if not words:
            out.append(
                {
                    "start": seg.start,
                    "end": seg.end,
                    "text": seg.text,
                    "speaker": seg.speaker or UNKNOWN_SPEAKER,
                    "words": [],
                }
            )
            continue
        runs: list[list] = []
        who = seg.speaker or next(
            (w.speaker for w in words if w.speaker), UNKNOWN_SPEAKER
        )
        for word in words:
            who = word.speaker or who
            if runs and runs[-1][0] == who:
                runs[-1][1].append(word)
            else:
                runs.append([who, [word]])
        if len(runs) == 1:
            out.append(
                {
                    "start": seg.start,
                    "end": seg.end,
                    "text": seg.text,
                    "speaker": runs[0][0],
                    "words": words_as_dicts(words),
                }
            )
            continue
        for who, run in runs:
            out.append(
                {
                    "start": run[0].start,
                    "end": run[-1].end,
                    "text": " ".join(w.text for w in run).strip(),
                    "speaker": who,
                    "words": words_as_dicts(run),
                }
            )
    return [s for s in out if (s["text"] or "").strip()]


def number_voices(segments: list[dict], server_speakers=()) -> list[dict]:
    """One entry per voice, numbered by talk time: Voice 1 talked most.

    *segments* are dicts with the server's ``speaker`` label. Talk time is the
    sum of what is left of the voice's lines; ``turns`` and ``spread`` come from
    the server's statistics when it sent them. Lines nobody was heard as come
    last, however many there are. Returns
    ``[{"number", "label", "seconds", "turns", "spread"}]`` in number order.
    """
    stats = {str(s["speaker"]): s for s in (server_speakers or ())}
    seconds: dict[str, float] = {}
    lines: dict[str, int] = {}
    for seg in segments:
        label = seg["speaker"]
        seconds[label] = seconds.get(label, 0.0) + max(
            0.0, float(seg["end"]) - float(seg["start"])
        )
        lines[label] = lines.get(label, 0) + 1
    ranked = sorted(seconds, key=lambda x: (x == UNKNOWN_SPEAKER, -seconds[x], x))
    voices = []
    for number, label in enumerate(ranked, start=1):
        server = stats.get(label) or {}
        voices.append(
            {
                "number": number,
                "label": label,
                "seconds": round(seconds[label], 3),
                "turns": int(server.get("turns") or lines[label]),
                "spread": server.get("spread"),
            }
        )
    return voices


def may_be_several(spread: float | None, label: str = "") -> bool:
    if label == UNKNOWN_SPEAKER:
        return True
    return spread is not None and spread >= settings.room_voice_spread_threshold


def pick_clips(lines: list[dict], recording_end: float) -> list[dict]:
    """A voice's clips: its 2 longest lines of at least 1.5 s, cut to 8 s,
    from different halves of the session where it has them.

    *lines* are ``{"start", "end", "text"}``. Returns at most
    ``CLIPS_PER_VOICE`` of ``{"start", "end", "text"}``, in time order.
    """
    long_enough = [
        line
        for line in lines
        if float(line["end"]) - float(line["start"]) >= CLIP_MIN_SECONDS
    ]
    ranked = sorted(
        long_enough,
        key=lambda line: (-(float(line["end"]) - float(line["start"])), line["start"]),
    )
    if not ranked:
        return []
    chosen = [ranked[0]]
    if CLIPS_PER_VOICE > 1 and len(ranked) > 1:
        half = recording_end / 2.0
        first_in_early = float(ranked[0]["start"]) < half
        other = [
            line
            for line in ranked[1:]
            if (float(line["start"]) < half) != first_in_early
        ]
        chosen.append((other or ranked[1:])[0])
    clips = []
    for line in sorted(chosen, key=lambda line: line["start"]):
        start = float(line["start"])
        end = min(float(line["end"]), start + CLIP_MAX_SECONDS)
        clips.append(
            {"start": round(start, 3), "end": round(end, 3), "text": line["text"]}
        )
    return clips


def clip_text(line: dict, end: float) -> str:
    """The words of *line* that fall inside the clip, else its whole text."""
    words = [w for w in (line.get("words") or []) if float(w["start"]) < end]
    return " ".join(w["word"] for w in words).strip() or line["text"]


# ── Naming ───────────────────────────────────────────────────────────────────


def voice_out(voice: SessionVoice) -> dict:
    return {
        "number": voice.number,
        "seconds": voice.seconds,
        "turns": voice.turns,
        "may_be_several": bool(voice.may_be_several),
        "clips": list(voice.clips or []),
        "assignment": voice.assignment,
        "user_id": voice.user_id,
    }


async def list_voices(db: AsyncSession, session_id: uuid.UUID) -> list[SessionVoice]:
    return list(
        (
            await db.execute(
                select(SessionVoice)
                .where(SessionVoice.session_id == session_id)
                .order_by(SessionVoice.number)
            )
        )
        .scalars()
        .all()
    )


def is_approved(session: Session) -> bool:
    return session.content_approved_at is not None


def can_name(session: Session) -> bool:
    """Whether the voices of *session* may be named now."""
    return (
        session.recording_source == "room"
        and session.transcript_updated_at is not None
        and session.audio_processing_status
        in (AudioProcessingStatus.ready, AudioProcessingStatus.failed)
        and not is_approved(session)
        # A transcript in the bin is not served, named or sent to a model (#680).
        and readable_transcript(session) is not None
    )


async def save_assignments(
    db: AsyncSession,
    session: Session,
    voices: list[SessionVoice],
    assignments: list,
) -> dict[int, str | None]:
    """Store the GM's names on the voices. Returns each changed voice's
    previous assignment, by number.

    Validates the whole payload before changing anything: an unknown voice
    number, a ``member`` without a user who is a member of the campaign, or a
    ``user_id`` on anything but ``member`` is a 422.
    """
    from app.models.campaign import CampaignMember

    by_number = {v.number: v for v in voices}
    wanted_members = {a.user_id for a in assignments if a.assignment == "member"}
    members: set[uuid.UUID] = set()
    if wanted_members:
        members = set(
            (
                await db.execute(
                    select(CampaignMember.user_id).where(
                        CampaignMember.campaign_id == session.campaign_id,
                        CampaignMember.user_id.in_(
                            [u for u in wanted_members if u is not None]
                        ),
                    )
                )
            )
            .scalars()
            .all()
        )
    erased = {
        str(n.get("member_user_id"))
        for n in (session.erasure_notes or [])
        if isinstance(n, dict) and n.get("member_user_id")
    }
    seen: set[int] = set()
    for a in assignments:
        if a.number not in by_number or a.number in seen:
            raise HTTPException(
                status_code=422,
                detail=f"Wayside Table can't find Voice {a.number} in this recording.",
            )
        seen.add(a.number)
        if a.assignment == "member":
            if a.user_id is None or a.user_id not in members:
                raise HTTPException(
                    status_code=422,
                    detail="Choose a member of this campaign for each named voice.",
                )
            if str(a.user_id) in erased:
                raise conflict(
                    "That member was erased from this session, so Wayside Table "
                    "can't name a voice as them."
                )
        elif a.user_id is not None:
            raise HTTPException(
                status_code=422,
                detail="Only a voice named as a member has a person attached.",
            )
    previous: dict[int, str | None] = {}
    for a in assignments:
        voice = by_number[a.number]
        previous[a.number] = voice.assignment
        voice.assignment = a.assignment
        voice.user_id = a.user_id if a.assignment == "member" else None
    await db.flush()
    return previous


def stash_entry(row: TranscriptSegment, *, by_line: bool = False) -> dict:
    """A line put aside, with the identity member erasure matches on.

    *by_line* marks a line the GM took out of a "More than one person" voice on
    its own, which stays out for as long as the voice is that.
    """
    return {
        **({"by_line": True} if by_line else {}),
        "start": row.start_seconds,
        "end": row.end_seconds,
        "text": row.text,
        "words": row.words or [],
        "track_owner_id": row.track_owner_id,
        "speaker_label": row.speaker_label,
    }


async def scrub_voices(
    db: AsyncSession,
    session_id: uuid.UUID,
    *,
    member_user_id: uuid.UUID,
    owners: set[str],
    labels: set[str],
    voice_numbers: set[int],
    marker: str,
) -> bool:
    """Erase a member from a room recording's voices (D94, #118, #1541).

    Their stashed lines (what a ``noise`` voice put aside) lose their text, by
    the owner and label they had when they were put aside, so renaming the
    voice later cannot bring them back. The clips of a voice named as them, or
    holding a line of theirs (*voice_numbers*), are dropped: the clip's text is
    their words and its audio their voice. Returns whether anything changed.
    """
    changed = False
    for voice in await list_voices(db, session_id):
        hit = False
        if voice.removed_lines:
            kept = []
            for item in voice.removed_lines:
                mine = (item.get("track_owner_id") in owners) or (
                    item.get("speaker_label") in labels
                )
                if mine and item.get("text") != marker:
                    item = {**item, "text": marker, "words": []}
                    changed = hit = True
                kept.append(item)
            voice.removed_lines = kept
        if voice.clips and (
            hit or voice.user_id == member_user_id or voice.number in voice_numbers
        ):
            voice.clips = []
            changed = True
        # "Voice 2 was them" is itself about the member: the name goes too.
        if voice.user_id == member_user_id:
            voice.assignment = None
            voice.user_id = None
            changed = True
    return changed


def _line_dict(row: TranscriptSegment) -> dict:
    return {
        "start": row.start_seconds,
        "end": row.end_seconds,
        "text": row.text,
        "speaker": row.speaker_label,
        "track_owner_id": row.track_owner_id,
        "words": row.words or [],
    }


async def _rows(db: AsyncSession, session_id: uuid.UUID) -> list[TranscriptSegment]:
    return list(
        (
            await db.execute(
                select(TranscriptSegment)
                .where(TranscriptSegment.session_id == session_id)
                .order_by(TranscriptSegment.seq)
            )
        )
        .scalars()
        .all()
    )


async def transcript_lines(
    db: AsyncSession, session_id: uuid.UUID
) -> list[transcript_relabel.Line]:
    """The transcript as the segment rows have it now. Taken before a naming
    changes them, for :func:`rebuild_transcript`."""
    return transcript_relabel.rendered(
        [{**_line_dict(r), "key": r.id} for r in await _rows(db, session_id)]
    )


async def rebuild_transcript(
    db: AsyncSession,
    session: Session,
    before: list[transcript_relabel.Line],
    *,
    created_by_id: uuid.UUID | None,
) -> str:
    """``sessions.transcript`` from the segment rows, recorded as a GM edit.

    *before* is :func:`transcript_lines` from before the naming. When the GM
    has edited the transcript by hand, their text is kept and only its speakers
    change (#1610). One naming after another replaces the last one's version:
    only five are kept, and naming a voice line by line would push out the
    transcript as it was first written.
    """
    from app.models.session_transcript_version import (
        SOURCE_GM_EDIT,
        SOURCE_LEGACY,
        SOURCE_PIPELINE,
    )
    from app.services import transcript_versions

    newest = (await transcript_versions.list_for_session(db, session.id))[:2]
    was = transcript_relabel.as_text(before)
    current = session.transcript or ""
    edited = (
        bool(newest)
        and newest[0].source not in (SOURCE_PIPELINE, SOURCE_LEGACY)
        and current != was
    )
    after = await transcript_lines(db, session.id)
    text = (
        transcript_relabel.relabel(current, before, after)
        if edited
        else transcript_relabel.as_text(after)
    )
    now = datetime.now(timezone.utc)
    session.transcript = text
    session.transcript_updated_at = now
    last_was_naming = (
        len(newest) == 2
        and newest[0].source == SOURCE_GM_EDIT
        and newest[0].text == current
        and (
            not edited
            or transcript_relabel.only_speakers_differ(newest[1].text, current)
        )
    )
    if last_was_naming:
        newest[0].text = text
        newest[0].created_by = created_by_id
        newest[0].created_at = now
    else:
        await transcript_versions.record(
            db, session, source=SOURCE_GM_EDIT, created_by_id=created_by_id
        )
    return text


async def lines_to_voice(
    db: AsyncSession,
    session: Session,
    numbers: set[int],
    *,
    created_by_id: uuid.UUID | None,
) -> None:
    """Take the names off every line of these voices (#1610).

    For voices newly marked "More than one person" by a save for later: their
    lines start again as "Voice N", instead of keeping the name the whole voice
    had and passing for lines the GM named one by one.
    """
    from app.services.speaker_service import voice_label, voice_owner_id

    named = [
        r
        for r in await _rows(db, session.id)
        if r.voice_number in numbers
        and r.track_owner_id != voice_owner_id(r.voice_number)
    ]
    if not named:
        return
    before = await transcript_lines(db, session.id)
    for r in named:
        r.speaker_label = voice_label(r.voice_number)
        r.track_owner_id = voice_owner_id(r.voice_number)
    await db.flush()
    await rebuild_transcript(db, session, before, created_by_id=created_by_id)


async def apply_names(
    db: AsyncSession,
    session: Session,
    voices: list[SessionVoice],
    previous: dict[int, str | None],
    *,
    created_by_id: uuid.UUID | None,
) -> None:
    """Give every line of each voice the speaker its voice was named as, and
    rebuild the transcript.

    Starts from the voice a line came from (``transcript_segments.voice_number``),
    so naming again works from the same lines. A ``noise`` voice's lines are put
    aside on the voice (so naming it again brings them back) and leave the
    transcript. A voice that was ``several`` and still is keeps the names the GM
    gave its lines one by one, and the lines they took out one by one stay out.
    """
    from app.services import fact_suggestions
    from app.services.speaker_service import (
        GUEST_LABEL,
        GUEST_OWNER_ID,
        resolve_member_identities,
        voice_label,
        voice_owner_id,
    )

    rows = await _rows(db, session.id)
    before = await transcript_lines(db, session.id)
    erased = {
        str(n.get("member_user_id"))
        for n in (session.erasure_notes or [])
        if isinstance(n, dict) and n.get("member_user_id")
    }
    for voice in voices:
        # A voice named as a member who has since been erased is not named.
        if voice.assignment == "member" and str(voice.user_id) in erased:
            voice.assignment = None
            voice.user_id = None
    member_ids = [v.user_id for v in voices if v.assignment == "member" and v.user_id]
    identities = await resolve_member_identities(
        db, session.campaign_id, member_ids, session_id=session.id
    )
    by_voice: dict[int, list[TranscriptSegment]] = {}
    for row in rows:
        if row.voice_number is not None:
            by_voice.setdefault(row.voice_number, []).append(row)

    renumber = False
    for voice in voices:
        lines = by_voice.get(voice.number, [])
        kind = voice.assignment
        stashed = list(voice.removed_lines or [])
        if kind != "noise" and stashed and session.erasure_notes:
            # A member has been erased from this session: nothing put aside is
            # brought back, whoever it was (D94).
            voice.removed_lines = None
            stashed = []
        stay_out: list[dict] = []
        if kind == "several" and previous.get(voice.number) == "several":
            stay_out = [item for item in stashed if item.get("by_line")]
            stashed = [item for item in stashed if not item.get("by_line")]
        if kind != "noise" and stashed:
            for item in stashed:
                row = TranscriptSegment(
                    session_id=session.id,
                    seq=0,
                    track_owner_id=voice_owner_id(voice.number),
                    speaker_label=voice_label(voice.number),
                    start_seconds=item["start"],
                    end_seconds=item["end"],
                    text=item["text"],
                    words=item.get("words") or None,
                    voice_number=voice.number,
                )
                db.add(row)
                lines.append(row)
            voice.removed_lines = stay_out or None
            renumber = True
        if kind == "noise":
            if lines:
                voice.removed_lines = (voice.removed_lines or []) + [
                    stash_entry(r) for r in lines
                ]
                for r in lines:
                    await db.delete(r)
                renumber = True
            continue
        if kind == "several" and previous.get(voice.number) == "several":
            continue  # keep the names the GM gave these lines one by one
        for r in lines:
            if kind == "member" and voice.user_id in identities:
                ident = identities[voice.user_id]
                r.speaker_label = ident.label
                r.track_owner_id = ident.owner_id
            elif kind == "guest":
                r.speaker_label = GUEST_LABEL
                r.track_owner_id = GUEST_OWNER_ID
            else:  # several, or not named yet
                r.speaker_label = voice_label(voice.number)
                r.track_owner_id = voice_owner_id(voice.number)
    await db.flush()
    if renumber:
        await db.flush()
        remaining = list(
            (
                await db.execute(
                    select(TranscriptSegment).where(
                        TranscriptSegment.session_id == session.id
                    )
                )
            )
            .scalars()
            .all()
        )
        remaining.sort(
            key=lambda r: (r.start_seconds, r.track_owner_id, r.speaker_label)
        )
        # Linked fact suggestions name their quote's lines by ``seq``.
        await fact_suggestions.forget_transcript(db, [session.id])
        for i, r in enumerate(remaining):
            r.seq = i
        await db.flush()
    await rebuild_transcript(db, session, before, created_by_id=created_by_id)


async def next_part_seq(db: AsyncSession, session_id: uuid.UUID) -> int:
    top = await db.scalar(
        select(func.max(RoomRecordingPart.seq)).where(
            RoomRecordingPart.session_id == session_id
        )
    )
    return int(top or 0) + 1


async def clear_recording(db: AsyncSession, session: Session) -> None:
    """Forget a room recording that was never finished, or whose run failed."""
    await db.execute(
        delete(RoomRecordingPart).where(RoomRecordingPart.session_id == session.id)
    )
    await db.execute(delete(SessionVoice).where(SessionVoice.session_id == session.id))
    session.recording_source = None
    session.audio_file_path = None
    session.audio_processing_status = None
    session.audio_processing_error = None
    session.audio_processing_started_at = None
    # Both are written once per recording, and this one is gone: the next has
    # its own start and its own day of arrival (#1611).
    session.recording_t0 = None
    session.audio_received_at = None
    await asyncio.to_thread(remove_room_files, session.id)
