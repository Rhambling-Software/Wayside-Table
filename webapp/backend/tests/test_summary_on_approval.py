"""A session's summary reaches Discord only once the GM approves it (D96).

Three halves, each of which used to involve the campaign's channel:

- **Processing** posts nothing there. Success tells the table in Wayside Table
  (the GMs' transcript to review, everyone's recap); failure and the queue
  timeout tell the GMs, and only the GMs, in Wayside Table.
- **The GM still finds out** a summary is waiting — the bell and Home's
  "Needs you" — without the Discord draft that used to be the loudest signal.
- **Approval** is the first and only post. A session processed before D96
  still carries its draft's message id, and the bot deletes that draft first;
  without one it just posts (the bot's side is pinned in
  ``bot/tests/test_notifications.py``).

The processing tests run ``process_audio`` itself through the same seam as
``test_process_audio_system_context``: a stand-in database, the provider calls
stubbed, and the two things this file is about — what is published to the
bot, and which notifications are written — captured rather than stubbed away.
The rows those notifications become are then checked against the real
database separately.
"""

import json
import types
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.notification import Notification, NotificationKind
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.user import User
from app.services import notification_service
from tests.fake_redis import install_fake_redis

BACKEND_ROOT = Path(__file__).resolve().parent.parent

FAKE_SEGMENTS = [
    {"start": 1.0, "end": 4.0, "text": "The accord is signed at the amber gate."},
    {"start": 6.0, "end": 9.0, "text": "Ossian Vale keeps the second copy."},
]


# ── The migration ─────────────────────────────────────────────────────────────


def test_the_failed_transcription_kind_is_still_in_the_chain():
    """Where this revision sits.

    The "one head" pin follows the newest migration (see test_notifications):
    it lived here until ``e9a0b1c2d3f4`` (D97, one notes model) landed on top,
    and moved to ``test_notes_migration``.
    """
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    scripts = ScriptDirectory.from_config(config)

    assert scripts.get_revision("d6e7f8a9b1c2").down_revision == "d7e8f9a0b1c3"
    assert scripts.get_revision("e9a0b1c2d3f4").down_revision == "d6e7f8a9b1c2"


# ── Processing: the seam ──────────────────────────────────────────────────────


