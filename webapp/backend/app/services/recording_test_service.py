"""Test the bot (D124, #824): the run, what it heard, and the sweep.

The router (``app.routers.recording_tests``) starts and stops a test through the
bot; the bot hands the audio over through ``POST
/api/bot/recording-tests/{id}/audio`` (``app.routers.bot``); and the Celery task
``process_recording_test`` runs :func:`run` here. See
``app.models.recording_test`` for what a row holds and what a test is not.

**It calls nothing that notifies** (D124): no ``notify``, no bot event, no wiki
suggestions, no highlights, no storyline. The LLM calls are metered like any
other run's (hosted credits are real spend), and logged with
``purpose=recording_test`` — there is no session for a ``session_usage`` row to
belong to (see :func:`_log_usage`).

**The audio is deleted as soon as it is transcribed** (D150), and as soon as a
run ends any other way. Nothing here ever keeps it.
"""

from __future__ import annotations

import logging
import shutil
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import CampaignMember, MemberRole
from app.models.platform_link import PlatformLink, PlatformType
from app.models.recording_test import (
    FINISHED_STATUSES,
    TEST_DONE,
    TEST_FAILED,
    TEST_HANDING_OVER,
    TEST_RECORDING,
    TEST_STOPPED,
    TEST_SUMMARISING,
    TEST_TRANSCRIBING,
    RecordingTest,
)
from app.models.user import User

log = logging.getLogger(__name__)

#: Where the bot writes a test's audio, under the audio_temp root: apart from
#: every session directory, so crash recovery (which globs the root) and the
#: orphan reconciler (which skips any name that is not a UUID) never see it.
TESTS_DIRNAME = "tests"

#: How long past its own length a test may go without being handed over before
#: the sweep calls it lost. The bot hands over within seconds of stopping; three
#: minutes covers a slow volume and a backend restart.
HANDOFF_GRACE = timedelta(minutes=3)

#: How long transcription and summary may take on a 30-second sample before the
#: sweep calls the worker lost. Generous: a CPU-only Whisper is slow, and a
#: queue of real sessions may be ahead of it.
PROCESSING_GRACE = timedelta(minutes=30)

#: An unkept run's results outlive a page that was never closed by this much.
UNKEPT_LIFETIME = timedelta(hours=24)

# ── Sentences ─────────────────────────────────────────────────────────────────
#
# Plain words, naming who can fix it: the GM for the campaign's own models,
# the server's administrator for the server's (D146).

NOBODY_HEARD = (
    "Nobody was heard. Check that people in the voice channel are talking and "
    "not muted, and that the bot can hear the channel."
)
BOT_LOST = (
    "The bot stopped before it handed the test over. Try again; if it happens "
    "again, the bot may need restarting."
)
PROCESSING_LOST = "The test stopped partway through and didn't finish. Try again."
NOTHING_INTELLIGIBLE = (
    "Nobody's speech came through clearly enough to transcribe. Check that "
    "people are talking and not muted, then try again."
)
AUDIO_PROBLEM = (
    "Something went wrong handling the test's audio, and the details have been "
    "logged. Try again."
)
BUSY = "The {what} service is busy right now. Try again in a few minutes."
SUMMARY_EMPTY = "The summary came back empty."

SUMMARY_SYSTEM_PROMPT = (
    "You summarise a short test recording made in a tabletop roleplaying "
    "group's voice channel. Write two or three plain sentences saying what "
    "was said and by whom. Use only what the transcript says; invent nothing."
)


def audio_dir_for(test_id: uuid.UUID | str) -> Path:
    """``{audio_temp}/tests/{test_id}``, resolved."""
    from app.services.audio_path_service import get_audio_root

    return get_audio_root() / TESTS_DIRNAME / str(test_id)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def stamp(
    test: RecordingTest,
    stage: str,
    *,
    started: datetime | None = None,
    finished: datetime | None = None,
    **extra,
) -> None:
    """Record when *stage* started or finished, and anything else about it.

    Reassigns ``stages`` rather than mutating it: a JSONB column is not
    change-tracked in place.
    """
    stages = {k: dict(v) for k, v in (test.stages or {}).items()}
    entry = stages.setdefault(stage, {})
    if started is not None:
        entry["started_at"] = _iso(started)
    if finished is not None:
        entry["finished_at"] = _iso(finished)
    entry.update(extra)
    test.stages = stages


