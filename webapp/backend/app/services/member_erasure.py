"""What an erasure and the recording pipeline have to agree on (#1582).

An erasure rewrites transcripts, versions and quotes; a recording being
transcribed is about to write new ones, from audio it read before the erasure.
Two erasures at once each append to the same notes. :func:`lock` puts them in
one order, and the functions here are what each side does while holding it.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from datetime import datetime
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.session import AudioProcessingStatus, Session
from app.services.audio_path_service import get_audio_root

logger = logging.getLogger(__name__)

#: The bot's capture files, before a recording is handed over:
#: ``{session}_{take}_{user}_raw.16k-mono.s16le``, and older names without the
#: take. The session and the Discord account are read from it.
_RAW_TRACK = re.compile(r"^([0-9a-fA-F-]{36})_(?:.*_)?([^_]+)_raw\.")


async def lock(db: AsyncSession, campaign_id) -> None:
    """Hold this campaign's erasure lock until the transaction ends."""
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"qb:erasure:{campaign_id}"},
    )


def _handed_over(session: Session) -> bool:
    return bool(session.audio_file_path)


def recordings_not_handed_over(sessions: list[Session]) -> dict[uuid.UUID, Path]:
    """The sessions with audio on the volume that the backend has not been told
    about, and the folder each one's converted tracks are (or will be) in.

    A recording under way, one whose upload failed, and one a crash cut short
    all look like this. The bot's test recordings (``tests/``) are nobody's
    session and are never looked at.
    """
    root = get_audio_root()
    waiting = {str(s.id): s for s in sessions if not _handed_over(s)}
    if not waiting:
        return {}
    try:
        names = [entry.name for entry in root.iterdir()]
    except OSError:
        return {}
    found: dict[uuid.UUID, Path] = {}
    for name in names:
        raw = _RAW_TRACK.match(name)
        session = waiting.get((raw.group(1) if raw else name).lower())
        if session is not None:
            found[session.id] = root / str(session.id)
    return found


def capture_tracks_left(
    sessions: list[Session],
    waiting: set[uuid.UUID],
    *,
    member_user_id,
    account: str | None,
    others: set[str],
) -> int:
    """How many of the *waiting* recordings still hold audio that is, or may
    be, this member's. The bot may be writing a capture track, so an erasure
    leaves it; a later run of the recording leaves it out.

    A track counts unless its account is one of *others*, the accounts linked
    to somebody else: it is under the member's account now or one they had
    before, or under one nobody has linked. With no account known, or a volume
    that can't be read, nothing says whose any of it is, so all of it counts.
    So does a room recording that still has audio: it is one track of everybody.
    """
    if account is None:
        return len(waiting)
    rooms = {s.id for s in sessions if s.id in waiting and s.recording_source == "room"}
    held = sum(_room_audio_left(session_id) for session_id in rooms)
    return held + _separate_tracks_left(
        sessions,
        waiting - rooms,
        member_user_id=member_user_id,
        account=account,
        others=others,
    )


def _room_audio_left(session_id: uuid.UUID) -> bool:
    from app.services.room_recording import room_audio_files

    try:
        return bool(room_audio_files(session_id))
    except OSError:
        return True


def _separate_tracks_left(
    sessions: list[Session],
    waiting: set[uuid.UUID],
    *,
    member_user_id,
    account: str,
    others: set[str],
) -> int:
    ids = {str(session_id) for session_id in waiting}
    try:
        names = [entry.name for entry in get_audio_root().iterdir()]
    except OSError:
        return len(ids)
    theirs = {str(account)}
    for session in sessions:
        for note in session.erasure_notes or ():
            if isinstance(note, dict) and note.get("member_user_id") == str(
                member_user_id
            ):
                used = [
                    note.get("discord_user_id"),
                    *(note.get("earlier_discord_user_ids") or ()),
                ]
                theirs.update(str(x) for x in used if x)
    found = set()
    for name in names:
        raw = _RAW_TRACK.match(name)
        if raw is None or raw.group(1).lower() not in ids:
            continue
        if raw.group(2) in theirs or raw.group(2) not in others:
            found.add(raw.group(1).lower())
    return len(found)


def awaiting_transcript(session: Session) -> bool:
    """Whether a run is, or will be, writing this session's transcript."""
    status = session.audio_processing_status
    if status == AudioProcessingStatus.processing:
        return True
    return status == AudioProcessingStatus.failed and not session.transcript


