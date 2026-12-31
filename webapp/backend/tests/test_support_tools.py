"""Admin → Problems, and what an administrator can do about them (#1396)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.config import settings
from app.models.audit_log import AuditLog
from app.models.generation_result import GenerationResult
from app.models.map import Atlas, Map
from app.models.notification import Notification
from app.models.session import (
    AudioProcessingStatus,
    LoreGenerationStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.services import post_session_tasks, recording_runs, support_service

NOW = datetime.now(timezone.utc)
LONG_AGO = NOW - timedelta(hours=3)
SECRET = "Kira betrays the duke"


async def _session(db, campaign, user, *, moved=None, **values) -> Session:
    folder = Path(settings.audio_temp_dir) / str(uuid.uuid4())
    folder.mkdir(parents=True)
    session = Session(
        campaign_id=campaign.id,
        title=SECRET,
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=user.id,
        **{"audio_file_path": str(folder), **values},
    )
    if moved is not None:
        session.audio_processing_progress_at = moved
    db.add(session)
    await db.commit()
    return session


async def _problems(client) -> list[dict]:
    r = await client.get("/api/admin/problems")
    assert r.status_code == 200, r.text
    assert SECRET not in r.text
    return r.json()


async def _press(client, session, path):
    """The request, with what it queued."""
    sent: list = []

    async def take(task, *args, **kwargs):
        sent.append((task.name.rsplit(".", 1)[-1], args, kwargs))

    with (
        patch("app.routers.admin.enqueue", take),
        patch("app.enqueue.enqueue", take),
    ):
        r = await client.post(f"/api/admin/sessions/{session.id}/{path}")
    return r, sent


async def _told(db, session) -> list[tuple[uuid.UUID, str]]:
    rows = await db.scalars(
        select(Notification).where(Notification.subject_id == session.id)
    )
    return [(row.user_id, row.kind) for row in rows]


# ── The list ─────────────────────────────────────────────────────────────────


async def test_a_server_where_nothing_failed(admin_client):
    assert await _problems(admin_client) == []


@pytest.mark.parametrize(
    "method, path",
    [
        ("GET", "problems"),
        ("POST", "sessions/{id}/audio/reprocess"),
        ("POST", "sessions/{id}/audio/stop"),
        ("POST", "sessions/{id}/summary/rewrite"),
        ("POST", "sessions/{id}/wiki-suggestions"),
    ],
)
async def test_they_are_for_administrators(gm_client, confirmed_session, method, path):
    url = "/api/admin/" + path.format(id=confirmed_session.id)
    assert (await gm_client.request(method, url)).status_code == 403


async def test_a_recording_that_failed(admin_client, db, campaign, gm_user):
    session = await _session(
        db,
        campaign,
        gm_user,
        audio_processing_status=AudioProcessingStatus.failed,
        audio_processing_error="All connection attempts failed",
    )
    (problem,) = await _problems(admin_client)
    assert problem["kind"] == "recording"
    assert problem["campaign_name"] == campaign.name
    assert problem["session_id"] == str(session.id)
    assert problem["reason"] == "The transcriber didn’t answer."
    assert problem["actions"] == ["process"]
    assert (problem["stuck"], problem["replaces"]) == (False, False)

    session.audio_processing_status = AudioProcessingStatus.ready
    await db.commit()
    assert await _problems(admin_client) == []


@pytest.mark.parametrize(
    "stored, shown",
    [
        (None, None),
        ("This recording's folder has no audio files in it.",) * 2,
        (f"unexpected token in '{SECRET}'", support_service.SEE_THE_LOG),
        (f'{{"summary": "{SECRET}"}}', support_service.SEE_THE_LOG),
        # The app's own sentences for the GMs, which name people.
        (
            "Transcription returned nothing for 1 speaker(s) who were sent: 'Wes' "
            "(80s of speech). Refusing to build a transcript.",
            "Someone spoke in this recording, and the transcript has nothing they "
            "said.",
        ),
        (
            "Track for 'Wes' covers 20s of a 90s recording (22%). Check the bot.",
            "Someone's part of this recording is shorter than the recording.",
        ),
        ("Wayside Table couldn't read 'Wes.wav'.", support_service.SEE_THE_LOG),
    ],
)
def test_a_reason_is_a_sentence_or_isnt_shown(stored, shown):
    assert support_service.reason(stored) == shown


async def test_only_a_quiet_recording_is_stuck(admin_client, db, campaign, gm_user):
    await _session(
        db,
        campaign,
        gm_user,
        audio_processing_status=AudioProcessingStatus.processing,
        # A long one: it started hours ago, and somebody is on it.
        audio_processing_started_at=LONG_AGO,
    )
    assert await _problems(admin_client) == []
    await _session(
        db,
        campaign,
        gm_user,
        audio_processing_status=AudioProcessingStatus.processing,
        moved=LONG_AGO,
    )
    (problem,) = await _problems(admin_client)
    assert problem["stuck"] and problem["actions"] == ["stop", "process"]


async def test_an_old_failure_and_a_campaign_in_the_trash(
    admin_client, db, campaign, gm_user
):
    failed = AudioProcessingStatus.failed
    old = NOW - timedelta(days=31)
    await _session(db, campaign, gm_user, audio_processing_status=failed, moved=old)
    assert await _problems(admin_client) == []
    await _session(db, campaign, gm_user, audio_processing_status=failed)
    assert len(await _problems(admin_client)) == 1
    campaign.deleted_at = NOW
    await db.commit()
    assert await _problems(admin_client) == []


async def test_the_other_kinds(admin_client, db, campaign, gm_user):
    session = await _session(
        db,
        campaign,
        gm_user,
        audio_file_path=None,
        lore_generation_status=LoreGenerationStatus.failed,
        lore_generation_progress_at=NOW,
        summary_recompose_status="failed",
        summary_recompose_requested_at=NOW,
    )
    for task in (
        post_session_tasks.TITLE_SUGGESTIONS,
        post_session_tasks.RECAP_EMAIL,
        post_session_tasks.CAMPAIGN_STORYLINE,
    ):
        await post_session_tasks.mark(db, session.id, task, post_session_tasks.FAILED)
    atlas = Atlas(campaign_id=campaign.id, name=SECRET)
    db.add(atlas)
    await db.flush()
    db.add(
        Map(
            campaign_id=campaign.id,
            atlas_id=atlas.id,
            name=SECRET,
            tiles_status="failed",
            tiles_failure_reason="That picture couldn't be read as an image.",
        )
    )
    db.add(GenerationResult(campaign_id=campaign.id, tool_id="npc", status="failed"))
    await db.commit()
    found = {problem["kind"]: problem for problem in await _problems(admin_client)}
    assert set(found) == {
        "wiki_suggestions",
        "summary",
        "titles",
        "recap_email",
        "story",
        "map",
        "prep",
    }
    assert found["wiki_suggestions"]["actions"] == ["wiki_suggestions"]
    # Its audio is gone, so the GM corrects the events again.
    assert (found["summary"]["actions"], found["summary"]["for_gm"]) == ([], "retry")
    assert found["map"]["for_gm"] == "upload"
    assert found["map"]["reason"] == "That picture couldn't be read as an image."


async def test_a_prep_tool_that_worked_since(admin_client, db, campaign):
    def tried(status, minutes):
        return GenerationResult(
            campaign_id=campaign.id,
            tool_id="npc",
            status=status,
            created_at=NOW - timedelta(minutes=minutes),
        )

    db.add_all([tried("failed", 30), tried("failed", 20)])
    await db.commit()
    assert len(await _problems(admin_client)) == 1
    db.add(tried("ready", 10))
    await db.commit()
    assert await _problems(admin_client) == []


# ── The buttons ──────────────────────────────────────────────────────────────


async def test_nothing_is_done_in_a_campaign_in_the_trash(
    admin_client, db, campaign, gm_user
):
    session = await _session(
        db, campaign, gm_user, audio_processing_status=AudioProcessingStatus.failed
    )
    campaign.deleted_at = datetime.now(timezone.utc)
    await db.commit()
    for action in ("audio/reprocess", "summary/rewrite", "wiki-suggestions"):
        r, sent = await _press(admin_client, session, action)
        assert (r.status_code, sent) == (404, []), r.text


@pytest.mark.parametrize("state", ["ready", "failed", "stuck"])
async def test_processing_it_again(admin_client, db, campaign, gm_user, state):
    status = AudioProcessingStatus.processing if state == "stuck" else state
    session = await _session(
        db, campaign, gm_user, audio_processing_status=status, moved=LONG_AGO
    )
    r, sent = await _press(admin_client, session, "audio/reprocess")
    assert r.status_code == 202, r.text
    await db.refresh(session)
    [(task, _args, kwargs)] = sent
    assert task == "process_audio"
    assert kwargs["by_administrator"] is True
    assert kwargs["run"] == recording_runs.name_of(session)
    assert session.audio_processing_status == AudioProcessingStatus.processing
    assert await _told(db, session) == [(gm_user.id, "admin_processing_again")]
    entry = await db.scalar(
        select(AuditLog).where(AuditLog.target_id == str(session.id))
    )
    assert (entry.event, entry.campaign_id) == (
        "admin.audio.reprocess_queued",
        campaign.id,
    )
    assert SECRET not in entry.description


async def test_one_that_is_being_processed_is_left_alone(
    admin_client, db, campaign, gm_user
):
    session = await _session(
        db,
        campaign,
        gm_user,
        audio_processing_status=AudioProcessingStatus.processing,
    )
    for path in ("audio/reprocess", "audio/stop", "summary/rewrite"):
        r, sent = await _press(admin_client, session, path)
        assert (r.status_code, sent) == (409, []), path
    assert await _told(db, session) == []


async def test_stopping_one_that_is_stuck(admin_client, db, campaign, gm_user):
    session = await _session(
        db,
        campaign,
        gm_user,
        audio_processing_status=AudioProcessingStatus.processing,
        audio_processing_started_at=LONG_AGO,
        moved=LONG_AGO,
    )
    run = recording_runs.name_of(session)
    assert not await recording_runs.is_replaced(db, session, run)
    r, sent = await _press(admin_client, session, "audio/stop")
    assert (r.status_code, sent) == (200, []), r.text
    await db.refresh(session)
    assert session.audio_processing_status == AudioProcessingStatus.failed
    assert session.audio_file_path
    assert await _told(db, session) == [(gm_user.id, "admin_stopped_processing")]
    # A worker that has it after all.
    with pytest.raises(recording_runs.RunReplaced):
        await recording_runs.check(db, session, run)


@pytest.mark.parametrize("source", ["discord", "room"])
async def test_a_new_summary(admin_client, db, campaign, gm_user, source):
    session = await _session(
        db,
        campaign,
        gm_user,
        audio_processing_status=AudioProcessingStatus.ready,
        recording_source=source,
        transcript="A: hi",
        summary="They met.",
    )
    r, sent = await _press(admin_client, session, "summary/rewrite")
    assert r.status_code == 202, r.text
    [(task, _args, kwargs)] = sent
    if source == "room":
        assert task == "summarise_session"
    else:
        assert (task, kwargs["from_transcript"]) == ("process_audio", True)
    assert kwargs["by_administrator"] is True
    assert await _told(db, session) == [(gm_user.id, "admin_new_summary")]


async def test_an_approved_session_is_the_gms(admin_client, db, campaign, gm_user):
    session = await _session(
        db,
        campaign,
        gm_user,
        audio_processing_status=AudioProcessingStatus.ready,
        transcript="A: hi",
        summary="They met.",
        content_approved_at=NOW,
    )
    for path in ("audio/reprocess", "summary/rewrite"):
        r, sent = await _press(admin_client, session, path)
        assert (r.status_code, sent) == (409, [])
        assert "Withdraw the approval" in r.json()["detail"]
    rows = (await admin_client.get("/api/admin/recordings")).json()
    assert [(row["can_process_again"], row["can_write_summary"]) for row in rows] == [
        (False, False)
    ]


async def test_suggesting_wiki_updates_again(admin_client, db, campaign, gm_user):
    session = await _session(
        db,
        campaign,
        gm_user,
        summary="They met.",
        lore_generation_status=LoreGenerationStatus.failed,
    )
    with patch("app.routers.campaign_common.require_llm", AsyncMock()):
        r, sent = await _press(admin_client, session, "wiki-suggestions")
    assert r.status_code == 202, r.text
    assert [(task, kwargs) for task, _args, kwargs in sent] == [
        ("generate_lore_proposals", {"by_administrator": True})
    ]
    assert await _told(db, session) == [(gm_user.id, "admin_wiki_suggestions")]


# ── The run ──────────────────────────────────────────────────────────────────


async def test_a_run_is_told_from_the_one_that_took_its_place(db, campaign, gm_user):
    session = await _session(
        db,
        campaign,
        gm_user,
        audio_processing_status=AudioProcessingStatus.processing,
        audio_processing_started_at=LONG_AGO,
    )
    first = recording_runs.name_of(session)
    session.audio_processing_started_at = NOW
    await db.commit()
    assert await recording_runs.is_replaced(db, session, first)
    second = recording_runs.name_of(session)
    assert not await recording_runs.is_replaced(db, session, second)
    # A message from before they carried one.
    assert not await recording_runs.is_replaced(db, session, None)


async def test_what_an_administrator_starts_is_marked():
    from app.services import ai_use

    seen = []

    async def work():
        seen.append(ai_use.by_administrator.get())

    with patch.object(recording_runs, "_beat", AsyncMock()) as beat:
        await recording_runs.carry("s", work(), by_administrator=True)
        await recording_runs.carry("s", work())
    assert seen == [True, False]
    assert beat.await_count == 2
    assert ai_use.by_administrator.get() is False