def stage_started_at(test: RecordingTest, stage: str) -> datetime | None:
    raw = ((test.stages or {}).get(stage) or {}).get("started_at")
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def delete_audio(test: RecordingTest, now: datetime | None = None) -> bool:
    """Delete this test's audio directory, if there is one. Never raises.

    Stamps ``audio_deleted_at`` when the directory is gone afterwards, whether
    this removed it or it was never there. A directory that will not go keeps
    the stamp off, so the sweep tries again.
    """
    path = audio_dir_for(test.id)
    try:
        if path.exists():
            shutil.rmtree(path)
    except OSError as exc:
        log.warning("Could not delete the audio of recording test %s: %s", test.id, exc)
        return False
    if test.audio_deleted_at is None:
        test.audio_deleted_at = now or datetime.now(timezone.utc)
    return True


def finish(
    test: RecordingTest,
    status: str,
    *,
    now: datetime | None = None,
    stage: str | None = None,
    error: str | None = None,
) -> None:
    """End the run as *status*; ``failed`` names the stage and the sentence.

    The audio goes whatever the outcome (D150).
    """
    now = now or datetime.now(timezone.utc)
    if stage is not None:
        stamp(test, stage, finished=now)
    test.status = status
    if status == TEST_FAILED:
        test.failed_stage = stage
        test.error = error
    test.finished_at = now
    delete_audio(test, now)


def fail(
    test: RecordingTest, stage: str, error: str, now: datetime | None = None
) -> None:
    finish(test, TEST_FAILED, now=now, stage=stage, error=error)


# ── Who was heard ─────────────────────────────────────────────────────────────


async def describe_heard(
    db: AsyncSession,
    campaign_id: uuid.UUID,
    speakers: list[dict],
    silent: list[dict],
) -> dict:
    """``{"speakers": [{name, seconds}], "silent": [name], "unlinked": n}``.

    *speakers* and *silent* come from the bot, keyed by Discord id. A campaign
    member with a verified Discord link is named by their Quest Board name;
    anyone else — a guest, a member who never linked — is counted, not named
    ("someone not linked to Quest Board"), which is all the drawing says.
    """
    ids = {
        str(entry.get("discord_user_id") or entry.get("user_id") or "")
        for entry in [*speakers, *silent]
        if isinstance(entry, dict)
    }
    ids.discard("")
    names: dict[str, str] = {}
    if ids:
        rows = (
            await db.execute(
                select(PlatformLink.platform_user_id, User)
                .join(User, User.id == PlatformLink.user_id)
                .join(
                    CampaignMember,
                    (CampaignMember.user_id == User.id)
                    & (CampaignMember.campaign_id == campaign_id),
                )
                .where(
                    PlatformLink.platform == PlatformType.discord,
                    PlatformLink.platform_user_id.in_(ids),
                    PlatformLink.verified_at.is_not(None),
                    CampaignMember.role.in_((MemberRole.gm, MemberRole.player)),
                )
            )
        ).all()
        names = {
            str(discord_id): user.effective_display_name for discord_id, user in rows
        }

    heard: list[dict] = []
    quiet: list[str] = []
    unlinked = 0
    for entry in speakers:
        if not isinstance(entry, dict):
            continue
        discord_id = str(entry.get("discord_user_id") or entry.get("user_id") or "")
        name = names.get(discord_id)
        if name is None:
            unlinked += 1
            continue
        try:
            seconds = float(entry.get("seconds", entry.get("seconds_captured", 0)) or 0)
        except (TypeError, ValueError):
            seconds = 0.0
        heard.append({"name": name, "seconds": round(seconds, 1)})
    for entry in silent:
        if not isinstance(entry, dict):
            continue
        discord_id = str(entry.get("discord_user_id") or entry.get("user_id") or "")
        name = names.get(discord_id)
        if name is None:
            unlinked += 1
            continue
        quiet.append(name)
    return {"speakers": heard, "silent": quiet, "unlinked": unlinked}


