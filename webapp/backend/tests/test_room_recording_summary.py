"""``summarise_session``: the summary stage shared with ``process_audio`` (#1541)."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy import select

from app.models.notification import Notification, NotificationKind
from app.models.room_recording import SessionVoice
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.session_summary_version import SessionSummaryVersion
from app.models.session_transcript_version import SessionTranscriptVersion
from app.models.transcript_segment import TranscriptSegment
from app.providers.llm import LLMConfig
from app.services.highlight_finder import HighlightsExtraction


async def test_the_summary_runs_with_the_named_identities_and_publishes_like_discord(
    db, campaign_with_player, gm_user, player_user, same_task_session
):
    s = Session(
        campaign_id=campaign_with_player.id,
        title="Room",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        recording_source="room",
        audio_processing_status=AudioProcessingStatus.processing,
        transcript="[00:00:01] GM: You enter\n[00:00:05] Voice 3: hmm",
        transcript_updated_at=datetime.now(timezone.utc),
        voices_named_at=datetime.now(timezone.utc),
    )
    db.add(s)
    await db.flush()
    for seq, (label, owner, text, v) in enumerate(
        [("GM", "room:x", "You enter", 1), ("Voice 3", "voice-3", "hmm", 3)]
    ):
        db.add(
            TranscriptSegment(
                session_id=s.id,
                seq=seq,
                track_owner_id=owner,
                speaker_label=label,
                start_seconds=seq * 4.0 + 1,
                end_seconds=seq * 4.0 + 3,
                text=text,
                voice_number=v,
            )
        )
    for n, assignment, user in (
        (1, "member", gm_user.id),
        (2, "member", player_user.id),
        (3, None, None),
    ):
        db.add(
            SessionVoice(
                session_id=s.id,
                number=n,
                label=f"SPEAKER_0{n}",
                seconds=1.0,
                turns=1,
                clips=[],
                assignment=assignment,
                user_id=user,
            )
        )
    await db.flush()

    seen = {}

    async def fake_summarise(
        transcript, campaign_name, game_system, llm_cfg, names, **kw
    ):
        seen["legend"] = kw["speaker_legend"]
        seen["identities"] = kw["identities"]
        return "The party entered the cave."

    llm = LLMConfig(
        endpoint_url="http://llm.invalid",
        api_key="",
        model="m",
        context_tokens=8192,
        provider="openai",
    )
    fan_out = MagicMock(return_value=[])
    patches = [
        patch(
            "app.services.settings_service.get_llm_config", AsyncMock(return_value=llm)
        ),
        patch(
            "app.services.settings_service.get_whisper_config",
            AsyncMock(return_value=None),
        ),
        patch("app.services.summary_writer.summarise", fake_summarise),
        patch(
            "app.services.highlight_finder.extract_highlights",
            AsyncMock(return_value=HighlightsExtraction(highlights=[])),
        ),
        patch("app.services.summary_events.on_session_summary_available", fan_out),
        patch("app.services.post_session_tasks.record_fanout", AsyncMock()),
        patch(
            "app.tasks.fact_tasks.suggest_fact_changes",
            SimpleNamespace(delay=MagicMock()),
        ),
    ]
    from app.tasks import room_tasks

    for p in patches:
        p.start()
    try:
        await room_tasks._run_summarise_session(
            SimpleNamespace(request=SimpleNamespace(retries=0)), str(s.id)
        )
    finally:
        for p in patches:
            p.stop()

    await db.refresh(s)
    assert s.summary == "The party entered the cave."
    assert s.audio_processing_status == AudioProcessingStatus.ready
    labels = {i.label: i.role for i in seen["identities"]}
    assert labels["GM"] == "gm"
    assert labels["Voice 3"] == "voice"
    assert "nobody has named" in seen["legend"] and '"someone"' in seen["legend"]
    # The shared stage ran: a summary version, the notices, the fan-out.
    versions = (
        (
            await db.execute(
                select(SessionSummaryVersion).where(
                    SessionSummaryVersion.session_id == s.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(versions) == 1
    fan_out.assert_called_once()
    assert fan_out.call_args.kwargs["first_time"] is True
    kinds = {n.kind for n in (await db.execute(select(Notification))).scalars()}
    assert {
        NotificationKind.transcript_ready.value,
        NotificationKind.summary_ready.value,
    } <= {getattr(k, "value", k) for k in kinds}
    # The transcript was written by naming the voices, not by this stage.
    assert (
        await db.execute(
            select(SessionTranscriptVersion).where(
                SessionTranscriptVersion.session_id == s.id
            )
        )
    ).scalars().all() == []


async def test_the_task_does_nothing_for_a_discord_session(
    db, campaign, gm_user, same_task_session
):
    s = Session(
        campaign_id=campaign.id,
        title="D",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        transcript="x",
    )
    db.add(s)
    await db.flush()
    from app.tasks import room_tasks

    await room_tasks._run_summarise_session(
        SimpleNamespace(request=SimpleNamespace(retries=0)), str(s.id)
    )
    await db.refresh(s)
    assert s.summary is None