@pytest.fixture
def seam(monkeypatch, tmp_path):
    """``process_audio`` with the providers stubbed and its outputs captured.

    Returns ``captured``: ``published`` holds every event handed to the bot by
    any route, and ``notified`` every ``notify_campaign`` call as a dict of its
    keyword arguments. ``fail`` set to True before running makes the summary
    step raise, which is the generic failure path.
    """
    from app.providers.llm import LLMConfig
    from app.services import (
        audio_path_service,
        audio_service,
        bot_pubsub,
        campaign_service,
        game_system_service,
        highlight_finder,
        post_session_tasks,
        recorded_tracks,
        settings_service,
        speaker_service,
        summary_events,
        summary_writer,
        transcript_assembly,
        usage_service,
    )
    from app.services.settings_service import WhisperConfig
    from app.services.speaker_service import SpeakerIdentity
    from app.tasks import recording_tasks

    install_fake_redis(monkeypatch)

    session_dir = tmp_path / "session"
    session_dir.mkdir()
    (session_dir / "222.wav").write_bytes(b"RIFF")
    (session_dir / "speakers.json").write_text(json.dumps({"222": "Priya"}))

    monkeypatch.setattr(
        audio_path_service, "validate_audio_path", lambda *a, **k: session_dir
    )
    monkeypatch.setattr(
        transcript_assembly, "check_tracks_cover_session", lambda *a, **k: None
    )
    monkeypatch.setattr(
        recorded_tracks, "drop_silent_tracks", lambda tracks: (tracks, [])
    )

    campaign = Campaign(
        id=uuid.uuid4(), name="The Amberwake Accord", game_system="Homebrew"
    )

    async def _campaign(*a, **k):
        return campaign

    async def _none(*a, **k):
        return None

    monkeypatch.setattr(campaign_service, "get_campaign_even_in_trash", _campaign)
    monkeypatch.setattr(game_system_service, "resolve_system_prompt_context", _none)

    identity = SpeakerIdentity(
        owner_id="222", label="Ossian Vale", role="player", display_name="priya"
    )

    async def _identities(*a, **k):
        return [identity]

    monkeypatch.setattr(speaker_service, "resolve_speakers", _identities)
    monkeypatch.setattr(
        speaker_service, "format_legend", lambda ids: "Ossian Vale = Ossian Vale"
    )

    async def _whisper(*a, **k):
        return WhisperConfig(
            endpoint_url="http://asr:9000", api_key="", provider="local_whisper"
        )

    async def _llm(*a, **k):
        return LLMConfig(
            endpoint_url="http://gpu:8080", api_key="", model="m", provider="llamacpp"
        )

    async def _beats_mode(*a, **k):
        return settings_service.SUMMARISATION_MODE_BEATS

    monkeypatch.setattr(settings_service, "get_whisper_config", _whisper)
    monkeypatch.setattr(settings_service, "get_llm_config", _llm)
    monkeypatch.setattr(settings_service, "get_vad_config", _none)
    monkeypatch.setattr(settings_service, "get_summarisation_mode", _beats_mode)

    async def _empty_tuple(*a, **k):
        return ()

    async def _empty_frozenset(*a, **k):
        return frozenset()

    async def _empty_dict(*a, **k):
        return {}

    monkeypatch.setattr(recording_tasks, "resolve_asr_vocabulary", _empty_tuple)
    monkeypatch.setattr(recording_tasks, "resolve_person_names", _empty_frozenset)
    monkeypatch.setattr(recording_tasks, "resolve_character_aliases", _empty_dict)

    async def _transcribe(tracks, *a, **k):
        return (
            [
                dict(seg, speaker=tracks[0].label, track_owner_id=tracks[0].owner_id)
                for seg in FAKE_SEGMENTS
            ],
            None,
            None,
        )

    monkeypatch.setattr(audio_service, "transcribe_with_optional_vad", _transcribe)

    captured: dict = {"published": [], "notified": [], "fail": False}

    async def _summarise(*a, **k):
        if captured["fail"]:
            raise RuntimeError("the summariser is down")
        return "The accord was signed at the amber gate."

    async def _highlights(*a, **k):
        return []

    async def _persist(db, session, *, record, identities, model):
        pass

    monkeypatch.setattr(summary_writer, "summarise", _summarise)
    monkeypatch.setattr(highlight_finder, "extract_highlights", _highlights)
    monkeypatch.setattr(recording_tasks, "_persist_summarisation_run", _persist)
    monkeypatch.setattr(recording_tasks, "apply_post_processing_audio_retention", _none)
    monkeypatch.setattr(
        summary_events, "on_session_summary_available", lambda *a, **k: []
    )
    monkeypatch.setattr(post_session_tasks, "record_fanout", _none)

    async def _usage(db, *, status, **kwargs):
        return None

    monkeypatch.setattr(usage_service, "record_session_usage", _usage)

    # What this file is about: every route to the bot, and every notification.
    def _publish(payload, *a, **k):
        captured["published"].append(payload)

    async def _publish_async(payload, *a, **k):
        captured["published"].append(payload)

    from app.tasks import announcement_tasks, reminder_tasks

    for module in (announcement_tasks, reminder_tasks):
        monkeypatch.setattr(module, "publish_bot_event", _publish)
    monkeypatch.setattr(bot_pubsub, "publish_bot_event", _publish)
    monkeypatch.setattr(bot_pubsub, "publish_bot_event_async", _publish_async)

    async def _notify_campaign(db, **kwargs):
        captured["notified"].append(kwargs)
        return []

    monkeypatch.setattr(notification_service, "notify_campaign", _notify_campaign)

    session_id = uuid.uuid4()
    row = types.SimpleNamespace(
        id=session_id,
        campaign_id=campaign.id,
        transcript_updated_at=None,
        audio_processed_at=None,
        canonical_names=[],
        audio_processing_status=AudioProcessingStatus.processing,
        audio_processing_started_at=None,
        audio_processing_error=None,
        title="The Amberwake Accord",
        confirmed_time=None,
    )
    captured["session"] = row
    captured["session_id"] = str(session_id)

    class _Db:
        async def get(self, model, pk):
            return row

        async def scalar(self, *a, **k):
            return None

        async def execute(self, *a, **k):
            return None

        def add(self, obj):
            pass

        async def refresh(self, *a, **k):
            pass

        async def rollback(self):
            pass

        async def commit(self):
            pass

    @asynccontextmanager
    async def _session():
        yield _Db()

    monkeypatch.setattr("app.database.task_session", _session)
    return captured