async def accept_handoff(
    db: AsyncSession,
    test: RecordingTest,
    *,
    speakers: list[dict],
    silent: list[dict],
    duration_seconds: int,
    stopped_early: bool = False,
    now: datetime | None = None,
) -> bool:
    """Take the bot's handoff: stamp the recording and the handoff, and say
    whether there is anything to transcribe.

    *speakers* are the tracks the bot wrote (it drops silent ones, #348) and
    *silent* the people in the channel it never heard. With nobody to
    transcribe the run ends here: ``stopped`` when the GM stopped it early —
    nothing went wrong — and ``failed`` at recording otherwise.
    """
    now = now or datetime.now(timezone.utc)
    began = stage_started_at(test, TEST_RECORDING) or test.created_at
    if began.tzinfo is None:
        began = began.replace(tzinfo=timezone.utc)
    ended = min(now, began + timedelta(seconds=max(0, int(duration_seconds or 0))))
    if stopped_early:
        stamp(test, TEST_RECORDING, finished=ended, stopped_early=True)
    else:
        stamp(test, TEST_RECORDING, finished=ended)
    handover = stage_started_at(test, TEST_HANDING_OVER) or ended
    stamp(test, TEST_HANDING_OVER, started=min(handover, ended), finished=now)
    test.heard = await describe_heard(db, test.campaign_id, speakers, silent)

    if not speakers:
        stopped_early = bool(
            ((test.stages or {}).get(TEST_RECORDING) or {}).get("stopped_early")
        )
        if stopped_early:
            finish(test, TEST_STOPPED, now=now)
        else:
            fail(test, TEST_RECORDING, NOBODY_HEARD, now)
        return False

    test.status = TEST_TRANSCRIBING
    stamp(test, TEST_TRANSCRIBING, started=now)
    return True


# ── Who can fix it (D146) ─────────────────────────────────────────────────────


async def _campaigns_own(db: AsyncSession, campaign_id: uuid.UUID, side: str) -> bool:
    """Whether the campaign's own model is the one in effect for *side*."""
    from app.services.settings_service import _campaign_override

    try:
        return await _campaign_override(db, campaign_id, side) is not None
    except Exception:  # noqa: BLE001 — a wording choice must not fail the run
        return False


async def _administrator(db: AsyncSession) -> str:
    """ "the server's administrator, Sam Reyes," — named from About this server
    when it names them (D146), and never a link into Admin."""
    from app.services.settings_service import get_site_about

    try:
        name = (await get_site_about(db)).operator_name
    except Exception:  # noqa: BLE001
        name = ""
    return (
        f"the server's administrator, {name}," if name else "the server's administrator"
    )


async def not_set_up(db: AsyncSession, campaign_id: uuid.UUID, side: str) -> str:
    what = "transcription" if side == "asr" else "summary"
    if await _campaigns_own(db, campaign_id, side):
        return (
            f"This campaign's own {what} model has no usable address. You can "
            "fix it in Settings → Recording, retention & AI."
        )
    admin = await _administrator(db)
    return (
        f"{what.capitalize()} isn't set up on this server. Only {admin} can "
        "set it up."
    )


async def did_not_answer(db: AsyncSession, campaign_id: uuid.UUID, side: str) -> str:
    what = "transcription" if side == "asr" else "summary"
    if await _campaigns_own(db, campaign_id, side):
        return (
            f"This campaign's own {what} model didn't answer properly. You can "
            "check it in Settings → Recording, retention & AI."
        )
    admin = await _administrator(db)
    return (
        f"The server's {what} model didn't answer properly. Only {admin} can "
        "look into it."
    )


# ── The run ───────────────────────────────────────────────────────────────────


async def run_in_task(test_id: str) -> None:
    """:func:`run` on a session of its own, for the Celery task.

    ``database.task_session`` is read at call time so the test harness's
    ``same_task_session`` patch reaches it.
    """
    from app import database

    async with database.task_session() as db:
        await run(db, uuid.UUID(str(test_id)))


