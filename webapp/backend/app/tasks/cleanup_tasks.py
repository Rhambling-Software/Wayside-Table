"""Trash, retention, backups and jobs that were lost.

The registered names still start with ``app.tasks.reminder_tasks``, where these
jobs used to live (#1669). A job already in the queue refers to them by name.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
import re as _re

from app.retention import AUDIO_DELETION_WARNING_LEAD_DAYS
from app.services import campaign_service, deletion_record
from app.services.bot_post_facts import session_facts
from app.services.bot_pubsub import session_url_extra
from app.tasks.celery_app import celery_app
from app.tasks.recording_tasks import _notify_gms_processing_failed


logger = logging.getLogger(__name__)


@celery_app.task(
    name="app.tasks.reminder_tasks.purge_trashed_lore_entries",
)
def purge_trashed_lore_entries() -> None:
    """Permanently delete wiki entries whose grace period has elapsed (#408).

    Runs daily via Celery Beat. This is the only place a lore entry is actually
    removed, and the only place its version history goes with it. Its picture
    and attached files go from the disk once that has committed (#1598).
    """
    import asyncio

    asyncio.run(_purge_trashed_lore_entries_async())


async def _purge_trashed_lore_entries_async() -> dict[str, int]:
    import logging
    from datetime import datetime as _dt2, timezone as _tz2

    from app.database import task_session
    from app.models.lore_entry import LoreEntry
    from app.services import audit_service, stored_files, trash_service
    from app.services.settings_service import get_trash_retention_days

    logger = logging.getLogger(__name__)
    counts = {"considered": 0, "purged": 0}
    files = []

    async with task_session() as db:
        retention_days = await get_trash_retention_days(db)
        now = _dt2.now(_tz2.utc)

        ids, counts["considered"] = await trash_service.due_ids(
            db, LoreEntry, retention_days, now
        )
        due = []
        for entry_id in ids:
            entry = await trash_service.lock_if_due(
                db, LoreEntry, entry_id, retention_days, now
            )
            if entry is None:
                continue
            files += await stored_files.files_of_page(db, entry)
            # Hard delete: the FK cascade takes the version history with it,
            # which is the whole point of having waited.
            await db.delete(entry)
            due.append(entry)
        if not due:
            return counts
        counts["purged"] = len(due)

        await audit_service.log_event(
            db,
            event="lore.trash_purged",
            description=(
                f"Permanently deleted {len(due)} wiki entr"
                f"{'y' if len(due) == 1 else 'ies'} past the {retention_days}-day "
                "grace period"
            ),
            actor_id=None,
            context={
                "purged": len(due),
                "retention_days": retention_days,
                # Titles, so the audit entry says what went. After this commit
                # they are the only record those entries ever existed.
                "titles": sorted(e.title for e in due)[:50],
            },
        )
        await db.commit()
        # After the commit, like a purged map's: a delete that failed must not
        # have removed the files of a page that is still there.
        for f in files:
            stored_files.remove_from_disk(f)
        logger.info(
            "purge_trashed_lore_entries: purged=%d considered=%d retention_days=%d",
            counts["purged"],
            counts["considered"],
            retention_days,
        )
    return counts


@celery_app.task(
    name="app.tasks.reminder_tasks.purge_trashed_maps",
)
def purge_trashed_maps() -> None:
    """Permanently delete maps and atlases whose grace period has elapsed
    (#1263), with their pictures and tiles on disk.

    Runs daily via Celery Beat, after the same grace the wiki bin keeps
    (``settings_service.get_trash_retention_days``).
    """
    import asyncio

    asyncio.run(_purge_trashed_maps_async())


async def _purge_trashed_maps_async() -> dict[str, int]:
    import logging
    from datetime import datetime as _dt3, timezone as _tz3

    from app.database import task_session
    from app.models.map import Atlas
    from app.services import audit_service, files_service, map_service
    from app.services.settings_service import get_trash_retention_days

    logger = logging.getLogger(__name__)
    counts = {"atlases": 0, "maps": 0}

    async with task_session() as db:
        retention_days = await get_trash_retention_days(db)
        rows, files = await map_service.purge_trashed(
            db, retention_days, _dt3.now(_tz3.utc)
        )
        if not rows:
            return counts
        atlases = [r for r in rows if isinstance(r, Atlas)]
        counts["atlases"] = len(atlases)
        counts["maps"] = len(files)
        await audit_service.log_event(
            db,
            event="map.trash_purged",
            description=(
                f"Permanently deleted {counts['atlases']} atlas(es) and "
                f"{counts['maps']} map(s) past the {retention_days}-day grace period"
            ),
            actor_id=None,
            context={
                "atlases": counts["atlases"],
                "maps": counts["maps"],
                "retention_days": retention_days,
                "names": sorted(r.name for r in rows)[:50],
            },
        )
        await db.commit()

    # Files go after the commit: a failed delete must not leave rows that
    # point at a picture already removed. A directory that stays is for the
    # orphan sweep.
    for campaign_id, map_id in files:
        files_service.remove_map_files(campaign_id, map_id)
    logger.info(
        "purge_trashed_maps: atlases=%d maps=%d retention_days=%d",
        counts["atlases"],
        counts["maps"],
        retention_days,
    )
    return counts


@celery_app.task(
    name="app.tasks.reminder_tasks.purge_trashed_campaigns",
)
def purge_trashed_campaigns() -> None:
    """Permanently delete campaigns whose grace period has elapsed (#405).

    Runs daily via Celery Beat. This is the only place the cascade that used
    to sit behind a browser `confirm()` actually happens.
    """
    import asyncio

    asyncio.run(_purge_trashed_campaigns_async())


async def _purge_trashed_campaigns_async() -> dict[str, int]:
    """One campaign at a time, each saved before the next (#1588).

    Purging a large campaign takes a while. In one transaction, a campaign
    restored while an earlier one was going was purged anyway, and one failure
    undid them all.
    """
    import logging
    from datetime import datetime as _dt3, timezone as _tz3

    from app.database import task_session
    from app.models.campaign import Campaign as _Campaign
    from app.services import (
        audit_service,
        campaign_service,
        files_service,
        trash_service,
    )
    from app.services.settings_service import get_trash_retention_days

    logger = logging.getLogger(__name__)
    counts = {"considered": 0, "purged": 0}

    async with task_session() as db:
        retention_days = await get_trash_retention_days(db)
        now = _dt3.now(_tz3.utc)
        ids, counts["considered"] = await trash_service.due_ids(
            db, _Campaign, retention_days, now
        )
        await db.commit()

        for campaign_id in ids:
            try:
                campaign = await trash_service.lock_if_due(
                    db, _Campaign, campaign_id, retention_days, now
                )
                if campaign is None:
                    await db.rollback()
                    continue
                # The name first: after this commit the audit row is the only
                # record that the campaign, and every session, transcript and
                # wiki entry under it, ever existed.
                name = campaign.name
                await campaign_service.purge_campaign(db, campaign)
                await audit_service.log_event(
                    db,
                    event="campaign.trash_purged",
                    description=(
                        "Permanently deleted 1 campaign past the "
                        f"{retention_days}-day grace period"
                    ),
                    actor_id=None,
                    context={
                        "purged": 1,
                        "retention_days": retention_days,
                        "campaign_names": [name],
                    },
                )
                await db.commit()
            except Exception:
                await db.rollback()
                logger.exception(
                    "purge_trashed_campaigns: campaign=%s could not be purged; it "
                    "is tried again on the next run",
                    campaign_id,
                )
                continue
            counts["purged"] += 1
            # Files go only after the delete has committed: a purge that failed
            # must not have lost them. Nothing else removes them (#1075).
            try:
                files_service.remove_purged_campaign_media(campaign_id)
            except Exception:
                logger.exception(
                    "purge_trashed_campaigns: files of campaign=%s could not be "
                    "removed; the orphan sweep takes them",
                    campaign_id,
                )
        if ids:
            logger.info(
                "purge_trashed_campaigns: purged=%d considered=%d retention_days=%d",
                counts["purged"],
                counts["considered"],
                retention_days,
            )
    return counts


# How long an unreferenced audio directory must sit before it is removed
# (#406). Generous on purpose: the cost of waiting a week is disk, and the cost
# of being wrong is a recording nobody can ever get back. It also has to clear
# any window in which a directory legitimately exists without a row pointing at
# it — the bot creates the directory before the backend records the path.
AUDIO_ORPHAN_GRACE_DAYS = 7


@celery_app.task(
    name="app.tasks.reminder_tasks.reconcile_audio_directories",
)
def reconcile_audio_directories() -> None:
    """Remove audio directories no session refers to any more (#406).

    Also a recording's leftover takes (#1590): a session whose audio was
    deleted, with an earlier take of it still on disk.

    Neither existing sweep can see these. The backend's retention passes
    iterate database rows, so a directory whose row is gone is invisible to
    them by construction; the bot's startup sweep deliberately skips anything
    marked handed-off, "regardless of age". A hard-deleted campaign therefore
    leaves its recordings on the volume forever.
    """
    import asyncio

    asyncio.run(_reconcile_audio_directories_async())


async def _reconcile_audio_directories_async(
    grace_days: int = AUDIO_ORPHAN_GRACE_DAYS,
) -> dict[str, int]:
    """Return counts of what was examined and removed. Separated for testing."""
    import logging
    import shutil
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import select

    from app.database import task_session
    from app.models.room_recording import RoomRecordingPart
    from app.models.session import AudioProcessingStatus, Session
    from app.services import audio_files, audit_service
    from app.services.audio_path_service import get_audio_root

    logger = logging.getLogger(__name__)
    counts = {"examined": 0, "orphaned": 0, "removed": 0, "too_new": 0}

    root = get_audio_root()
    if not root.is_dir():
        return counts

    directories = [d for d in root.iterdir() if d.is_dir()]
    counts["examined"] = len(directories)
    if not directories:
        return counts

    async with task_session() as db:
        known = set((await db.execute(select(Session.id))).scalars().all())
        # Sessions whose audio is gone, and when it went: what is still on disk
        # from before then is a take the deletion missed (#1590). Not one with
        # room recording parts, whose directory those rows describe.
        deleted_at = dict(
            (
                await db.execute(
                    select(Session.id, Session.audio_deleted_at).where(
                        Session.audio_deleted_at.is_not(None),
                        Session.audio_file_path.is_(None),
                        Session.audio_processing_status
                        == AudioProcessingStatus.approved,
                        ~select(RoomRecordingPart.id)
                        .where(RoomRecordingPart.session_id == Session.id)
                        .exists(),
                    )
                )
            )
            .tuples()
            .all()
        )

        # The safety invariant, and the reason this task is written the way it
        # is. "Delete everything not in the database" deletes *everything* the
        # moment that set comes back empty — a failed query, a half-migrated
        # schema, a database pointed at the wrong host. #399 is the same shape:
        # a sweep whose premise ("the backend never received this") was simply
        # false, deleting real recordings with total confidence.
        #
        # An installation with directories on disk and no sessions at all is
        # not a state worth acting on automatically. Refuse and say so.
        if not known:
            logger.error(
                "reconcile_audio_directories: %d audio directories on disk but "
                "the sessions table is empty. Refusing to delete anything — "
                "this looks like a database problem, not %d orphans.",
                len(directories),
                len(directories),
            )
            return counts

        cutoff = datetime.now(timezone.utc) - timedelta(days=grace_days)
        removed_paths: list[str] = []

        for directory in directories:
            # The directory name is the session id the bot wrote it for, with
            # a suffix for a later take. Any other name was not created by this
            # pipeline, so it is not ours to delete.
            session_id = audio_files.session_id_of(directory.name)
            if session_id is None:
                logger.info(
                    "reconcile_audio_directories: ignoring non-session directory %s",
                    directory.name,
                )
                continue

            if session_id in known and session_id not in deleted_at:
                continue

            # mtime, not ctime: a directory being written to right now is
            # recent by either measure, but mtime also covers a long recording
            # whose directory was created hours before it finished.
            written = audio_files.last_written(directory)
            if session_id in known and written > deleted_at[session_id]:
                continue  # recorded since: a new recording, not a leftover

            counts["orphaned"] += 1
            if written > cutoff:
                counts["too_new"] += 1
                continue

            try:
                shutil.rmtree(directory, ignore_errors=False)
            except Exception as exc:
                logger.error(
                    "reconcile_audio_directories: could not remove %s: %s",
                    directory,
                    exc,
                )
                continue

            counts["removed"] += 1
            removed_paths.append(directory.name)

        if counts["removed"]:
            # Auditable, as the issue asks. Directory names only, which are
            # session ids and take numbers, not content.
            await audit_service.log_event(
                db,
                event="audio.orphans_reconciled",
                description=(
                    f"Removed {counts['removed']} audio directory(ies) no "
                    f"session refers to, unchanged for more than {grace_days} day(s)"
                ),
                context={"session_ids": removed_paths},
            )
            await db.commit()
            logger.info(
                "reconcile_audio_directories: removed %d orphan(s); %d still "
                "inside the %d-day grace",
                counts["removed"],
                counts["too_new"],
                grace_days,
            )

    return counts


@celery_app.task(
    name="app.tasks.reminder_tasks.sweep_recording_tests",
)
def sweep_recording_tests() -> None:
    """Settle lost tests and forget unkept results (D124, D150).

    A test the bot never handed over (it crashed mid-test: startup recovery
    ignores ``audio_temp/tests/`` on purpose) or whose worker was lost is marked
    ``failed``; an unkept run older than a day is deleted, for a page that was
    never closed; any finished run's leftover audio is removed.
    """
    import asyncio

    asyncio.run(_sweep_recording_tests_async())


async def _sweep_recording_tests_async() -> dict[str, int]:
    from app import database
    from app.services import recording_test_service

    async with database.task_session() as db:
        return await recording_test_service.sweep(db)


@celery_app.task(
    name="app.tasks.reminder_tasks.check_bot_event_stream",
)
def check_bot_event_stream() -> None:
    """Sample whether bot events are ageing out unread (#415).

    The gauge exists so an operator can size ``bot_events_maxlen`` from
    evidence instead of guessing, and a gauge nobody writes to reads as zero
    forever — which is indistinguishable from "no loss" and would be the more
    dangerous of the two answers.
    """
    import asyncio

    asyncio.run(_check_bot_event_stream_async())


async def _check_bot_event_stream_async() -> int | None:
    """Return the observed unread-trim count, or None when unknown."""
    import logging

    from app.metrics import bot_events_trimmed_unread_total
    from app.services.bot_pubsub import detect_unread_trim

    logger = logging.getLogger(__name__)
    trimmed = await detect_unread_trim()

    if trimmed is None:
        # Nothing to compare — no stream, no consumer group, or an empty
        # stream. Deliberately leaves the gauge alone rather than publishing a
        # reassuring zero it has not earned.
        return None

    bot_events_trimmed_unread_total.set(trimmed)
    if trimmed:
        logger.warning(
            "Bot event stream is trimming unread entries (~%d lost). The stream "
            "is the durable delivery path, so these are gone. Raise "
            "BOT_EVENTS_MAXLEN for this deployment's volume.",
            trimmed,
        )
    return trimmed


@celery_app.task(
    name="app.tasks.reminder_tasks.warn_before_audio_deletion",
)
def warn_before_audio_deletion() -> None:
    """Tell the GM before retention removes a recording for good (#402).

    Runs daily via Celery Beat. Idempotent per trip through the trash: the
    ``audio_deletion_warned_at`` marker stops a daily re-announcement, which
    would train a GM to ignore precisely the message they must not ignore.

    A transcript in the bin is warned about by the same task, on the same lead
    and to the same people (#680), with ``transcript_deletion_warned_at`` as
    its marker. A session whose recording and transcript are both due gets one
    warning that names both. Only the recording's warning can reach a Discord
    channel, as it always could; a transcript's is the GMs' bell (and whatever
    their own notification settings send on from it).
    """
    import asyncio

    asyncio.run(_warn_before_audio_deletion_async())


async def _warn_before_audio_deletion_async(
    lead_days: int = AUDIO_DELETION_WARNING_LEAD_DAYS,
) -> int:
    """Return the number of warnings sent, one per session. Separated for testing.

    One session at a time, saved before anything is posted (#1589). Nothing is
    deleted without its warning, so a session that can't be warned about must
    not stop the others from being warned: it is logged, and tried again
    tomorrow.
    """
    import logging
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import and_, or_, select

    from app.database import task_session
    from app.models.session import AudioProcessingStatus, Session
    from app.services import audit_service, settings_service
    from app.services.bot_pubsub import publish_bot_event_async

    logger = logging.getLogger(__name__)
    sent = 0
    recordings_warned = 0
    transcripts_warned = 0

    async with task_session() as db:
        retention_days = await settings_service.get_audio_trash_retention_days(db)
        horizon = datetime.now(timezone.utc) + timedelta(days=lead_days)
        candidate_ids = (
            (
                await db.execute(
                    select(Session.id).where(
                        or_(
                            and_(
                                Session.audio_processing_status
                                == AudioProcessingStatus.trashed,
                                Session.audio_trashed_at.isnot(None),
                                Session.audio_deletion_warned_at.is_(None),
                                # With no files there is nothing to keep: the
                                # sweep only settles the row (#1590).
                                Session.audio_file_path.isnot(None),
                            ),
                            and_(
                                Session.transcript_trashed_at.isnot(None),
                                Session.transcript.isnot(None),
                                Session.transcript_deletion_warned_at.is_(None),
                            ),
                        )
                    )
                )
            )
            .scalars()
            .all()
        )

        for session_id in candidate_ids:
            try:
                async with db.begin_nested():
                    warned = await _warn_about_session(
                        db, session_id, retention_days, horizon
                    )
                await db.commit()
            except Exception:
                await db.rollback()
                logger.exception(
                    "warn_before_audio_deletion: session=%s could not be warned "
                    "about; nothing of it is deleted, and it is tried again on "
                    "the next run",
                    session_id,
                )
                continue
            if warned is None:
                continue
            sent += 1
            recordings_warned += warned.recording
            transcripts_warned += warned.transcript
            if warned.channel_event is None:
                logger.info(
                    "warn_before_audio_deletion: session %s warned in the GMs' "
                    "bell, no channel post",
                    session_id,
                )
                continue
            try:
                await publish_bot_event_async(warned.channel_event)
            except Exception as exc:
                logger.warning(
                    "warn_before_audio_deletion: notify failed (session=%s): %s",
                    session_id,
                    exc,
                )

        if sent:
            await audit_service.log_event(
                db,
                event="audio.deletion_warned",
                description=(
                    f"Warned about {recordings_warned} recording(s) and "
                    f"{transcripts_warned} transcript(s) due for permanent "
                    f"deletion within {lead_days} day(s)"
                ),
            )
        await db.commit()

    return sent


@dataclass(frozen=True)
class _DeletionWarning:
    """What one session's warning covered, and its channel post if it has one."""

    recording: bool
    transcript: bool
    channel_event: dict | None


async def _warn_about_session(
    db, session_id, retention_days: int, horizon: datetime
) -> _DeletionWarning | None:
    """Warn the GMs about one session, or ``None`` when nothing of it is due.

    A recording and a transcript that are both due get one warning that names
    both (#680): the bell's sentence reads the two markers stamped here.
    """
    from app import retention as retention_rules
    from app.models.notification import NotificationKind
    from app.models.session import AudioProcessingStatus, Session
    from app.services import (
        notification_service,
        notification_settings_service,
        settings_service,
        trash_service,
    )

    # Locked, so a restore can't land between the check and the marker.
    session = await trash_service.lock_row(db, Session, session_id)
    if session is None:
        return None
    # Before anything is marked: what a campaign in the trash holds is neither
    # deleted nor warned about, and the one warning must still be there to send
    # once it is restored (#1589).
    campaign = await campaign_service.get_live_campaign(db, session.campaign_id)
    if campaign is None or campaign.read_only_since is not None:
        return None

    # Computed by the same helper the countdown uses, so what the GM is told
    # matches when the sweep actually fires (app/retention.py).
    audio_at = retention_rules.permanent_deletion_at(session, retention_days)
    recording = (
        session.audio_processing_status == AudioProcessingStatus.trashed
        and bool(session.audio_file_path)
        and session.audio_deletion_warned_at is None
        and audio_at is not None
        and audio_at <= horizon
    )

    # Only a transcript the sweep would really destroy: not one a run is in
    # flight on, and not one the campaign's window no longer reaches — the
    # sweep lets that one out of the bin instead, and "will be deleted soon"
    # about it would be untrue.
    transcript_at = retention_rules.transcript_permanent_deletion_at(
        session, retention_days
    )
    transcript = (
        session.transcript is not None
        and session.transcript_deletion_warned_at is None
        and transcript_at is not None
        and transcript_at <= horizon
        and not retention_rules.in_flight(session)
        and retention_rules.transcript_window_elapsed(
            session,
            await settings_service.get_effective_retention(db, campaign),
            retention_rules.retention_now(),
        )
    )
    if not recording and not transcript:
        return None

    # Saved before anything is published, not after. A publish that fails is
    # retried by the stream; a publish that succeeds while the marker write
    # fails would re-announce tomorrow, and the whole point of the marker is
    # that this message stays rare enough to be read.
    warned_at = datetime.now(timezone.utc)
    if recording:
        session.audio_deletion_warned_at = warned_at
    if transcript:
        session.transcript_deletion_warned_at = warned_at

    # The GMs' bell first, delivered by DM or email per their own settings
    # (D151, #736). With or without Discord.
    await notification_service.notify_campaign(
        db,
        kind=NotificationKind.audio_deletion_pending,
        campaign_id=campaign.id,
        subject_type="session",
        subject_id=session.id,
        gm_only=True,
    )

    # The channel only for a recording, and only when no GM can be told
    # privately (D151): it is the whole table, and only a GM can keep it.
    channel_event = None
    if (
        recording
        and campaign.guild_id
        and campaign.notification_channel_id
        and not await notification_settings_service.gms_reachable_by_dm(db, campaign.id)
    ):
        # Worked out again: a warning that goes out late moves the date.
        deletion_at = retention_rules.permanent_deletion_at(session, retention_days)
        channel_event = {
            "event_type": "audio_deletion_pending",
            "session_id": str(session.id),
            "guild_id": campaign.guild_id,
            "channel_id": campaign.notification_channel_id,
            "extra": {
                **session_facts(session, campaign),
                "campaign_name": campaign.name,
                "deletion_at": deletion_at.isoformat(),
                # The failed case is the one where this audio is the only copy
                # of anything, so the bot can say so rather than making the GM
                # work it out.
                "processing_failed": bool(session.audio_processing_error),
                **session_url_extra(session.id),
            },
        }
    return _DeletionWarning(recording, transcript, channel_event)


@celery_app.task(
    name="app.tasks.reminder_tasks.enforce_retention",
)
def enforce_retention() -> None:
    """Enforce configured audio & transcript retention policies.

    Runs daily via Celery Beat. Idempotent and state-driven: rows already at
    their terminal state are skipped, so a re-run deletes nothing further and
    writes no duplicate audit entry. The only task that deletes trashed audio.
    """
    import asyncio

    asyncio.run(_enforce_retention_async())


# What the nightly retention sweep counts, for its audit entry and its log line.
_RETENTION_COUNTS = (
    "audio_dirs",
    # A stored path that is not ours, set aside instead of deleted (#1590).
    "audio_quarantined",
    # Trashed with no files to delete, or with no date to count from.
    "audio_settled",
    "audio_trashed",
    "transcripts_trashed",
    "transcripts_released",
    # Destroyed for good — the name it has always had here.
    "transcripts_cleared",
    "cache_rows",
)


async def _sweep_trashed_audio(db, campaign_id, now, trash_days) -> dict[str, int]:
    """Pass 1: delete one campaign's trashed recordings whose grace is over.

    Each row is locked and read again just before its files go (#1588), so
    audio an administrator restored a moment ago is left alone.
    """
    from sqlalchemy import select

    from app import retention as retention_rules
    from app.models.session import AudioProcessingStatus, Session
    from app.services import audio_files, trash_service

    counted_as = {
        audio_files.Deletion.deleted: "audio_dirs",
        audio_files.Deletion.settled: "audio_settled",
        audio_files.Deletion.quarantined: "audio_quarantined",
    }
    done = dict.fromkeys(_RETENTION_COUNTS, 0)
    trashed_ids = (
        (
            await db.execute(
                select(Session.id).where(
                    Session.campaign_id == campaign_id,
                    Session.audio_processing_status == AudioProcessingStatus.trashed,
                )
            )
        )
        .scalars()
        .all()
    )
    for session_id in trashed_ids:
        session = await trash_service.lock_row(db, Session, session_id)
        if (
            session is None
            or session.audio_processing_status != AudioProcessingStatus.trashed
        ):
            continue
        if session.audio_file_path:
            if session.audio_trashed_at is None:
                # No date to count from, so its grace starts tonight. Without
                # one it would never end (#1590).
                session.audio_trashed_at = now
                done["audio_settled"] += 1
                continue
            if not retention_rules.audio_deletion_due(session, trash_days, now):
                continue
        outcome = await audio_files.delete_trashed(db, session)
        if outcome in counted_as:
            done[counted_as[outcome]] += 1
    return done


async def _sweep_retention_windows(
    db, campaign_id, policy, now, trash_days, logger
) -> dict[str, int]:
    """Passes 2 to 4: what one campaign's effective *policy* bins and destroys.

    Each row is locked and asked again before it is changed (#1588): a restore,
    an approval or a new run may have been saved since it was selected.
    """
    from sqlalchemy import delete, select

    from app import retention as retention_rules
    from app.models.lore_extract_cache import LoreExtractCache
    from app.models.session import AudioProcessingStatus, Session
    from app.models.transcript_segment import TranscriptSegment
    from app.services import audio_files, trash_service
    from app.services import room_recording as room_recording_service

    done = dict.fromkeys(_RETENTION_COUNTS, 0)

    async def policy_for(_campaign_id):
        return policy

    # ── 2 and 4: what the policy windows catch (#778) ─────────────────────────
    # Decided by `retention.select_retention_catch` and nothing else, the
    # same function the campaign's retention preview calls with the policy
    # a GM has typed — so the sentence a GM confirms before shortening a
    # window is this pass's own selection, not a second copy of it.
    #
    # Selected before pass 3, which only ever touches transcripts that are
    # already in the bin — which this selection never holds — so selecting
    # both sides here decides exactly what selecting each just before its own
    # loop would.
    catch = await retention_rules.select_retention_catch(
        db, now=now, policy_for=policy_for, campaign_id=campaign_id
    )

    # ── 2. Audio: policy-driven, anchored on first processing (#791) ──────
    # retain_days bins N days after processing REGARDLESS of approval state
    # (fixes never-approved hoarding). trash_after_approval reaches here
    # only for audio the approval endpoint did not already trash: an
    # already-approved recording (approved under another mode, or approved
    # since the sweep last ran) goes at once, with no window (#834); a
    # successfully transcribed recording nobody has approved yet stays until
    # the instance's limit in days, if it sets one (D414). A failed run
    # keeps the N-day window as a debug grace, so it can still be
    # reprocessed. retain_indefinitely never bins. Trashed audio is pass
    # 1's (#427); see `retention.audio_window_catches` for why.
    #
    # An in-person recording nobody finished is caught here as well (#1590).
    # It has no path yet, so it is given the one Finish would have: from then
    # on it is trashed audio like any other, with a warning and a grace.
    caught_audio = [session.id for session in catch.audio]
    caught_transcripts = [session.id for session in catch.transcripts]
    for session_id in caught_audio:
        session = await trash_service.lock_row(db, Session, session_id)
        if session is None or not await retention_rules.audio_is_caught(
            db, session, policy, now
        ):
            continue
        if not session.audio_file_path:
            session.recording_source = "room"
            session.audio_file_path = str(
                room_recording_service.session_dir(session.id)
            )
        # Trash, do not delete (#427). Every mode reaches deletion via the
        # trash and its grace, so a retention window expiring is never
        # itself destructive — pass 1 removes the bytes once the grace has
        # also elapsed. The effective lifetime of audio under retain_days
        # is therefore N days + the trash grace, which is the point: an
        # expiring window should give the GM a last chance to notice, not
        # delete the only copy on a Beat tick.
        session.audio_processing_status = AudioProcessingStatus.trashed
        audio_files.clear_trash_stamps(session)
        session.audio_trashed_at = now
        done["audio_trashed"] += 1
        logger.info(
            "Retention: window elapsed, audio moved to trash for "
            "session=%s (mode=%s, window=%dd, limit=%s)",
            session.id,
            policy["audio_mode"],
            policy["audio_days"],
            policy.get("audio_cap_days"),
        )

    # ── 3. Transcript: the bin's grace (#680) ─────────────────────────────
    # Every transcript already in the bin, before pass 4 adds tonight's.
    # Three outcomes, and the first two destroy nothing:
    #
    # - **Left alone** — a run is in flight on it (#791). A campaign in
    #   the trash never gets here (#405).
    # - **Let out** — its campaign's window no longer reaches it. The only
    #   way into this bin is the window, so a GM who shortened it by
    #   mistake and put it back gets every transcript back without having
    #   to restore them one by one, and nothing is destroyed under a
    #   policy that says to keep it. Audio has no such rule because audio
    #   reaches its bin by other roads as well (a GM's approval).
    # - **Destroyed** — the window still reaches it, the grace has passed and
    #   its GMs were warned (#1589). The same grace as audio's, `audio_trash_retention_days`.
    #   This is what pass 3 used to do on the first tick: NULL the text
    #   (the FTS tsvector clears with it), delete the structured rows, and
    #   purge the session's LoreExtractCache. Summaries, highlights and
    #   wiki entries are untouched.
    binned_ids = (
        (
            await db.execute(
                select(Session.id).where(
                    Session.campaign_id == campaign_id,
                    Session.transcript_trashed_at.isnot(None),
                )
            )
        )
        .scalars()
        .all()
    )
    for session_id in binned_ids:
        session = await trash_service.lock_row(db, Session, session_id)
        if session is None or not retention_rules.transcript_in_bin(session):
            continue
        if retention_rules.in_flight(session):
            continue
        if not retention_rules.transcript_window_elapsed(session, policy, now):
            # Also the way out for a stamp with no transcript under it,
            # which nothing writes but which would otherwise sit for ever.
            session.transcript_trashed_at = None
            session.transcript_deletion_warned_at = None
            if session.transcript is not None:
                done["transcripts_released"] += 1
                logger.info(
                    "Retention: window no longer reaches it, transcript let "
                    "out of the bin for session=%s",
                    session.id,
                )
            continue
        if not retention_rules.transcript_deletion_due(session, trash_days, now):
            continue
        session.transcript = None
        session.transcript_trashed_at = None
        session.transcript_deletion_warned_at = None
        done["transcripts_cleared"] += 1
        # The structured rows hold the same words as the column (#335), so
        # clearing only the column would leave the transcript intact in the
        # place the pipeline actually reads from.
        await db.execute(
            delete(TranscriptSegment).where(TranscriptSegment.session_id == session.id)
        )
        # And so do its versions (#1491): retention removes them with it.
        from app.services import transcript_versions as _transcript_versions

        await _transcript_versions.delete_all(db, session.id)
        # A room recording's voices hold words too (#1541): their clips' text
        # and the lines a "noise" voice put aside. And a file's own name can be
        # personal.
        await audio_files.forget_room_rows(db, session.id)
        result = await db.execute(
            delete(LoreExtractCache).where(LoreExtractCache.session_id == session.id)
        )
        done["cache_rows"] += result.rowcount or 0
        # Facts the session may have changed (#1280) quote the transcript:
        # the waiting ones go, the decided ones lose their quote.
        from app.services import fact_suggestions as _facts

        await _facts.forget_transcript(db, [session.id])
        logger.info(
            "Retention: bin grace elapsed, transcript deleted for session=%s",
            session.id,
        )

    # ── 4. Transcript: retain_months expiry ───────────────────────────────
    # Bin, do not destroy (#680) — what pass 2 does for audio, for the
    # same reason: a window expiring should give the GM a last chance to
    # notice, not delete the only record of what was said on a Beat tick.
    # The words stay where they are; the stamp is what every reader checks
    # (`retention.readable_transcript`). The effective lifetime of a
    # transcript under retain_months is therefore N months + the bin's
    # grace. `catch.transcripts` never holds one that is already in the
    # bin, so the grace is stamped once and is not restarted nightly.
    for session_id in caught_transcripts:
        session = await trash_service.lock_row(db, Session, session_id)
        if session is None or not retention_rules.transcript_window_catches(
            session, policy, now
        ):
            continue
        session.transcript_trashed_at = now
        session.transcript_deletion_warned_at = None
        done["transcripts_trashed"] += 1
        logger.info(
            "Retention: window elapsed, transcript moved to the bin for session=%s",
            session.id,
        )

    return done


async def _enforce_retention_async() -> None:
    """Run the sweep one campaign at a time, saving after each (#1587).

    It used to be one transaction over every campaign, so an error in one lost
    the whole night's work, every night, after files had already been deleted.
    Now a campaign that fails is logged, counted and left for the next run, and
    the others are finished. Deleting trashed files is saved on its own, before
    anything else can fail, so a row doesn't go on naming files that are gone.
    """
    import logging

    from sqlalchemy import select

    from app import retention as retention_rules
    from app.database import task_session
    from app.models.campaign import Campaign
    from app.services import audit_service
    from app.services.settings_service import (
        get_audio_trash_retention_days,
        get_effective_retention,
    )

    logger = logging.getLogger(__name__)
    # Read through the module, not imported by name, so a test can pin the
    # clock the preview reads for the sweep as well (#778).
    now = retention_rules.retention_now()
    totals = dict.fromkeys(_RETENTION_COUNTS, 0)
    failed = 0

    async with task_session() as db:
        trash_days = await get_audio_trash_retention_days(db)

        # A campaign in the trash can still be restored whole (#405), so
        # nothing may delete its audio or its transcripts while it waits. The
        # purge takes the campaign and everything under it in one go, or the
        # GM restores it intact.
        campaign_ids = (
            (
                await db.execute(
                    select(Campaign.id).where(
                        Campaign.deleted_at.is_(None),
                        # Nor while it is read-only (#1143).
                        Campaign.read_only_since.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        await db.commit()

        async def expired_files(campaign):
            return await _sweep_trashed_audio(db, campaign.id, now, trash_days)

        async def windows(campaign):
            policy = await get_effective_retention(db, campaign)
            return await _sweep_retention_windows(
                db, campaign.id, policy, now, trash_days, logger
            )

        for campaign_id in campaign_ids:
            for step in (expired_files, windows):
                try:
                    async with db.begin_nested():
                        # Read again each time: it may have gone to the trash
                        # while the campaigns before it were being swept.
                        campaign = await db.get(
                            Campaign, campaign_id, populate_existing=True
                        )
                        if (
                            campaign is None
                            or campaign.deleted_at is not None
                            or campaign.read_only_since is not None
                        ):
                            break
                        done = await step(campaign)
                    await db.commit()
                except Exception:
                    await db.rollback()
                    failed += 1
                    logger.exception(
                        "Retention: campaign=%s could not be swept; it is tried "
                        "again on the next run",
                        campaign_id,
                    )
                    break
                for key, count in done.items():
                    totals[key] += count

        if not failed and not any(totals.values()):
            logger.info("enforce_retention: nothing to do")
            return

        # Single audit entry per run that changed anything — counts only,
        # never any transcript text. Trashing is recorded separately from
        # deleting: one is recoverable and the other is not, and an audit
        # log that conflates them cannot answer "when did we lose this".
        description = (
            f"Retention sweep deleted {totals['audio_dirs']} audio dir(s), moved "
            f"{totals['audio_trashed']} to trash, moved "
            f"{totals['transcripts_trashed']} transcript(s) to the bin, let "
            f"{totals['transcripts_released']} back out, deleted "
            f"{totals['transcripts_cleared']} transcript(s), purged "
            f"{totals['cache_rows']} lore-extract cache row(s)"
        )
        if totals["audio_quarantined"]:
            description += (
                f". {totals['audio_quarantined']} audio path(s) were not valid "
                "and were set aside"
            )
        if totals["audio_settled"]:
            description += (
                f". {totals['audio_settled']} trashed recording(s) with no files "
                "or no date were put right"
            )
        if failed:
            description += f". {failed} campaign(s) could not be swept"
        await audit_service.log_event(
            db,
            event="retention.enforced",
            description=description,
            context={**totals, "campaigns_failed": failed},
        )
        await db.commit()
        logger.info(
            "enforce_retention: %s campaigns_failed=%d",
            " ".join(f"{key}={count}" for key, count in totals.items()),
            failed,
        )


# ── Audit log pruning ────────────────────────────────────────────────────────


@celery_app.task(
    name="app.tasks.reminder_tasks.prune_audit_log",
)
def prune_audit_log() -> None:
    """Hard-delete audit_logs rows older than the configured retention window.

    Runs monthly via Celery Beat.  Reads the retention period from
    app_settings (key: audit_log_retention_years, default 2, clamped to 1-2).
    Idempotent — rows already outside the window on a prior run are simply
    absent, so a re-run deletes nothing further.  Deliberately does NOT write
    its own audit_logs entry, to avoid self-noise in the log it's pruning.
    """
    import asyncio

    asyncio.run(_prune_audit_log_async())


async def _prune_audit_log_async() -> None:
    from sqlalchemy import delete

    from app.database import task_session
    from app.models.audit_log import AuditLog
    from app.services.settings_service import get_audit_log_retention_years

    async with task_session() as db:
        retention_years = await get_audit_log_retention_years(db)
        cutoff = datetime.now(timezone.utc) - timedelta(days=365 * retention_years)

        result = await db.execute(delete(AuditLog).where(AuditLog.created_at < cutoff))
        deleted_count = result.rowcount or 0
        await db.commit()
        logger.info(
            "prune_audit_log: permanently deleted %d audit log entries older than %d year(s)",
            deleted_count,
            retention_years,
        )


# ── GM Workbench generation-result retention (#138) ──────────────────────────


@celery_app.task(
    name="app.tasks.reminder_tasks.prune_generation_results",
)
def prune_generation_results() -> None:
    """Delete GM Workbench generation results past the retention window.

    Runs daily via Celery Beat. Deletes rows older than the retention cutoff
    (default 30 days) that nothing keeps — a run in a prep sheet or For later,
    or a sheet's plan, is kept for good (D39, see
    ``generation_result_service.delete_expired``). A names run nothing used is
    deleted after a day (``delete_unused_names_runs``, #1345). Idempotent: rows
    already outside the window on a prior run are gone, so a re-run deletes nothing
    further.
    """
    import asyncio

    asyncio.run(_prune_generation_results_async())


async def _prune_generation_results_async() -> None:
    from app.database import task_session
    from app.services import generation_result_service

    async with task_session() as db:
        deleted = await generation_result_service.delete_expired(db)
        logger.info(
            "prune_generation_results: deleted %d unpinned generation result(s) "
            "past the retention window (pinned rows kept)",
            deleted,
        )
        # A names run is looked at and dropped far more often than kept, so it
        # does not wait out the 30 days (#1345).
        unused = await generation_result_service.delete_unused_names_runs(db)
        logger.info(
            "prune_generation_results: deleted %d unused names run(s) older "
            "than a day",
            unused,
        )


# ── Scheduled database backup ──────────────────────────────────────────────────


@celery_app.task(
    name="app.tasks.cleanup_tasks.ship_deletions",
    autoretry_for=(Exception,),
    max_retries=8,
    retry_backoff=60,
    retry_backoff_max=3600,
)
def ship_deletions() -> None:
    """Send the list of what people deleted off-site now, if that is on (#1866).
    The nightly backup sends it too."""
    import asyncio

    from app.config import settings
    from app.database import task_session
    from app.services.backup_offsite_service import ship_to_remote
    from app.services.settings_service import get_backup_config

    async def _remote() -> str:
        async with task_session() as db:
            return (await get_backup_config(db)).remote

    remote = asyncio.run(_remote())
    if remote and deletion_record.folder().is_dir():
        ship_to_remote(
            [deletion_record.folder()],
            remote,
            timeout=300,
            config_path=settings.rclone_config_path or None,
        )


#: What retention may prune: a glob to find candidates and the exact name this
#: task gives the files it writes (``%Y%m%dT%H%M%SZ``). Anything else in the
#: directory — ``make backup-now``'s ``questboard_manual_*.dump`` above all —
#: is not this task's to delete (#753).
_SCHEDULED_BACKUP_NAMES = (
    ("questboard_*.dump", _re.compile(r"^questboard_\d{8}T\d{6}Z\.dump$")),
    (
        "questboard_audio_*.tar.gz",
        _re.compile(r"^questboard_audio_\d{8}T\d{6}Z\.tar\.gz$"),
    ),
    (
        "questboard_media_*.tar.gz",
        _re.compile(r"^questboard_media_\d{8}T\d{6}Z\.tar\.gz$"),
    ),
)


@celery_app.task(
    name="app.tasks.reminder_tasks.run_scheduled_backup",
)
def run_scheduled_backup(force: bool = False) -> None:
    """Run a pg_dump backup if backups are enabled in admin settings.

    Runs at 03:00 UTC via Celery Beat.  Reads configuration from app_settings
    (key: backup_config).  Does nothing if backups are disabled unless
    force=True (used by the admin "Run now" button).
    """
    import asyncio

    asyncio.run(_run_backup_async(force=force))


async def _run_backup_async(*, force: bool = False) -> None:
    import logging
    from datetime import datetime, timezone
    from pathlib import Path

    from app.config import settings
    from app.database import task_session
    from app.models.backup_log import BackupLog, BackupStatus
    from app.services.backup_dump_service import (
        check_dump_client,
        clear_abandoned_partials,
        write_database_dump,
    )
    from app.services.backup_path_service import (
        get_backup_root,
        resolve_backup_destination,
    )
    from app.services.settings_service import (
        get_backup_config,
        scheduled_backups_are_on,
    )

    logger = logging.getLogger(__name__)

    async with task_session() as db:
        # The same default the admin page shows. Reading the stored row directly made "nothing saved yet"
        # mean off here while the page said on, so an instance nobody had
        # pressed Save on was never backed up (#1602).
        if not force and not await scheduled_backups_are_on(db):
            return

        # Committed before anything is written, so a run that is killed leaves
        # a row saying it started, for the watchdog to mark as failed, rather
        # than no trace of the night at all.
        log = BackupLog()
        db.add(log)
        await db.commit()

        try:
            config = await get_backup_config(db)
            dest_dir = resolve_backup_destination(config.destination_path)
            dest_dir.mkdir(parents=True, exist_ok=True)
            clear_abandoned_partials(dest_dir)

            timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            filename = f"questboard_{timestamp}.dump"
            dest_path = dest_dir / filename

            await check_dump_client(db)
            # Ends the read transaction: a dump can take long enough that
            # holding one open would keep vacuum waiting.
            await db.commit()
            size = write_database_dump(dest_path)
            artefacts = [dest_path]
            # Where the dump is, recorded the moment it exists and never
            # overwritten (#753). A run that fails after this point — the audio
            # snapshot, or shipping — still leaves a readable dump on disk, and
            # the row should say where rather than make an operator hunt for it.
            log.destination = str(dest_path)
            await db.commit()

            # Snapshot the audio volume (#414). The dump cannot contain it —
            # the recordings are files, and only their metadata is in Postgres.
            if config.include_audio:
                from app.services.backup_offsite_service import snapshot_directory

                audio_archive = dest_dir / f"questboard_audio_{timestamp}.tar.gz"
                audio_size = snapshot_directory(
                    Path(settings.audio_temp_dir), audio_archive
                )
                if audio_size:
                    artefacts.append(audio_archive)
                    size += audio_size
                    # So a restore helper or the instance health check can find
                    # it without deriving the name from the dump's timestamp
                    # (#795, IS-396).
                    log.audio_archive_path = str(audio_archive)
                    await db.commit()

            # Snapshot the uploaded-media volume (#795, IS-396, A6). On by
            # default, unlike the audio snapshot above — see
            # settings_service.get_backup_config for why. A scene image or a
            # handout is product content someone put there on purpose, and
            # losing it silently to an unbacked-up volume is worse than the
            # disk this costs.
            if config.include_media:
                from app.services.backup_offsite_service import snapshot_directory

                media_archive = dest_dir / f"questboard_media_{timestamp}.tar.gz"
                # Not the uploads waiting to be imported (#1054): files in
                # transit, not media.
                media_size = snapshot_directory(
                    Path(settings.media_root),
                    media_archive,
                    leave_out=("private/.imports",),
                )
                if media_size:
                    artefacts.append(media_archive)
                    size += media_size
                    log.media_archive_path = str(media_archive)
                    await db.commit()

            # Enforce retention: keep only the N most recent backups. Applied
            # before shipping so a run that prunes then fails to ship still
            # leaves the local set consistent.
            #
            # Only files this task names are counted (#753). The glob alone
            # also matches `make backup-now`'s `questboard_manual_<ts>.dump`,
            # written to the same directory by default, and "manual" sorts
            # after every digit — so each manual dump counted as the *newest*
            # backup and pushed a scheduled one out. With as many manual dumps
            # as the retention count (one per upgrade, at the default of 5),
            # every run deleted the dump it had just written and recorded a
            # success for a file that no longer existed. Manual dumps are the
            # operator's, and this never deletes them. `max(1, …)` for the same
            # reason: a stored count of 0 would prune this run's own dump.
            keep = max(1, config.retention_count)
            kept_files: list[Path] = []
            for pattern, scheduled_name in _SCHEDULED_BACKUP_NAMES:
                existing = sorted(
                    p for p in dest_dir.glob(pattern) if scheduled_name.match(p.name)
                )
                for old in existing[: max(0, len(existing) - keep)]:
                    try:
                        old.resolve().relative_to(get_backup_root())
                    except ValueError as exc:
                        raise RuntimeError(
                            f"Refusing to delete backup outside root: {old}"
                        ) from exc
                    old.unlink(missing_ok=True)
                kept_files += [p for p in existing[-keep:] if p not in artefacts]

            deletion_record.prune(datetime.now(timezone.utc))

            # Ship off-host. A failure here fails the whole backup, even though
            # pg_dump succeeded: a dump that exists only on the machine it is
            # backing up is exactly the state #414 exists to stop recording as
            # a success. The local files are kept regardless, and every
            # kept file is offered each time, this run's first: a night the
            # remote was unreachable is made good by the next one. rclone
            # skips what is already there.
            #
            # The remote goes in its own column, beside the local path rather
            # than over it (#753): ship_to_remote returns the *redacted* spec,
            # which is right for a person to read and useless as a path, and
            # writing it into `destination` lost the dump's filename for every
            # instance that had done the job properly and shipped off-host.
            if config.remote:
                from app.services.backup_offsite_service import ship_to_remote

                deleted = deletion_record.folder()
                log.remote_destination = ship_to_remote(
                    artefacts + kept_files + ([deleted] if deleted.is_dir() else []),
                    config.remote,
                    config_path=settings.rclone_config_path or None,
                )

            log.status = BackupStatus.success
            log.completed_at = datetime.now(timezone.utc)
            log.size_bytes = size

        except Exception as exc:
            logger.error("run_scheduled_backup failed: %s", exc)
            # Whatever the row already recorded was committed as it happened;
            # this only clears a transaction the failure may have broken.
            await db.rollback()
            await db.refresh(log)
            log.status = BackupStatus.failed
            log.completed_at = datetime.now(timezone.utc)
            log.error_message = str(exc)

        await db.commit()
        logger.info("run_scheduled_backup: status=%s", log.status.value)
        # Someone who pressed "Back up now" is looking at the page. Nobody is
        # looking at three in the morning.
        if log.status == BackupStatus.failed and not force:
            await _tell_admins_a_backup_failed(db, [log.id])


async def _tell_admins_a_backup_failed(db, log_ids: list) -> None:
    """Put a failed scheduled backup in every administrator's bell (#1603).

    A failure used to be a row on a page nobody opens until they need a backup.
    Never raises: the row already says what happened.
    """
    import logging

    from sqlalchemy import select

    from app.models.notification import NotificationKind
    from app.models.user import User
    from app.services.notification_service import notify

    try:
        admins = list(
            await db.scalars(
                select(User.id).where(
                    User.is_admin.is_(True), User.is_system.is_(False)
                )
            )
        )
        for log_id in log_ids:
            await notify(
                db,
                kind=NotificationKind.backup_failed,
                subject_type="backup_log",
                subject_id=log_id,
                recipients=admins,
                campaign_id=None,
                actor_id=None,
            )
        await db.commit()
    except Exception:
        logging.getLogger(__name__).exception(
            "Could not tell the administrators that a backup failed"
        )
        await db.rollback()


@celery_app.task(name="app.tasks.cleanup_tasks.check_server_load")
def check_server_load() -> None:
    """Tell the administrators when the server is filling up (#1152)."""
    import asyncio

    asyncio.run(_check_server_load_async())


async def _check_server_load_async() -> None:
    from app.database import task_session
    from app.services import server_load

    async with task_session() as db:
        await server_load.check(db)


# ── Stuck-task watchdog (#398) ────────────────────────────────────────────────
#
# Several independent pipelines share one failure shape: a row is flipped to an
# in-progress state, the worker dies, and nothing ever flips it back. Every
# retry path in the product — the GM's button, the admin console's — requires a
# terminal `failed` state and 409s on an in-progress one, so the only exit was
# a support engineer running UPDATE by hand.
#
# `task_acks_late` (celery_app.py) makes the broker redeliver what a dying
# worker was holding, which fixes the common case. This is the backstop for
# everything it cannot: a task whose row was written but whose message was
# never redelivered, a poison job that exhausted its time limit, a crash
# between the status write and the enqueue.
#
# It only ever moves a row from in-progress to `failed`. That is deliberately
# the least destructive thing that unblocks a user: `failed` is what the
# existing retry buttons already act on, so this needs no new UI and destroys
# nothing. It does not delete, roll back, or re-run anything.

# Rows in an in-progress state older than this are presumed lost. Well above
# any legitimate run — the longest real pipeline is a full-length transcription
# bounded by the 6h task time limit, and a session has one at a time (#1608) —
# so this fires only on genuine stalls.
STUCK_TASK_THRESHOLD_HOURS = 8


@celery_app.task(
    name="app.tasks.reminder_tasks.unstick_lost_tasks",
)
def unstick_lost_tasks() -> None:
    """Flip rows stranded in an in-progress state to `failed` (#398).

    Runs hourly via Celery Beat. Idempotent and state-driven: a row already
    terminal is skipped, so a re-run changes nothing and writes no duplicate
    audit entry.
    """
    import asyncio

    asyncio.run(_unstick_lost_tasks_async())


async def _unstick_lost_tasks_async(
    threshold_hours: int = STUCK_TASK_THRESHOLD_HOURS,
) -> dict[str, int]:
    """Return a per-pipeline count of rows unstuck. Separated for testing."""
    import logging
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import func, select

    from app.database import task_session
    from app.models.backup_log import BackupLog, BackupStatus
    from app.models.generation_result import (
        GENERATION_STATUS_FAILED,
        GENERATION_STATUS_PENDING,
        GenerationResult,
    )
    from app.models.lore_entry_draft import LoreEntryDraft, LoreDraftStatus
    from app.models.session import (
        AudioProcessingStatus,
        LoreGenerationStatus,
        Session,
    )
    from app.services import audit_service
    from app.services import summary_recompose_service as recompose

    logger = logging.getLogger(__name__)
    cutoff = datetime.now(timezone.utc) - timedelta(hours=threshold_hours)
    counts = {
        "audio": 0,
        "lore": 0,
        "draft": 0,
        "workbench": 0,
        "map": 0,
        "import": 0,
        "backup": 0,
        "recompose": 0,
    }

    # The message every unstuck row carries. It says what happened and what to
    # do, because this text is what a GM actually sees on the session.
    reason = (
        "Processing did not finish: the worker was lost (restarted, killed, or "
        "timed out), or the job never reached it. Nothing was deleted. Retry to "
        "run it again."
    )

    # ── Campaign imports the worker never finished (#1054) ────────────────────
    # An import is a job the worker reads. One whose upload stopped arriving,
    # that waited too long for a worker, or whose worker was lost while
    # reading it, is ended here in words, and its upload removed; so is any
    # upload left with no job. It has bounds of its own, shorter than the
    # cutoff where they can be, because a place in the import limits is held
    # until the job ends. In a session of its own: it commits before it
    # removes a file (``app.services.import_jobs.sweep``).
    from app.services import import_jobs

    # And on its own account: whatever goes wrong in it (the database, a
    # file) is logged, and the audio, lore, drafts, Workbench runs and maps
    # below are still looked at this hour.
    try:
        async with task_session() as import_db:
            counts["import"] = (await import_jobs.sweep(import_db))["failed"]
    except Exception:  # noqa: BLE001 — the next hour's sweep comes to it
        logger.exception("unstick_lost_tasks: the import sweep failed")

    # Each on its own account, as the import sweep is: a row one of them can't
    # save must not leave the others' stuck for another hour (#1697).
    async def _audio(db) -> int:
        released = 0
        # ── Audio ─────────────────────────────────────────────────────────────
        stuck_audio = (
            (
                await db.execute(
                    select(Session).where(
                        Session.audio_processing_status
                        == AudioProcessingStatus.processing,
                        # When the run last showed a sign of life (#1396),
                        # not when the row was last touched: an edit to the
                        # session's title must not postpone this (#1605).
                        func.coalesce(
                            Session.audio_processing_progress_at,
                            Session.audio_processing_started_at,
                            Session.updated_at,
                        )
                        < cutoff,
                    )
                )
            )
            .scalars()
            .all()
        )
        for session in stuck_audio:
            session.audio_processing_status = AudioProcessingStatus.failed
            session.audio_processing_error = reason
            stuck_recordings.append(session.id)
            released += 1
        return released

    async def _lore(db) -> int:
        released = 0
        # ── Lore generation ───────────────────────────────────────────────────
        stuck_lore = (
            (
                await db.execute(
                    select(Session).where(
                        Session.lore_generation_status.in_(
                            [
                                LoreGenerationStatus.pending,
                                LoreGenerationStatus.extracting,
                                LoreGenerationStatus.matching,
                            ]
                        ),
                        Session.updated_at < cutoff,
                    )
                )
            )
            .scalars()
            .all()
        )
        for session in stuck_lore:
            session.lore_generation_status = LoreGenerationStatus.failed
            session.lore_generation_error = reason
            released += 1
        return released

    async def _draft(db) -> int:
        released = 0
        # ── Wiki drafts ───────────────────────────────────────────────────────
        stuck_drafts = (
            (
                await db.execute(
                    select(LoreEntryDraft).where(
                        LoreEntryDraft.status == LoreDraftStatus.generating,
                        LoreEntryDraft.updated_at < cutoff,
                    )
                )
            )
            .scalars()
            .all()
        )
        for draft in stuck_drafts:
            draft.status = LoreDraftStatus.failed
            draft.last_error = reason
            released += 1
        return released

    async def _workbench(db) -> int:
        released = 0
        # ── Workbench generations ─────────────────────────────────────────────
        stuck_generations = (
            (
                await db.execute(
                    select(GenerationResult).where(
                        GenerationResult.status == GENERATION_STATUS_PENDING,
                        GenerationResult.created_at < cutoff,
                    )
                )
            )
            .scalars()
            .all()
        )
        for result in stuck_generations:
            result.status = GENERATION_STATUS_FAILED
            result.error = reason
            released += 1
        return released

    async def _map(db) -> int:
        released = 0
        # ── Maps whose picture check was never run (#991 part 2, #1078) ───────
        # An import, and a GM's upload (#1074), commit the map as "cutting"
        # and then ask the worker to check the picture. If the process dies
        # between the two, or the task is lost, the map says "cutting" for
        # good, with a file waiting that nothing will read. A file left since
        # the cutoff is still waiting its turn and is let be; one older than
        # the cutoff is lost. A map with no picture is failed (an import, or a
        # first upload); a map that **had** a picture — a replacement upload
        # whose task was lost — keeps it, and is "ready" again if its tiles
        # are whole, "failed" if not (#1078 fix 3). The same threshold as the
        # rest, not a shorter one: 200 maps wait their turn one at a time.
        #
        # An import's maps are taken in turn by one task (#1077), which
        # writes its place to a file at every step. While that file is newer
        # than the cutoff the walk is alive and its maps are waiting their
        # turn, however long ago they were made; once it is older, the task
        # was lost, its maps are failed here and the file removed. In
        # between, a walk that has been quiet for a quarter of an hour is
        # queued again: if its task was lost (the worker was killed outright
        # with it in hand) the maps left are done within the hour rather
        # than failed at the eighth, and if it was not, the second finds the
        # first at work, or nothing left, and returns.
        from app.enqueue import enqueue
        from app.models.map import Map
        from app.tasks.map_tiles import (
            clear_stuck_upload,
            cut_map_tiles,
            cut_was_lost,
            drop_stale_import_walks,
            fail_lost_imported_map,
            picture_still_waiting,
            restore_imported_maps,
            stalled_import_walks,
        )

        stuck_maps = (
            (
                await db.execute(
                    select(Map).where(
                        Map.tiles_status == "cutting",
                        Map.created_at < cutoff,
                    )
                )
            )
            .scalars()
            .all()
        )
        for stuck_map in stuck_maps:
            if picture_still_waiting(stuck_map, cutoff):
                continue
            if stuck_map.image_path is None:
                fail_lost_imported_map(stuck_map)
                released += 1
            elif clear_stuck_upload(stuck_map):
                released += 1
            elif cut_was_lost(stuck_map, cutoff):
                # Cutting again is harmless if the first is somehow at work:
                # they take turns, and the second writes the same tiles.
                try:
                    await enqueue(cut_map_tiles, str(stuck_map.id))
                    released += 1
                except Exception:  # noqa: BLE001 — the next sweep asks again
                    logger.warning(
                        "unstick_lost_tasks: could not queue the tiles of map %s",
                        stuck_map.id,
                    )
        for stalled in stalled_import_walks(cutoff):
            try:
                await enqueue(restore_imported_maps, stalled)
                logger.warning(
                    "unstick_lost_tasks: queued the walk of campaign %s's "
                    "imported maps again",
                    stalled,
                )
            except Exception:  # noqa: BLE001 — the next sweep asks again
                logger.warning(
                    "unstick_lost_tasks: could not queue the walk of campaign "
                    "%s's imported maps",
                    stalled,
                )
        drop_stale_import_walks(cutoff)
        return released

    async def _backup(db) -> int:
        released = 0
        # ── Backups whose worker was lost (#1603) ─────────────────────────────
        stuck_backups = (
            await db.scalars(
                select(BackupLog).where(
                    BackupLog.status == BackupStatus.pending,
                    BackupLog.started_at < cutoff,
                )
            )
        ).all()
        for stuck_backup in stuck_backups:
            stuck_backup.status = BackupStatus.failed
            lost_backups.append(stuck_backup.id)
            stuck_backup.completed_at = datetime.now(timezone.utc)
            stuck_backup.error_message = (
                "The backup did not finish: the worker was restarted or killed "
                "while it ran."
            )
            released += 1
        return released

    async def _recompose(db) -> int:
        # ── Summaries being regenerated (#1697) ───────────────────────────────
        released = 0
        for session in await db.scalars(
            select(Session).where(
                Session.summary_recompose_status == recompose.STATUS_PENDING,
                Session.summary_recompose_requested_at < cutoff,
            )
        ):
            recompose.mark_failed(session, reason)
            released += 1
        return released

    stuck_recordings: list = []
    lost_backups: list = []
    for name, sweep in {
        "audio": _audio,
        "lore": _lore,
        "draft": _draft,
        "workbench": _workbench,
        "map": _map,
        "backup": _backup,
        "recompose": _recompose,
    }.items():
        try:
            async with task_session() as db:
                released = await sweep(db)
                await db.commit()
            counts[name] = released
        except Exception:  # noqa: BLE001 — the next hour's sweep comes to it
            logger.exception("unstick_lost_tasks: the %s sweep failed", name)

    async with task_session() as db:
        total = sum(counts.values())
        if total:
            # Auditable, as the issue asks: counts only, never user content.
            await audit_service.log_event(
                db,
                event="tasks.unstuck",
                description=(
                    f"Watchdog released {total} row(s) stranded in an in-progress "
                    f"state for more than {threshold_hours}h: "
                    f"{counts['audio']} audio, {counts['lore']} lore, "
                    f"{counts['draft']} draft, {counts['workbench']} workbench, "
                    f"{counts['map']} map, {counts['import']} import, "
                    f"{counts['backup']} backup, "
                    f"{counts['recompose']} regenerated summary"
                ),
                context={"threshold_hours": threshold_hours, **counts},
            )
            await db.commit()
            logger.warning(
                "unstick_lost_tasks: released %d stranded row(s) %s", total, counts
            )
            if counts["backup"]:
                await _tell_admins_a_backup_failed(db, lost_backups)
            # As any other failed recording: the GMs hear about it (#1605).
            for session_id in stuck_recordings if counts["audio"] else []:
                session = await db.get(Session, session_id)
                if session is not None:
                    await _notify_gms_processing_failed(db, session)
        else:
            logger.info("unstick_lost_tasks: nothing stranded")

    return counts


# ── Orphan campaign media sweep (#1075) ──────────────────────────────────────

#: A directory is left alone unless nothing in it has changed for this long.
#: An import makes its campaign's directory before the row is committed, and a
#: killed one leaves it behind, so "no row" alone cannot tell the two apart.
#: Everything that can still be writing is far shorter: an upload stalls out at
#: 120 s (UPLOAD_STALL_SECONDS) and only a couple run at once, an import's maps
#: are walked within about 3 hours (the walk gives up after that), and the
#: hourly watchdog drops walk state at 8 hours (STUCK_TASK_THRESHOLD_HOURS).
#: A day is past all of them, so by then an import has landed (and the row
#: exists) or died.
ORPHAN_MEDIA_MIN_AGE_HOURS = 24


@celery_app.task(
    name="app.tasks.reminder_tasks.purge_stale_sheet_creations",
)
def purge_stale_sheet_creations() -> None:
    """Delete character creations idle for 30 days (Q7, #1206). Runs daily
    via Celery Beat; the creations list only hides them. Idempotent."""
    import asyncio

    asyncio.run(_purge_stale_sheet_creations_async())


async def _purge_stale_sheet_creations_async() -> int:
    """Separated for testing. Returns the number deleted."""
    import logging

    from app.database import task_session
    from app.services import sheet_creation

    async with task_session() as db:
        removed = await sheet_creation.purge_all_stale(db)
        await db.commit()
    if removed:
        logging.getLogger(__name__).info(
            "purge_stale_sheet_creations: removed %d", removed
        )
    return removed


@celery_app.task(
    name="app.tasks.reminder_tasks.sweep_legacy_lore_images",
)
def sweep_legacy_lore_images() -> None:
    """Move pictures stored publicly before #894 into the private store and
    point their ``image_url`` at the authorised route (#1206). Runs daily via
    Celery Beat. Idempotent: a second run finds nothing to do."""
    import asyncio

    asyncio.run(_sweep_legacy_lore_images_async())


async def _sweep_legacy_lore_images_async() -> dict[str, int]:
    """Separated for testing. Returns ``moved`` (files) and ``rewritten``
    (image_url values)."""
    import logging

    from sqlalchemy import select

    from app.config import settings
    from app.database import task_session
    from app.models.lore_entry import LoreEntry
    from app.services import image_service

    totals = {"moved": 0, "rewritten": 0}
    prefix = settings.media_url.rstrip("/") + "/campaigns/"
    async with task_session() as db:
        entries = (
            (
                await db.execute(
                    select(LoreEntry).where(LoreEntry.image_url.startswith(prefix))
                )
            )
            .scalars()
            .all()
        )
        for entry in entries:
            try:
                if image_service.move_legacy_image(entry.campaign_id, entry.id):
                    totals["moved"] += 1
            except OSError:
                logging.getLogger(__name__).warning(
                    "sweep_legacy_lore_images: could not move the picture of %s",
                    entry.id,
                    exc_info=True,
                )
                continue
            if image_service.private_image_relative(entry.campaign_id, entry.id):
                entry.image_url = image_service.image_route_url(
                    entry.campaign_id, entry.id, "1"
                )
                totals["rewritten"] += 1
        await db.commit()
    return totals


@celery_app.task(
    name="app.tasks.reminder_tasks.sweep_orphan_campaign_media",
)
def sweep_orphan_campaign_media() -> None:
    """Remove campaign media directories that no campaign row owns (#1075),
    and, inside a campaign's own, the directories of maps and page pictures
    that no map or page row owns (#1598).

    Runs daily via Celery Beat. Idempotent; safe beside imports and uploads
    (see ORPHAN_MEDIA_MIN_AGE_HOURS).
    """
    import asyncio

    asyncio.run(_sweep_orphan_campaign_media_async())


def _remove_old_media_dir(directory, cutoff: float, totals: dict[str, int]) -> bool:
    """Remove one ownerless media *directory* unless something in it changed
    after *cutoff*, counting into *totals*. True when it went."""
    import logging

    from app.services import files_service

    logger = logging.getLogger(__name__)
    try:
        newest, size, files = files_service.tree_stats(directory)
        if newest > cutoff:
            return False
        files_service.remove_campaign_dir(directory)
    except (OSError, ValueError) as exc:
        totals["failed"] += 1
        logger.warning(
            "sweep_orphan_campaign_media: could not remove %s: %s", directory, exc
        )
        return False
    totals["removed"] += 1
    totals["bytes"] += size
    totals["files"] += files
    logger.info(
        "sweep_orphan_campaign_media: removed %s bytes=%d files=%d",
        directory,
        size,
        files,
    )
    return True


def _dirs_named_by_id(parent) -> dict:
    """``{id: directory}`` for the real directories in *parent* whose name is
    a UUID. Anything else there is not the sweep's to judge."""
    import uuid as _uuid

    found = {}
    try:
        entries = list(parent.iterdir())
    except OSError:
        return found  # no such directory yet
    for entry in entries:
        try:
            item_id = _uuid.UUID(entry.name)
        except ValueError:
            continue
        if not entry.is_symlink() and entry.is_dir():
            found[item_id] = entry
    return found


async def _ownerless_item_dirs(db, campaign_dirs: list) -> list:
    """The map and page-picture directories inside *campaign_dirs* that no row
    owns: what a purge could not remove. A row in the bin still owns its files.

    A table with no rows at all is not believed, for the reason an empty
    campaigns table is not: a restore loads one table at a time."""
    from sqlalchemy import select

    from app.models.lore_entry import LoreEntry
    from app.models.map import Map

    ownerless = []
    for folder, model in (("maps", Map), ("lore", LoreEntry)):
        found = [
            pair
            for directory in campaign_dirs
            if not (directory / folder).is_symlink()
            for pair in _dirs_named_by_id(directory / folder).items()
        ]
        if not found:
            continue
        owned = set((await db.execute(select(model.id))).scalars().all())
        if owned:
            ownerless += [path for item_id, path in found if item_id not in owned]
    return ownerless


async def _sweep_orphan_campaign_media_async(
    min_age_hours: float = ORPHAN_MEDIA_MIN_AGE_HOURS,
) -> dict[str, int]:
    """Separated for testing. Returns ``removed``, ``bytes``, ``files``,
    ``failed``."""
    import logging
    import time

    from sqlalchemy import select

    from app.database import task_session
    from app.models.campaign import Campaign
    from app.services import files_service
    from app.tasks import map_tiles

    logger = logging.getLogger(__name__)
    totals = {"removed": 0, "bytes": 0, "files": 0, "failed": 0}
    cutoff = time.time() - min_age_hours * 3600

    # Candidates first, from the disk alone.
    candidates: dict = {}
    for root in files_service.campaign_media_roots():
        for campaign_id, directory in _dirs_named_by_id(root).items():
            candidates.setdefault(campaign_id, []).append(directory)

    if candidates:
        # Trashed campaigns have a row too and are deliberately included: the
        # question is "is there a row", not "is it live".
        async with task_session() as db:
            existing = set(
                (
                    await db.execute(
                        select(Campaign.id).where(Campaign.id.in_(list(candidates)))
                    )
                )
                .scalars()
                .all()
            )
            # "No row" is only evidence when the table can be believed. An
            # empty one is what a database that is being restored, was just
            # replaced, or is the wrong one looks like, and from there every
            # campaign's files would read as nobody's. Nothing is removed
            # then: an orphan kept another day costs disk, and files removed
            # ahead of a restore cannot be had back.
            any_campaign = (
                await db.execute(select(Campaign.id).limit(1))
            ).first() is not None
            item_dirs = await _ownerless_item_dirs(
                db, [d for i in existing for d in candidates[i]]
            )

        if not any_campaign:
            logger.warning(
                "sweep_orphan_campaign_media: there are %d campaign media "
                "directories and no campaign rows at all; nothing was removed. "
                "If this server really has no campaigns, remove them by hand.",
                sum(len(d) for d in candidates.values()),
            )
            return totals

        for directory in item_dirs:
            _remove_old_media_dir(directory, cutoff, totals)
        for campaign_id, directories in candidates.items():
            if campaign_id in existing:
                continue
            # Every one is tried, so not a generator.
            gone = [_remove_old_media_dir(d, cutoff, totals) for d in directories]
            if not all(gone):
                continue  # something of this id is still in use: leave its state
            # The map walk's own state for this id, under the same age rule.
            state = map_tiles.import_walk_state_path(campaign_id)
            for path in (state, state.with_suffix(".lock")):
                try:
                    if (
                        path.is_file()
                        and not path.is_symlink()
                        and path.stat().st_mtime <= cutoff
                    ):
                        path.unlink()
                except OSError as exc:
                    logger.warning(
                        "sweep_orphan_campaign_media: could not remove %s: %s",
                        path,
                        exc,
                    )

    logger.info(
        "sweep_orphan_campaign_media: removed=%d bytes=%d files=%d failed=%d",
        totals["removed"],
        totals["bytes"],
        totals["files"],
        totals["failed"],
    )
    return totals
