"""A session's audio on disk: what belongs to it, and deleting it for good.

A Discord recording is a directory named after its session. Recording the same
session again leaves the first directory where it is and writes ``-take2``,
``-take3`` and so on beside it (#1613), while the row's ``audio_file_path``
names only the newest. So "delete this session's audio" is a question about
the disk as well as the row, and this module is where it is answered (#1590).

``{audio_temp}/tests/`` belongs to Test the bot (D150) and nothing here ever
looks inside it.
"""

import enum
import logging
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.session import AudioProcessingStatus, Session
from app.retention import never_sent
from app.services import audio_path_service

logger = logging.getLogger(__name__)

TESTS_DIR = "tests"

_SESSION_DIR = re.compile(
    r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(?:-take\d+)?"
)


def session_id_of(directory_name: str) -> uuid.UUID | None:
    """The session a directory in the audio root was written for.

    ``None`` for a name the recording pipeline doesn't write, which is
    therefore not ours to delete.
    """
    match = _SESSION_DIR.fullmatch(directory_name)
    return uuid.UUID(match.group(1)) if match else None


def take_dirs(session_id: uuid.UUID) -> list[Path]:
    """Every directory holding a recording of this session, oldest take first."""
    root = audio_path_service.get_audio_root()
    candidates = [root / str(session_id), *sorted(root.glob(f"{session_id}-take*"))]
    return [d for d in candidates if d.is_dir() and session_id_of(d.name) == session_id]


def last_written(directory: Path) -> datetime:
    """When anything in *directory* last changed.

    The directory's own time says only when a file was added or removed, so a
    file still being written to in it is looked at as well.
    """
    newest = directory.stat().st_mtime
    for path in directory.rglob("*"):
        try:
            newest = max(newest, path.stat().st_mtime)
        except FileNotFoundError:  # removed while we were looking
            continue
    return datetime.fromtimestamp(newest, tz=timezone.utc)


class Deletion(enum.Enum):
    """What came of deleting a session's trashed audio."""

    deleted = "deleted"
    #: The row named no files, so there was nothing to delete.
    settled = "settled"
    #: The stored path is not one of ours. Nothing was touched on disk.
    quarantined = "quarantined"
    #: The disk refused. The row is as it was, and the next run tries again.
    failed = "failed"


def _deletable_path(raw_path: str) -> Path:
    """The path a row names, or ``ValueError`` if it must not be deleted."""
    path = audio_path_service.validate_audio_path(raw_path)
    inside = path.relative_to(audio_path_service.get_audio_root()).parts
    if not inside:
        raise ValueError("Audio path is the audio folder itself")
    if inside[0] == TESTS_DIR:
        raise ValueError("Audio path belongs to Test the bot")
    return path


#: What a recording's folder is called once its deletion has begun, so that one
#: the disk stopped half way can't be taken for a whole recording (#1591).
_GOING = ".deleting"


def _going(path: Path) -> Path:
    return path.with_name(path.name + _GOING)


def _remove_recording(path: Path) -> None:
    """Delete the audio a row names, or finish a deletion that was stopped."""
    going = _going(path)
    if going.exists():
        _remove(going)
    if path.is_dir():
        path.rename(going)
        path = going
    _remove(path)


def is_whole(raw_path: str) -> bool:
    """Whether the audio a row names is still there, with no deletion begun."""
    try:
        path = audio_path_service.validate_audio_path(raw_path)
    except ValueError:
        return False
    return path.exists() and not _going(path).exists()


def _remove(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=False)
    else:
        path.unlink(missing_ok=True)


def clear_trash_stamps(session: Session) -> None:
    """Forget a trip through the trash, its warning included.

    Without this the next trip would count as already warned about (#402,
    #1589).
    """
    session.audio_trashed_at = None
    session.audio_deletion_warned_at = None
    session.audio_trashed_by_id = None


async def delete_trashed(db: AsyncSession, session: Session) -> Deletion:
    """Delete a trashed session's audio from the disk and settle its row.

    The caller holds the row's lock and has checked that it is due.

    Every other take written before the audio went to the trash goes too, and
    goes first: a failure part way leaves the row still naming files, so the
    next run finishes the job. A take written *after* that is kept. It is a
    new recording the backend may not have been told about yet.

    Audio that never became a transcript takes its room recording rows with it
    (#1590): the names of uploaded files can be personal, and nothing else
    would ever remove them. Otherwise they go with the transcript.
    """
    trashed_at = session.audio_trashed_at
    outcome = Deletion.settled

    if session.audio_file_path:
        try:
            current = _deletable_path(session.audio_file_path)
        except ValueError as exc:
            logger.error(
                "Quarantined invalid audio path for session %s: %s", session.id, exc
            )
            session.audio_processing_status = AudioProcessingStatus.failed
            session.audio_processing_error = f"Invalid audio path quarantined: {exc}"
            session.audio_file_path = None
            clear_trash_stamps(session)
            return Deletion.quarantined

        try:
            for take in take_dirs(session.id):
                if take == current or trashed_at is None:
                    continue
                if last_written(take) <= trashed_at:
                    _remove(take)
            _remove_recording(current)
        except OSError as exc:
            logger.error("Failed to delete audio for session %s: %s", session.id, exc)
            return Deletion.failed
        outcome = Deletion.deleted

    if never_sent(session):
        # As if it had never been started, so the session can be recorded.
        session.audio_processing_status = None
        session.audio_file_path = None
        session.recording_source = None
        clear_trash_stamps(session)
        await forget_room_rows(db, session.id)
        return outcome

    session.audio_processing_status = AudioProcessingStatus.approved
    # When it went, for the session page's "Deleted on 12 June" (#730).
    if outcome is Deletion.deleted or session.audio_deleted_at is None:
        session.audio_deleted_at = datetime.now(timezone.utc)
    session.audio_file_path = None
    clear_trash_stamps(session)
    if session.transcript is None:
        await forget_room_rows(db, session.id)
    logger.info("Retention: audio %s for session=%s", outcome.value, session.id)
    return outcome


def settle_erased_room(session: Session) -> None:
    """After erasing somebody took a room recording's audio, which is one track
    of everybody: the session has no audio to process again (#1584).

    Left alone while any file would not go, or a run is reading it.
    """
    from app.services.room_recording import room_audio_files

    if (
        session.audio_processing_status == AudioProcessingStatus.processing
        or room_audio_files(session.id)
    ):
        return
    session.audio_processing_status = AudioProcessingStatus.approved
    session.audio_deleted_at = datetime.now(timezone.utc)
    session.audio_file_path = None
    clear_trash_stamps(session)


async def forget_room_rows(db: AsyncSession, session_id: uuid.UUID) -> None:
    """Delete what the database holds about a room recording: its voices, whose
    clips quote what was said, and its parts, which name the uploaded files."""
    from app.models.room_recording import RoomRecordingPart, SessionVoice

    await db.execute(delete(SessionVoice).where(SessionVoice.session_id == session_id))
    await db.execute(
        delete(RoomRecordingPart).where(RoomRecordingPart.session_id == session_id)
    )