def _run(seam) -> None:
    from app.tasks.recording_tasks import process_audio

    # A configured guild and channel, so "nothing was posted" cannot be the
    # old `if not guild_id: return` saying it for us.
    process_audio.run(
        seam["session_id"], "/audio/session", "guild-777", "channel-999", 600
    )


def test_a_finished_summary_posts_nothing_to_discord(seam):
    _run(seam)

    assert seam["session"].audio_processing_status == AudioProcessingStatus.ready
    assert seam["published"] == []


def test_a_finished_summary_tells_the_gms_and_the_table_in_the_app(seam):
    """The bell's "A transcript to review" is written by the task itself, not
    as a side effect of the Discord post that no longer happens."""
    _run(seam)

    by_kind = {call["kind"]: call for call in seam["notified"]}
    assert set(by_kind) == {
        NotificationKind.transcript_ready,
        NotificationKind.summary_ready,
    }
    assert by_kind[NotificationKind.transcript_ready]["gm_only"] is True
    assert by_kind[NotificationKind.summary_ready].get("gm_only", False) is False
    for call in seam["notified"]:
        assert call["subject_type"] == "session"
        assert str(call["subject_id"]) == seam["session_id"]


def test_a_failure_posts_nothing_to_discord_and_tells_only_the_gms(seam):
    seam["fail"] = True

    with pytest.raises(RuntimeError, match="the summariser is down"):
        _run(seam)

    assert seam["session"].audio_processing_status == AudioProcessingStatus.failed
    assert seam["published"] == []
    assert len(seam["notified"]) == 1
    call = seam["notified"][0]
    assert call["kind"] == NotificationKind.transcript_failed
    assert call["gm_only"] is True
    assert call["subject_type"] == "session"
    assert str(call["subject_id"]) == seam["session_id"]


# ── Processing: the rows, in the real database ────────────────────────────────


@pytest.fixture
async def second_gm(db: AsyncSession, campaign_with_player: Campaign) -> User:
    user = User(
        oidc_sub=f"gm2-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name="Dana Whitlock",
        email="dana@test.example",
    )
    db.add(user)
    await db.flush()
    db.add(
        CampaignMember(
            campaign_id=campaign_with_player.id, user_id=user.id, role=MemberRole.gm
        )
    )
    await db.flush()
    return user


async def _session(db: AsyncSession, campaign: Campaign, gm_user: User, **fields):
    session = Session(
        campaign_id=campaign.id,
        title="The Amberwake Accord",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        **fields,
    )
    db.add(session)
    await db.flush()
    return session


async def _rows(db: AsyncSession, session: Session, kind: NotificationKind):
    result = await db.execute(
        select(Notification).where(
            Notification.subject_id == session.id, Notification.kind == kind.value
        )
    )
    return result.scalars().all()


async def test_a_failure_reaches_every_gm_and_no_player(
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
    second_gm: User,
):
    from app.tasks.recording_tasks import _notify_gms_processing_failed

    session = await _session(
        db,
        campaign_with_player,
        gm_user,
        audio_processing_status=AudioProcessingStatus.failed,
        audio_processing_error="Whisper endpoint unreachable",
    )

    await _notify_gms_processing_failed(db, session)

    rows = await _rows(db, session, NotificationKind.transcript_failed)
    assert {r.user_id for r in rows} == {gm_user.id, second_gm.id}
    assert player_user.id not in {r.user_id for r in rows}


async def test_a_queue_timeout_tells_the_gms_and_posts_nothing(
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
    same_task_session,
    monkeypatch,
):
    from app.tasks.recording_tasks import _record_audio_queue_timeout

    install_fake_redis(monkeypatch)
    campaign_with_player.guild_id = "guild-777"
    campaign_with_player.notification_channel_id = "channel-999"
    session = await _session(
        db,
        campaign_with_player,
        gm_user,
        audio_processing_status=AudioProcessingStatus.processing,
    )

    publish = MagicMock()
    publish_async = AsyncMock()
    with (
        patch("app.tasks.announcement_tasks.publish_bot_event", publish),
        patch("app.tasks.reminder_tasks.publish_bot_event", publish),
        patch("app.services.bot_pubsub.publish_bot_event", publish),
        patch("app.services.bot_pubsub.publish_bot_event_async", publish_async),
    ):
        await _record_audio_queue_timeout(str(session.id), "our cap was full")

    await db.refresh(session)
    assert session.audio_processing_status == AudioProcessingStatus.failed
    publish.assert_not_called()
    publish_async.assert_not_called()
    rows = await _rows(db, session, NotificationKind.transcript_failed)
    assert {r.user_id for r in rows} == {gm_user.id}


