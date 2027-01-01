"""A new summary from the transcript a GM edited (#1868)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from app.models.session import AudioProcessingStatus
from app.models.session_beat import SummarisationRun
from app.models.session_transcript_version import (
    SOURCE_ERASURE,
    SOURCE_GM_EDIT,
    SOURCE_PIPELINE,
    SessionTranscriptVersion,
)
from app.models.text_version import SOURCE_PUT_BACK
from app.services import summary_recompose_service
from tests.test_support_tools import _session

NOW = datetime.now(timezone.utc)
FIRST = "[00:00:01] Kira: We open the dore."
EDITED = "[00:00:01] Kira: We open the door."


async def _summarised(db, campaign, user, **values):
    return await _session(
        db,
        campaign,
        user,
        **{
            "audio_processing_status": AudioProcessingStatus.ready,
            "transcript": FIRST,
            "summary": "They met.",
            **values,
        },
    )


async def _history(db, session, *rows, run=True) -> None:
    """The transcript's versions as (minutes from the run, source, text)."""
    if run:
        db.add(SummarisationRun(session_id=session.id, created_at=NOW))
    for minutes, source, text in rows:
        db.add(
            SessionTranscriptVersion(
                session_id=session.id,
                source=source,
                text=text,
                created_at=NOW + timedelta(minutes=minutes),
            )
        )
        session.transcript = text
    await db.commit()


def _path(session) -> str:
    return f"/api/sessions/{session.id}/summary/from-transcript"


async def _press(client, path, *, down=False):
    send = AsyncMock(side_effect=OSError("redis") if down else None)
    with (
        patch("app.enqueue.enqueue", send),
        patch("app.routers.sessions.enqueue", send),
    ):
        return await client.post(path), send


MADE = (-1, SOURCE_PIPELINE, FIRST)


@pytest.mark.parametrize(
    "rows, edited",
    [
        ([MADE], False),
        ([MADE, (5, SOURCE_GM_EDIT, EDITED)], True),
        ([(-9, SOURCE_PIPELINE, FIRST), (-2, SOURCE_GM_EDIT, EDITED)], False),
        ([MADE, (5, SOURCE_GM_EDIT, EDITED), (6, SOURCE_PUT_BACK, FIRST)], False),
        # The version the run read is pruned: an edit after it still counts.
        ([(5, SOURCE_GM_EDIT, EDITED)], True),
        ([MADE, (5, SOURCE_ERASURE, "[00:00:01] [removed]")], False),
    ],
)
async def test_whether_the_events_follow_an_earlier_text(
    gm_client, db, campaign, gm_user, rows, edited
):
    session = await _summarised(db, campaign, gm_user)
    await _history(db, session, *rows)
    r = await gm_client.get(_path(session))
    assert r.status_code == 200, r.text
    assert r.json() == {"allowed": True, "reason": None, "transcript_edited": edited}


async def test_a_rewrite_from_the_events_does_not_catch_up(
    gm_client, db, campaign, gm_user
):
    session = await _summarised(db, campaign, gm_user)
    await _history(db, session, MADE, (5, SOURCE_GM_EDIT, EDITED))
    run = await db.scalar(
        SummarisationRun.__table__.select().where(
            SummarisationRun.session_id == session.id
        )
    )
    db.add(
        SummarisationRun(
            session_id=session.id,
            recomposed_from_run_id=run,
            created_at=NOW + timedelta(minutes=9),
        )
    )
    await db.commit()
    assert (await gm_client.get(_path(session))).json()["transcript_edited"] is True


async def test_nothing_is_said_without_events(gm_client, db, campaign, gm_user):
    session = await _summarised(db, campaign, gm_user)
    await _history(db, session, (5, SOURCE_GM_EDIT, EDITED), run=False)
    assert (await gm_client.get(_path(session))).json()["transcript_edited"] is False