async def run(db: AsyncSession, test_id: uuid.UUID) -> None:
    """Transcribe and summarise one handed-over test, then delete its audio.

    Never raises for anything the run itself can go wrong on: each failure
    becomes ``failed`` at its stage with a sentence the GM can act on, and the
    exception goes to the log. A row deleted from under it (the GM closed the
    results early) ends it quietly, with the audio deleted.
    """
    test = await db.get(RecordingTest, test_id)
    if test is None:
        _remove_dir(audio_dir_for(test_id))
        return
    if test.status != TEST_TRANSCRIBING:
        log.info(
            "process_recording_test: test %s is %s, not transcribing; nothing to do",
            test_id,
            test.status,
        )
        return

    progress = {"stage": TEST_TRANSCRIBING}
    try:
        await _run(db, test, progress)
    except _Failed as failure:
        failed_at, message = failure.stage, failure.message
        await _settle(db, test_id, lambda t: fail(t, failed_at, message))
        return
    except Exception as exc:  # noqa: BLE001 — the GM gets a sentence, the log the rest
        stage = progress["stage"]
        log.exception(
            "process_recording_test: test %s failed at %s (%s)",
            test_id,
            stage,
            type(exc).__name__,
        )
        await _settle(db, test_id, lambda t: fail(t, stage, AUDIO_PROBLEM))
        return


class _Failed(Exception):
    def __init__(self, stage: str, message: str) -> None:
        super().__init__(message)
        self.stage = stage
        self.message = message


async def _settle(db: AsyncSession, test_id: uuid.UUID, apply) -> None:
    """Apply the outcome to the row as it is now; a vanished row just loses
    its audio. Re-read rather than trusted, because the GM may have closed the
    results (deleting the row) while this ran; and on a clean transaction if
    the failure left this one unusable."""
    from sqlalchemy.exc import SQLAlchemyError

    async def settle() -> None:
        test = await db.get(RecordingTest, test_id, populate_existing=True)
        if test is None:
            _remove_dir(audio_dir_for(test_id))
            return
        apply(test)
        await db.commit()

    try:
        await settle()
    except SQLAlchemyError:
        await db.rollback()
        await settle()


def _remove_dir(path: Path) -> None:
    try:
        if path.exists():
            shutil.rmtree(path)
    except OSError as exc:
        log.warning("Could not delete test audio at %s: %s", path, exc)