# ── The GM still hears that a summary is waiting ──────────────────────────────


async def test_the_gms_bell_says_there_is_a_transcript_to_review(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    session = await _session(
        db,
        campaign_with_player,
        gm_user,
        audio_processing_status=AudioProcessingStatus.ready,
        summary="The accord was signed at the amber gate.",
    )
    # Exactly what process_audio writes on success, by the same call.
    await notification_service.notify_campaign(
        db,
        kind=NotificationKind.transcript_ready,
        campaign_id=campaign_with_player.id,
        subject_type="session",
        subject_id=session.id,
        gm_only=True,
    )
    await db.flush()

    bell = (await gm_client.get("/api/me/notifications")).json()["items"]
    # A bell row names the session by its number (#760, D86).
    assert f"A transcript to review · Session {session.number}" in [
        i["what"] for i in bell
    ]

    attention = (await gm_client.get("/api/me/attention")).json()["items"]
    waiting = [i for i in attention if i["kind"] == "approve_transcript"]
    assert [i["session_id"] for i in waiting] == [str(session.id)]


async def test_the_gms_bell_says_a_recording_failed(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    from app.tasks.recording_tasks import _notify_gms_processing_failed

    session = await _session(
        db,
        campaign_with_player,
        gm_user,
        audio_processing_status=AudioProcessingStatus.failed,
    )
    await _notify_gms_processing_failed(db, session)

    bell = (await gm_client.get("/api/me/notifications")).json()["items"]
    failed = [i for i in bell if i["kind"] == "transcript_failed"]
    assert [i["what"] for i in failed] == [
        f"Wayside Table couldn't transcribe a recording · Session {session.number}"
    ]
    # Straight to the Review tab, where Try again is (#730, lane 4).
    assert failed[0]["href"] == f"/sessions/{session.id}/review"


async def test_a_player_never_hears_about_a_failure(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    from app.tasks.recording_tasks import _notify_gms_processing_failed

    session = await _session(
        db,
        campaign_with_player,
        gm_user,
        audio_processing_status=AudioProcessingStatus.failed,
    )
    await _notify_gms_processing_failed(db, session)

    bell = (await player_client.get("/api/me/notifications")).json()["items"]
    assert [i for i in bell if i["kind"] == "transcript_failed"] == []


# ── Approval is the first and only post ───────────────────────────────────────


async def _approve(gm_client: AsyncClient, session: Session) -> list[dict]:
    with (
        patch(
            "app.services.bot_pubsub.publish_bot_event_async", new_callable=AsyncMock
        ) as publish,
        patch("app.tasks.wiki_tasks.generate_lore_proposals"),
    ):
        resp = await gm_client.post(f"/api/sessions/{session.id}/approve")
    assert resp.status_code == 200, resp.text
    return [c.args[0] for c in publish.call_args_list]


async def test_approval_of_an_older_session_carries_its_draft_to_delete(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    """Processed before D96: a draft is in the channel, and approval replaces
    it exactly as it always has — the bot deletes that message, then posts."""
    campaign.guild_id = "guild-777"
    campaign.notification_channel_id = "channel-999"
    session = await _session(
        db,
        campaign,
        gm_user,
        audio_processing_status=AudioProcessingStatus.ready,
        summary="The accord was signed at the amber gate.",
        summary_discord_message_id="555444333222111000",
    )

    published = await _approve(gm_client, session)

    assert len(published) == 1
    assert published[0]["event_type"] == "session_summary_approved"
    assert published[0]["channel_id"] == "channel-999"
    extra = published[0]["extra"]
    assert extra["summary_discord_message_id"] == "555444333222111000"
    assert extra["summary"] == "The accord was signed at the amber gate."


async def test_approval_without_a_draft_just_posts(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    """The D96 case: nothing was posted at processing, so there is nothing to
    delete. The id travels as null, which the bot reads as "just post"."""
    campaign.guild_id = "guild-777"
    campaign.notification_channel_id = "channel-999"
    session = await _session(
        db,
        campaign,
        gm_user,
        audio_processing_status=AudioProcessingStatus.ready,
        summary="The accord was signed at the amber gate.",
    )

    published = await _approve(gm_client, session)

    assert len(published) == 1
    assert published[0]["event_type"] == "session_summary_approved"
    assert published[0]["extra"]["summary_discord_message_id"] is None
    assert published[0]["extra"]["summary"] == (
        "The accord was signed at the amber gate."
    )