async def test_a_gm_asks_for_one(gm_client, db, campaign, gm_user):
    session = await _summarised(db, campaign, gm_user, transcript=EDITED)
    r, send = await _press(gm_client, _path(session))
    assert r.status_code == 202, r.text
    [call] = send.await_args_list
    assert call.args[0].name.endswith(".process_audio")
    assert call.kwargs["from_transcript"] is True
    assert "by_administrator" not in call.kwargs
    await db.refresh(session)
    assert session.audio_processing_status == AudioProcessingStatus.processing
    assert session.transcript == EDITED


async def test_only_a_gm_may(player_client, db, campaign_with_player, gm_user):
    session = await _summarised(db, campaign_with_player, gm_user)
    assert (await player_client.get(_path(session))).status_code == 403
    r, send = await _press(player_client, _path(session))
    assert r.status_code == 403
    send.assert_not_awaited()


@pytest.mark.parametrize(
    "values, says",
    [
        ({"content_approved_at": NOW}, "Withdraw the approval"),
        ({"transcript_trashed_at": NOW}, "in the trash"),
        ({"transcript": None}, "no transcript"),
        ({"summary": None}, "no summary yet"),
        ({"audio_processing_status": AudioProcessingStatus.processing}, "already"),
        ({"audio_processing_status": AudioProcessingStatus.failed}, "Try again"),
        ({"audio_file_path": None}, "no longer on this server"),
        ({"audio_file_path": "/nowhere/gone"}, "no longer on this server"),
        (
            {
                "summary_recompose_status": summary_recompose_service.STATUS_PENDING,
                # The time is set in the test: after 30 minutes it counts as lost.
                "summary_recompose_requested_at": None,
            },
            "being rewritten now",
        ),
    ],
)
async def test_when_it_is_refused(gm_client, db, campaign, gm_user, values, says):
    if "summary_recompose_status" in values:
        values = {
            **values,
            "summary_recompose_requested_at": datetime.now(timezone.utc),
        }
    session = await _summarised(db, campaign, gm_user, **values)
    r, send = await _press(gm_client, _path(session))
    assert r.status_code == 409
    assert says in r.json()["detail"]
    send.assert_not_awaited()
    if values.get("audio_file_path") != "/nowhere/gone":  # only the POST looks
        state = (await gm_client.get(_path(session))).json()
        assert (state["allowed"], state["reason"]) == (False, r.json()["detail"])


async def test_try_again_keeps_the_edits_however_often_it_fails(
    gm_client, db, campaign, gm_user
):
    """It looked for a transcript saved since the run began, found none, and
    transcribed the recording over the GM's edits."""
    session = await _summarised(db, campaign, gm_user)
    await _history(db, session, MADE, (5, SOURCE_GM_EDIT, EDITED))
    await _press(gm_client, _path(session))
    for _ in range(2):
        session.audio_processing_status = AudioProcessingStatus.failed
        await db.commit()
        r, send = await _press(gm_client, f"/api/sessions/{session.id}/audio/retry")
        assert r.status_code == 202, r.text
        assert send.await_args.kwargs["from_transcript"] is True
        await db.refresh(session)


async def test_process_again_that_fails_still_transcribes(
    gm_client, db, campaign, gm_user
):
    session = await _summarised(
        db, campaign, gm_user, audio_processing_from_transcript=True
    )
    r, _ = await _press(gm_client, f"/api/sessions/{session.id}/audio/reprocess")
    assert r.status_code == 202, r.text
    session.audio_processing_status = AudioProcessingStatus.failed
    await db.commit()
    r, send = await _press(gm_client, f"/api/sessions/{session.id}/audio/retry")
    assert "from_transcript" not in send.await_args.kwargs


async def test_a_queue_that_is_down_changes_nothing(gm_client, db, campaign, gm_user):
    session = await _summarised(db, campaign, gm_user)
    r, _ = await _press(gm_client, _path(session), down=True)
    assert r.status_code == 503
    assert "summarize the transcript again" in r.json()["detail"]
    await db.refresh(session)
    assert session.audio_processing_status == AudioProcessingStatus.ready
    assert session.audio_processing_from_transcript is False