async def _run(db: AsyncSession, test: RecordingTest, progress: dict) -> None:
    import json

    from app.config import ai_timeouts
    from app.models.campaign import Campaign
    from app.providers.errors import ProviderRateLimitError
    from app.services.audio_path_service import validate_audio_path
    from app.services.audio_service import (
        Track,
        drop_hallucinations,
        drop_silent_tracks,
        merge_attributed_transcript,
        transcribe_with_optional_vad,
    )
    from app.services.llm_service import generate_structured_text
    from app.services.settings_service import (
        get_llm_config,
        get_vad_config,
        get_whisper_config,
    )
    from app.services.speaker_service import resolve_speakers, resolved_speaker_name
    from app.services.usage_meter import UsageMeter, meter_scope
    from app.tasks.reminder_tasks import resolve_asr_vocabulary, resolve_person_names

    campaign_id = test.campaign_id
    campaign = await db.get(Campaign, campaign_id)
    context = f"recording_test={test.id}"

    # ── The audio, where the handoff said it would be ─────────────────────────
    try:
        folder = validate_audio_path(
            str(audio_dir_for(test.id)), require_exists=True, require_directory=True
        )
    except ValueError as exc:
        log.warning("process_recording_test: %s: %s", context, exc)
        raise _Failed(TEST_TRANSCRIBING, AUDIO_PROBLEM) from exc
    wav_files = sorted(folder.glob("*.wav"))
    if not wav_files:
        raise _Failed(TEST_TRANSCRIBING, NOBODY_HEARD)
    try:
        named = json.loads((folder / "speakers.json").read_text())
    except (OSError, ValueError):
        named = {}
    speakers = {
        wav.stem: resolved_speaker_name(named.get(wav.stem), wav.stem)
        for wav in wav_files
    }

    identities = await resolve_speakers(db, campaign_id, speakers)
    by_owner = {ident.owner_id: ident for ident in identities}
    tracks = [
        Track(path=wav, label=by_owner[wav.stem].label, owner_id=wav.stem)
        for wav in wav_files
    ]
    tracks, _silent = drop_silent_tracks(tracks)
    if not tracks:
        raise _Failed(TEST_TRANSCRIBING, NOBODY_HEARD)

    whisper_cfg = await get_whisper_config(db, campaign_id=campaign_id)
    if whisper_cfg is None:
        raise _Failed(TEST_TRANSCRIBING, await not_set_up(db, campaign_id, "asr"))
    llm_cfg = await get_llm_config(db, campaign_id=campaign_id)
    vad_cfg = await get_vad_config(db)
    language = campaign.transcription_language if campaign is not None else None

    # ── Transcribing ─────────────────────────────────────────────────────────
    vocabulary = await resolve_asr_vocabulary(
        db, campaign_id, whisper_cfg, context=context
    )
    try:
        segments, _original, _kept = await transcribe_with_optional_vad(
            tracks,
            whisper_cfg.endpoint_url,
            whisper_cfg.api_key,
            vad_cfg,
            language=language,
            asr_provider=whisper_cfg.provider,
            asr_model=whisper_cfg.model,
            vocabulary=vocabulary,
        )
    except ProviderRateLimitError as exc:
        raise _Failed(TEST_TRANSCRIBING, BUSY.format(what="transcription")) from exc
    except Exception as exc:  # noqa: BLE001
        log.warning(
            "process_recording_test: transcription failed for %s (%s: %s)",
            context,
            type(exc).__name__,
            exc,
        )
        raise _Failed(
            TEST_TRANSCRIBING, await did_not_answer(db, campaign_id, "asr")
        ) from exc

    people = await resolve_person_names(db, campaign_id, identities, context=context)
    segments, dropped = drop_hallucinations(
        segments,
        language=language,
        vocabulary=vocabulary if people is not None else (),
        people=people or (),
    )
    transcript = merge_attributed_transcript(segments)
    if not transcript.strip():
        raise _Failed(TEST_TRANSCRIBING, NOTHING_INTELLIGIBLE)

    now = datetime.now(timezone.utc)
    test.transcript = transcript
    # D150: the audio goes the moment it is transcribed, whatever "keep" says.
    delete_audio(test, now)
    stamp(test, TEST_TRANSCRIBING, finished=now)
    stamp(test, TEST_SUMMARISING, started=now)
    test.status = TEST_SUMMARISING
    progress["stage"] = TEST_SUMMARISING
    await db.commit()
    log.info(
        "process_recording_test: transcribed %s — %d track(s), %d segment(s), "
        "%d dropped as hallucination",
        context,
        len(tracks),
        len(segments),
        len(dropped),
    )

    # ── Summarising ──────────────────────────────────────────────────────────
    if llm_cfg is None:
        raise _Failed(TEST_SUMMARISING, await not_set_up(db, campaign_id, "llm"))
    meter = UsageMeter()
    prompt = (
        f"Campaign: {campaign.name if campaign is not None else 'Quest Board'}\n\n"
        f"Transcript:\n{transcript}"
    )
    try:
        with meter_scope(meter):
            summary = await generate_structured_text(
                prompt,
                llm_cfg,
                system_prompt=SUMMARY_SYSTEM_PROMPT,
                json_mode=False,
                max_tokens=None,
                timeout=ai_timeouts().prose_seconds,
            )
    except ProviderRateLimitError as exc:
        _log_usage(test, meter)
        raise _Failed(TEST_SUMMARISING, BUSY.format(what="summary")) from exc
    except Exception as exc:  # noqa: BLE001
        _log_usage(test, meter)
        log.warning(
            "process_recording_test: summary failed for %s (%s: %s)",
            context,
            type(exc).__name__,
            exc,
        )
        raise _Failed(
            TEST_SUMMARISING, await did_not_answer(db, campaign_id, "llm")
        ) from exc
    _log_usage(test, meter)
    summary = (summary or "").strip()
    if not summary:
        raise _Failed(
            TEST_SUMMARISING,
            f"{SUMMARY_EMPTY} {await did_not_answer(db, campaign_id, 'llm')}",
        )

    test.summary = summary
    finish(test, TEST_DONE, stage=TEST_SUMMARISING)
    await db.commit()