def add_note(
    session: Session,
    *,
    member_user_id,
    erased_at: datetime,
    discord_user_id: str | None,
    name_hashes: list[str],
    removed: bool,
) -> None:
    """Record on *session* that this member was erased.

    ``removed`` is whether anything was taken out of it. When nothing was, the
    note has no words: it is there only so that a recording still to be
    transcribed leaves them out, and nobody is shown it. A note this member
    already has is brought up to date where it can be, so an erasure that is
    tried again says so once.
    """
    day = erased_at.date().isoformat()
    note = {
        "member_user_id": str(member_user_id),
        "erased_at": erased_at.isoformat(),
        # What a later run of the recording (Process again, a retry) needs to
        # leave this member out, even after they have left the campaign and
        # their names can no longer be looked up (#1491): ids, and a keyed hash
        # of each name, never the name (#1377). Never sent to a browser either:
        # the session response passes on only the words and the date.
        "discord_user_id": discord_user_id,
        "speaker_name_hashes": sorted(name_hashes),
    }
    if removed:
        note["note"] = f"Contributions from a former member were removed on {day}"
    # A new list each time, so SQLAlchemy sees that the JSONB column changed.
    notes = list(session.erasure_notes or [])
    for index, old in enumerate(notes):
        if (
            not isinstance(old, dict)
            or old.get("member_user_id") != note["member_user_id"]
            # Written before #1491: it has nothing a later run can use.
            or "speaker_name_hashes" not in old
        ):
            continue
        said = old.get("note")
        if removed and said and not str(old.get("erased_at", "")).startswith(day):
            continue
        if said and not removed:
            note |= {"note": said, "erased_at": old.get("erased_at")}
        # An account they have since changed still names their older tracks.
        accounts = {
            *(old.get("earlier_discord_user_ids") or []),
            old.get("discord_user_id"),
        }
        note["discord_user_id"] = discord_user_id or old.get("discord_user_id")
        accounts -= {None, note["discord_user_id"]}
        if accounts:
            note["earlier_discord_user_ids"] = sorted(accounts)
        note["speaker_name_hashes"] = sorted(
            {*name_hashes, *(old["speaker_name_hashes"] or [])}
        )
        notes[index] = note
        break
    else:
        notes.append(note)
    session.erasure_notes = notes


def _speakers_in(directory: Path) -> dict:
    """A recording's ``speakers.json``: Discord account to name. Empty when it
    is missing or can't be read."""
    try:
        found = json.loads((directory / "speakers.json").read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def recorded_name(directory: Path, account: str) -> str | None:
    """What *account* was called in the Discord server when this was recorded:
    ``None`` when the recording doesn't list them, empty when it has no name."""
    speakers = _speakers_in(directory)
    if account not in speakers:
        return None
    name = speakers[account]
    return name.strip() if isinstance(name, str) else ""


def forget_recorded_name(directory: Path, account: str) -> bool:
    """Take *account* out of a recording's ``speakers.json``. Returns whether
    it is gone; never raises, so the caller can say what stayed (#1583)."""
    path = directory / "speakers.json"
    try:
        speakers = json.loads(path.read_text())
        if speakers.pop(account, None) is not None:
            path.write_text(json.dumps(speakers))
    except FileNotFoundError:
        return True
    except (OSError, ValueError, AttributeError) as exc:
        logger.warning(
            "An erased member's name could not be taken out of a recording: %s",
            type(exc).__name__,
        )
        return False
    return True


async def accounts_of_others(db: AsyncSession, member_user_id) -> set[str]:
    """The Discord accounts linked to anybody but this member."""
    from app.models.platform_link import PlatformLink, PlatformType

    return set(
        await db.scalars(
            select(PlatformLink.platform_user_id).where(
                PlatformLink.platform == PlatformType.discord,
                PlatformLink.verified_at.is_not(None),
                PlatformLink.user_id != member_user_id,
            )
        )
    )


def delete_files(files) -> tuple[int, int]:
    """Delete an erased member's audio. Returns how many files went and how
    many would not. Never raises: the caller says what stayed."""
    went = stayed = 0
    for path in files:
        try:
            Path(path).unlink()
            went += 1
        except FileNotFoundError:
            continue
        except OSError as exc:
            stayed += 1
            logger.warning(
                "An erased member's audio could not be deleted: %s",
                type(exc).__name__,
            )
    return went, stayed


async def tell_requester(
    db: AsyncSession, *, campaign_id, member_user_id, requester_id, complete: bool
) -> None:
    """Tell whoever asked for an erasure how it went. Never raises: the audit
    log already says."""
    from app.models.campaign import CampaignMember
    from app.models.notification import NotificationKind
    from app.services.notification_service import notify

    try:
        # An administrator need not be in the campaign, and a notification
        # naming a campaign is hidden from anyone outside it.
        inside = await db.get(CampaignMember, (campaign_id, requester_id))
        await notify(
            db,
            kind=(
                NotificationKind.erasure_finished
                if complete
                else NotificationKind.erasure_incomplete
            ),
            subject_type="membership",
            subject_id=member_user_id,
            recipients=[requester_id],
            campaign_id=campaign_id if inside is not None else None,
        )
        await db.commit()
    except Exception:
        logger.exception("Could not tell the person who asked about an erasure")
        await db.rollback()