def _log_usage(test: RecordingTest, meter) -> None:
    """What the summary cost, in the log, labelled as a test.

    ``session_usage`` rows belong to a session (the foreign key is NOT NULL)
    and feed the per-campaign cost rollups, and a test is not a session. So the
    meter's counts go to the log with ``purpose=recording_test``, never the
    transcript or the summary.
    """
    log.info(
        "usage purpose=recording_test test=%s campaign=%s llm_calls=%d "
        "prompt_tokens=%d completion_tokens=%d provider=%s model=%s",
        test.id,
        test.campaign_id,
        meter.calls,
        meter.prompt_tokens,
        meter.completion_tokens,
        meter.provider or "-",
        meter.model or "-",
    )


# ── The sweep ─────────────────────────────────────────────────────────────────


async def sweep(db: AsyncSession, now: datetime | None = None) -> dict[str, int]:
    """Settle what no page and no bot will settle, and forget unkept results.

    * A test still ``recording`` or ``handing_over`` well past its own length
      was lost with the bot (a crash mid-test: startup recovery ignores
      ``tests/`` on purpose) — ``failed`` at that stage.
    * One stuck ``transcribing`` or ``summarising`` lost its worker.
    * An unkept run older than a day is deleted: its page was never closed.
    * Any finished run whose audio is still on disk loses it (D150).
    """
    now = now or datetime.now(timezone.utc)
    counts = {"lost": 0, "stalled": 0, "forgotten": 0, "audio": 0, "orphans": 0}

    running = (
        await db.scalars(
            select(RecordingTest).where(
                RecordingTest.status.in_(
                    (
                        TEST_RECORDING,
                        TEST_HANDING_OVER,
                        TEST_TRANSCRIBING,
                        TEST_SUMMARISING,
                    )
                )
            )
        )
    ).all()
    for test in running:
        started = test.created_at
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        if test.status in (TEST_RECORDING, TEST_HANDING_OVER):
            if now > started + timedelta(seconds=test.seconds) + HANDOFF_GRACE:
                fail(test, test.status, BOT_LOST, now)
                counts["lost"] += 1
        else:
            since = stage_started_at(test, test.status) or started
            if now > since + PROCESSING_GRACE:
                fail(test, test.status, PROCESSING_LOST, now)
                counts["stalled"] += 1

    leftover = (
        await db.scalars(
            select(RecordingTest).where(
                RecordingTest.status.in_(tuple(FINISHED_STATUSES)),
                RecordingTest.audio_deleted_at.is_(None),
            )
        )
    ).all()
    for test in leftover:
        if delete_audio(test, now):
            counts["audio"] += 1

    forgotten = (
        await db.scalars(
            select(RecordingTest).where(
                RecordingTest.keep.is_(False),
                RecordingTest.created_at < now - UNKEPT_LIFETIME,
            )
        )
    ).all()
    for test in forgotten:
        _remove_dir(audio_dir_for(test.id))
    if forgotten:
        await db.execute(
            delete(RecordingTest).where(
                RecordingTest.id.in_([test.id for test in forgotten])
            )
        )
        counts["forgotten"] = len(forgotten)

    counts["orphans"] = await _clear_orphan_folders(db, now)

    await db.commit()
    if any(counts.values()):
        log.info("sweep_recording_tests: %s", counts)
    return counts


async def _clear_orphan_folders(db: AsyncSession, now: datetime) -> int:
    """Test audio with no row left to own it — the GM deleted the test, or its
    campaign went — after an hour, so a handoff in flight is never raced.

    Only UUID-named folders under ``tests/``: anything else was not written by
    the bot and is not this sweep's to touch.
    """
    from app.services.audio_path_service import get_audio_root

    base = get_audio_root() / TESTS_DIRNAME
    if not base.is_dir():
        return 0
    known = {str(i) for i in (await db.scalars(select(RecordingTest.id))).all()}
    cutoff = (now - timedelta(hours=1)).timestamp()
    removed = 0
    for folder in base.iterdir():
        try:
            uuid.UUID(folder.name)
        except ValueError:
            continue
        try:
            if not folder.is_dir() or folder.name in known:
                continue
            if folder.stat().st_mtime > cutoff:
                continue
        except OSError:
            continue
        _remove_dir(folder)
        removed += 1
    return removed
