"""Test the bot (D124, #824, lane 10 PR 6): the server.

* the GM's endpoints — start (and every refusal in words), watch, stop, list,
  delete;
* the bot's handoff, ``POST /api/bot/recording-tests/{id}/audio``;
* ``process_recording_test``'s run: transcribe, delete the audio (D150),
  summarise, and **tell nobody** (D124);
* the sweep, and how the rest of the backend reads a test's live status: never
  as this session, never as the table being live.

One signed-in client per test (see conftest). The bot and Redis are faked.
"""

from __future__ import annotations

import math
import os
import struct
import uuid
import wave
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.app_setting import AppSetting
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.platform_link import PlatformLink, PlatformType
from app.models.recording_test import RecordingTest
from app.models.user import User
from app.services import recording_test_service

GUILD = "guild-824"
CACHED = "app.services.bot_pubsub.get_cached_recording_status"


# ── Helpers ──────────────────────────────────────────────────────────────────


@pytest.fixture
def audio_root(tmp_path, monkeypatch):
    """The shared audio_temp volume, in a scratch directory."""
    root = tmp_path / "audio"
    root.mkdir()
    monkeypatch.setattr("app.config.settings.audio_temp_dir", str(root))
    return root.resolve()


async def _bot_ready(db: AsyncSession, campaign: Campaign, *, channel=True) -> None:
    campaign.name = "The Amberwake Accord"
    campaign.guild_id = GUILD
    campaign.notification_channel_id = "channel-824" if channel else None
    db.add(AppSetting(key="bot_url", value={"url": "http://bot:8080"}))
    db.add(AppSetting(key="bot_api_key", value={"key": "secret-key"}))
    await db.flush()


def _bot_answers(status_code: int, body) -> MagicMock:
    response = MagicMock()
    response.status_code = status_code
    if isinstance(body, Exception):
        response.json.side_effect = body
    else:
        response.json.return_value = body
    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    client.post = AsyncMock(return_value=response)
    return client


async def _user(db: AsyncSession, name: str) -> User:
    user = User(
        oidc_sub=f"sub-{name}-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name=name,
        email=f"{name.lower()}-{uuid.uuid4().hex[:6]}@test.example",
    )
    db.add(user)
    await db.flush()
    return user


async def _member(
    db: AsyncSession,
    campaign: Campaign,
    user: User,
    discord_id: str,
    role=MemberRole.player,
) -> None:
    if role is not None:
        db.add(CampaignMember(campaign_id=campaign.id, user_id=user.id, role=role))
    db.add(
        PlatformLink(
            user_id=user.id,
            platform=PlatformType.discord,
            platform_user_id=discord_id,
            verified_at=datetime.now(timezone.utc),
        )
    )
    await db.flush()


async def _test(
    db: AsyncSession,
    campaign: Campaign,
    gm: User,
    *,
    status: str = "recording",
    keep: bool = False,
    created_at: datetime | None = None,
    **extra,
) -> RecordingTest:
    test = RecordingTest(
        campaign_id=campaign.id,
        started_by=gm.id,
        keep=keep,
        status=status,
        **extra,
    )
    if created_at is not None:
        test.created_at = created_at
    recording_test_service.stamp(
        test, "recording", started=created_at or datetime.now(timezone.utc)
    )
    db.add(test)
    await db.flush()
    return test


def _wav(path: Path, seconds: float = 1.0, *, loud: bool = True) -> None:
    """A 16 kHz mono WAV: a tone, or silence."""
    rate = 16_000
    frames = bytearray()
    for i in range(int(rate * seconds)):
        sample = int(8000 * math.sin(2 * math.pi * 440 * i / rate)) if loud else 0
        frames += struct.pack("<h", sample)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(bytes(frames))


def _handed_over(
    audio_root: Path, test: RecordingTest, speakers: dict[str, str]
) -> Path:
    folder = audio_root / "tests" / str(test.id)
    folder.mkdir(parents=True)
    for discord_id in speakers:
        _wav(folder / f"{discord_id}.wav")
    import json

    (folder / "speakers.json").write_text(json.dumps(speakers))
    return folder


# ── Starting one ─────────────────────────────────────────────────────────────


async def test_a_gm_starts_a_test_and_the_bot_is_asked_for_thirty_seconds(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    await _bot_ready(db, campaign)
    bot = _bot_answers(
        200, {"started": True, "voice_channel": "The Accord", "announced_in": "channel"}
    )

    with patch(CACHED, AsyncMock(return_value=None)), patch(
        "httpx.AsyncClient", return_value=bot
    ):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/recording-tests", json={"keep": True}
        )

    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["status"] == "recording"
    assert body["keep"] is True
    assert body["seconds"] == 30
    assert body["voice_channel"] == "The Accord"
    assert body["announced_in"] == "channel"
    assert body["started_by_name"] == gm_user.effective_display_name
    assert "started_at" in body["stages"]["recording"]

    (url,) = bot.post.await_args.args
    assert url == "http://bot:8080/record/test"
    sent = bot.post.await_args.kwargs["json"]
    assert sent == {
        "test_id": body["id"],
        "guild_id": GUILD,
        "seconds": 30,
        "campaign_name": "The Amberwake Accord",
        "started_by": gm_user.effective_display_name,
        "channel_id": "channel-824",
        "chime": True,
    }
    row = await db.get(RecordingTest, uuid.UUID(body["id"]))
    assert row is not None and row.campaign_id == campaign.id


async def test_a_campaign_with_no_channel_sends_none(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    """The bot announces in the voice channel's own chat instead (D171)."""
    await _bot_ready(db, campaign, channel=False)
    bot = _bot_answers(
        200, {"started": True, "voice_channel": "The Accord", "announced_in": None}
    )

    with patch(CACHED, AsyncMock(return_value=None)), patch(
        "httpx.AsyncClient", return_value=bot
    ):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/recording-tests", json={}
        )

    assert resp.status_code == 202
    assert "channel_id" not in bot.post.await_args.kwargs["json"]
    # Nobody could be told: recorded anyway, and the page is told so (D171).
    assert resp.json()["announced_in"] is None
    assert resp.json()["keep"] is False


async def test_no_discord_server_is_a_400(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/recording-tests", json={}
    )
    assert resp.status_code == 400
    assert resp.json() == {
        "detail": "This campaign isn't connected to a Discord server."
    }


async def test_a_bot_that_is_not_set_up_names_the_administrator(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    """D146: the words name the server's administrator, from About this server,
    rather than linking into Admin."""
    campaign.guild_id = GUILD
    db.add(AppSetting(key="site_about", value={"operator_name": "Sam Reyes"}))
    await db.flush()

    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/recording-tests", json={}
    )

    assert resp.status_code == 503
    assert resp.json()["detail"] == (
        "The bot isn't set up on this server. Only the server's administrator, "
        "Sam Reyes, can set it up."
    )


@pytest.mark.parametrize(
    "status_code, body, detail",
    [
        (
            404,
            ValueError("404: Not Found is not JSON"),
            "The bot needs updating before it can run a test.",
        ),
        (
            409,
            {"detail": "Nobody is in a voice channel. Join one, then test."},
            "Nobody is in a voice channel. Join one, then test.",
        ),
    ],
    ids=["too-old", "nobody-in-voice"],
)
async def test_a_refusal_is_said_in_words_and_leaves_nothing_behind(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    status_code,
    body,
    detail,
):
    await _bot_ready(db, campaign)
    bot = _bot_answers(status_code, body)

    with patch(CACHED, AsyncMock(return_value=None)), patch(
        "httpx.AsyncClient", return_value=bot
    ):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/recording-tests", json={}
        )

    assert resp.status_code == 409
    assert resp.json() == {"detail": detail}
    assert (await db.scalars(select(RecordingTest))).all() == []


async def test_an_unreachable_bot_is_a_503_and_leaves_nothing_behind(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    await _bot_ready(db, campaign)
    bot = _bot_answers(200, {})
    bot.post.side_effect = ConnectionError("no route to bot")

    with patch(CACHED, AsyncMock(return_value=None)), patch(
        "httpx.AsyncClient", return_value=bot
    ):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/recording-tests", json={}
        )

    assert resp.status_code == 503
    assert resp.json()["detail"].startswith("Couldn't reach the bot.")
    assert "no route" not in resp.json()["detail"]
    assert (await db.scalars(select(RecordingTest))).all() == []


async def test_a_session_already_recording_in_the_server_is_named(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """SE-033's words for a test: whose recording holds the server."""
    await _bot_ready(db, campaign)
    other_owner = await _user(db, "Tomás")
    other = Campaign(name="Hollow & Ash", owner_id=other_owner.id, guild_id=GUILD)
    db.add(other)
    await db.flush()
    from app.models.session import SchedulingMode, Session, SessionStatus

    session = Session(
        campaign_id=other.id,
        title="The Salt Stair",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.in_progress,
        created_by=other_owner.id,
    )
    db.add(session)
    await db.flush()
    bot = _bot_answers(200, {})

    busy = {
        "active": True,
        "session_id": str(session.id),
        "session_title": "The Salt Stair",
    }
    with patch(CACHED, AsyncMock(return_value=busy)), patch(
        "httpx.AsyncClient", return_value=bot
    ):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/recording-tests", json={}
        )

    assert resp.status_code == 409
    assert resp.json() == {"detail": "Already recording Hollow & Ash in this server."}
    bot.post.assert_not_called()


async def test_a_test_already_running_in_the_server_is_named(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign
):
    await _bot_ready(db, campaign)
    bot = _bot_answers(200, {})
    busy = {
        "active": True,
        "test_id": str(uuid.uuid4()),
        "started_by": "Priya Raghunathan",
        "campaign_name": "Hollow & Ash",
    }

    with patch(CACHED, AsyncMock(return_value=busy)), patch(
        "httpx.AsyncClient", return_value=bot
    ):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/recording-tests", json={}
        )

    assert resp.status_code == 409
    assert resp.json() == {
        "detail": "Priya Raghunathan is already testing the bot in this server for Hollow & Ash."
    }
    bot.post.assert_not_called()


async def test_redis_down_still_refuses_a_second_test_of_this_campaign(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    await _bot_ready(db, campaign)
    await _test(db, campaign, gm_user)
    bot = _bot_answers(200, {})

    with patch(CACHED, AsyncMock(side_effect=ConnectionError("redis"))), patch(
        "httpx.AsyncClient", return_value=bot
    ):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/recording-tests", json={}
        )

    assert resp.status_code == 409
    assert "already testing the bot for this campaign" in resp.json()["detail"]
    bot.post.assert_not_called()


async def test_a_player_cannot_start_one(
    player_client: AsyncClient, db: AsyncSession, campaign_with_player: Campaign
):
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/recording-tests", json={}
    )
    assert resp.status_code == 403


# ── Watching, stopping, listing, deleting ─────────────────────────────────────


async def test_while_it_records_the_page_hears_who_the_bot_hears(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """ "Hears Dana, Priya · Marcus is in the channel but silent · someone not
    linked to Wayside Table": members by their Wayside Table names, the rest
    counted and never named."""
    await _bot_ready(db, campaign)
    await _member(db, campaign, gm_user, "d-dana", role=None)
    priya = await _user(db, "Priya")
    await _member(db, campaign, priya, "d-priya")
    marcus = await _user(db, "Marcus")
    await _member(db, campaign, marcus, "d-marcus")
    test = await _test(db, campaign, gm_user)
    live = {
        "active": True,
        "test_id": str(test.id),
        "elapsed_seconds": 18,
        "speakers": [
            {"user_id": "d-dana", "display_name": "dana_gm", "seconds_captured": 12},
            {"user_id": "d-priya", "display_name": "priya", "seconds_captured": 7},
            {"user_id": "d-guest", "display_name": "guest", "seconds_captured": 3},
        ],
        "uncaptured_members": [{"user_id": "d-marcus", "display_name": "marcus"}],
    }

    with patch(CACHED, AsyncMock(return_value=live)):
        resp = await gm_client.get(
            f"/api/campaigns/{campaign.id}/recording-tests/{test.id}"
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "recording"
    assert body["live"]["elapsed_seconds"] == 18
    assert body["live"]["heard"] == {
        "speakers": [
            {"name": gm_user.effective_display_name, "seconds": 12.0},
            {"name": "Priya", "seconds": 7.0},
        ],
        "silent": ["Marcus"],
        "unlinked": 1,
    }


async def test_while_it_records_the_page_hears_whether_the_audio_decodes(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """#1492 follow-up: the bot's live check passes through as one flag, and
    only an explicit ``damaged: true`` sets it."""
    await _bot_ready(db, campaign)
    test = await _test(db, campaign, gm_user)
    base = {"active": True, "test_id": str(test.id), "elapsed_seconds": 18}
    url = f"/api/campaigns/{campaign.id}/recording-tests/{test.id}"

    for health, expected in (
        ({"damaged": True, "undecodable_ratio": 0.9}, True),
        ({"damaged": False, "undecodable_ratio": 0.0}, False),
        ({"damaged": "yes"}, False),
        (None, False),
    ):
        live = dict(base)
        if health is not None:
            live["audio_health"] = health
        with patch(CACHED, AsyncMock(return_value=live)):
            resp = await gm_client.get(url)
        assert resp.status_code == 200
        assert resp.json()["live"]["audio_damaged"] is expected, health


async def test_once_the_bot_stops_saying_so_it_reads_as_handing_over(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    await _bot_ready(db, campaign)
    test = await _test(
        db,
        campaign,
        gm_user,
        created_at=datetime.now(timezone.utc) - timedelta(seconds=40),
    )

    with patch(CACHED, AsyncMock(return_value={"active": False})):
        resp = await gm_client.get(
            f"/api/campaigns/{campaign.id}/recording-tests/{test.id}"
        )

    assert resp.json()["status"] == "handing_over"
    assert resp.json()["live"] is None


async def test_redis_down_is_not_mistaken_for_the_handoff(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    await _bot_ready(db, campaign)
    test = await _test(
        db,
        campaign,
        gm_user,
        created_at=datetime.now(timezone.utc) - timedelta(seconds=40),
    )

    with patch(CACHED, AsyncMock(side_effect=ConnectionError("redis"))):
        resp = await gm_client.get(
            f"/api/campaigns/{campaign.id}/recording-tests/{test.id}"
        )

    assert resp.json()["status"] == "recording"


async def test_stop_early_asks_the_bot_to_stop_only_this_test(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    await _bot_ready(db, campaign)
    test = await _test(db, campaign, gm_user)
    bot = _bot_answers(200, {"stopped": True})

    with patch(CACHED, AsyncMock(return_value=None)), patch(
        "httpx.AsyncClient", return_value=bot
    ):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/recording-tests/{test.id}/stop"
        )

    assert resp.status_code == 200
    assert resp.json()["status"] == "handing_over"
    assert bot.post.await_args.args == ("http://bot:8080/record/stop",)
    assert bot.post.await_args.kwargs["json"] == {
        "guild_id": GUILD,
        "test_id": str(test.id),
    }
    assert test.stages["recording"]["stopped_early"] is True


async def test_stopping_does_not_undo_a_handoff_that_landed_first(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """The bot can hand the audio over before it answers the stop (#1628)."""
    await _bot_ready(db, campaign)
    test = await _test(db, campaign, gm_user)
    bot = _bot_answers(200, {"stopped": True})
    answer = bot.post.return_value

    async def _handed_over_first(*args, **kwargs):
        await db.execute(
            update(RecordingTest)
            .where(RecordingTest.id == test.id)
            .values(status="transcribing")
            .execution_options(synchronize_session=False)
        )
        return answer

    bot.post = AsyncMock(side_effect=_handed_over_first)
    with patch(CACHED, AsyncMock(return_value=None)), patch(
        "httpx.AsyncClient", return_value=bot
    ):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/recording-tests/{test.id}/stop"
        )

    assert resp.json()["status"] == "transcribing"
    await db.refresh(test)
    assert test.status == "transcribing"


async def test_the_list_is_the_kept_runs_and_any_still_running(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    kept = await _test(db, campaign, gm_user, status="done", keep=True)
    await _test(db, campaign, gm_user, status="done", keep=False)
    running = await _test(db, campaign, gm_user, status="transcribing")

    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/recording-tests")

    assert resp.status_code == 200
    assert {t["id"] for t in resp.json()} == {str(kept.id), str(running.id)}


async def test_delete_takes_the_row_and_any_audio(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    audio_root: Path,
):
    test = await _test(db, campaign, gm_user, status="transcribing")
    folder = _handed_over(audio_root, test, {"d-dana": "Dana"})

    resp = await gm_client.delete(
        f"/api/campaigns/{campaign.id}/recording-tests/{test.id}"
    )

    assert resp.status_code == 204
    assert not folder.exists()
    assert (await db.scalars(select(RecordingTest))).all() == []


async def test_another_campaigns_test_is_a_404(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    other = Campaign(name="Elsewhere", owner_id=gm_user.id)
    db.add(other)
    await db.flush()
    theirs = await _test(db, other, gm_user)

    resp = await gm_client.get(
        f"/api/campaigns/{campaign.id}/recording-tests/{theirs.id}"
    )
    assert resp.status_code == 404


# ── The bot's handoff ────────────────────────────────────────────────────────


def _handoff_body(folder: Path, **extra) -> dict:
    return {
        "path": str(folder),
        "guild_id": GUILD,
        "duration_seconds": 30,
        "heard": {
            "speakers": [
                {"discord_user_id": "d-dana", "name": "Dana", "seconds": 11.5}
            ],
            "silent": [],
        },
        **extra,
    }


async def test_the_handoff_queues_the_run_and_stamps_the_stages(
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    audio_root: Path,
):
    await _bot_ready(db, campaign)
    await _member(db, campaign, gm_user, "d-dana", role=None)
    test = await _test(db, campaign, gm_user)
    folder = _handed_over(audio_root, test, {"d-dana": "Dana"})

    with patch("app.routers.bot.enqueue", AsyncMock()) as queued:
        resp = await bot_client.post(
            f"/api/bot/recording-tests/{test.id}/audio", json=_handoff_body(folder)
        )

    assert resp.status_code == 202, resp.text
    assert test.status == "transcribing"
    assert {"recording", "handing_over", "transcribing"} <= set(test.stages)
    assert test.stages["recording"]["finished_at"]
    assert test.heard == {
        "speakers": [{"name": gm_user.effective_display_name, "seconds": 11.5}],
        "silent": [],
        "unlinked": 0,
    }
    task, test_id = queued.await_args.args
    assert task.name == "app.tasks.reminder_tasks.process_recording_test"
    assert test_id == str(test.id)


async def test_a_handoff_whose_audio_did_not_decode_is_flagged(
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    audio_root: Path,
):
    """#1492 follow-up: the bot's verdict rides on the handoff, and only the
    flag is kept, never its per-speaker Discord ids."""
    await _bot_ready(db, campaign)
    await _member(db, campaign, gm_user, "d-dana", role=None)
    test = await _test(db, campaign, gm_user)
    folder = _handed_over(audio_root, test, {"d-dana": "Dana"})
    body = _handoff_body(folder)
    body["heard"]["capture"] = {
        "damaged": True,
        "undecodable_ratio": 0.41,
        "damaged_speakers": ["d-dana"],
    }

    with patch("app.routers.bot.enqueue", AsyncMock()):
        resp = await bot_client.post(
            f"/api/bot/recording-tests/{test.id}/audio", json=body
        )

    assert resp.status_code == 202, resp.text
    assert test.heard["audio_damaged"] is True
    assert "d-dana" not in str(test.heard)


async def test_a_clean_or_older_handoff_carries_no_flag(
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    audio_root: Path,
):
    await _bot_ready(db, campaign)
    await _member(db, campaign, gm_user, "d-dana", role=None)
    test = await _test(db, campaign, gm_user)
    folder = _handed_over(audio_root, test, {"d-dana": "Dana"})
    body = _handoff_body(folder)
    body["heard"]["capture"] = {"damaged": False, "undecodable_ratio": 0.0}

    with patch("app.routers.bot.enqueue", AsyncMock()):
        resp = await bot_client.post(
            f"/api/bot/recording-tests/{test.id}/audio", json=body
        )

    assert resp.status_code == 202, resp.text
    assert "audio_damaged" not in test.heard


async def test_the_handoff_takes_only_this_tests_folder(
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    audio_root: Path,
):
    """Never a session directory, never another test's: the path is exactly
    ``tests/{id}`` under the audio root."""
    await _bot_ready(db, campaign)
    test = await _test(db, campaign, gm_user)
    session_dir = audio_root / str(uuid.uuid4())
    session_dir.mkdir()

    with patch("app.routers.bot.enqueue", AsyncMock()) as queued:
        for path in (session_dir, audio_root / "tests" / str(uuid.uuid4()), "/etc"):
            resp = await bot_client.post(
                f"/api/bot/recording-tests/{test.id}/audio",
                json=_handoff_body(Path(path)),
            )
            assert resp.status_code == 400, path

    queued.assert_not_awaited()
    assert test.status == "recording"


async def test_a_test_from_another_server_or_one_already_gone_is_a_404(
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    audio_root: Path,
):
    await _bot_ready(db, campaign)
    test = await _test(db, campaign, gm_user)
    folder = _handed_over(audio_root, test, {"d-dana": "Dana"})

    wrong = await bot_client.post(
        f"/api/bot/recording-tests/{test.id}/audio",
        json=_handoff_body(folder, guild_id="someone-else"),
    )
    gone = await bot_client.post(
        f"/api/bot/recording-tests/{uuid.uuid4()}/audio", json=_handoff_body(folder)
    )

    assert wrong.status_code == 404
    assert gone.status_code == 404


async def test_a_second_handoff_is_a_409(
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    audio_root: Path,
):
    await _bot_ready(db, campaign)
    test = await _test(db, campaign, gm_user, status="transcribing")
    folder = _handed_over(audio_root, test, {"d-dana": "Dana"})

    resp = await bot_client.post(
        f"/api/bot/recording-tests/{test.id}/audio", json=_handoff_body(folder)
    )
    assert resp.status_code == 409


async def test_nobody_heard_fails_at_recording_and_deletes_the_audio(
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    audio_root: Path,
):
    await _bot_ready(db, campaign)
    test = await _test(db, campaign, gm_user)
    folder = _handed_over(audio_root, test, {})

    with patch("app.routers.bot.enqueue", AsyncMock()) as queued:
        resp = await bot_client.post(
            f"/api/bot/recording-tests/{test.id}/audio",
            json=_handoff_body(
                folder,
                heard={
                    "speakers": [],
                    "silent": [{"discord_user_id": "d-x", "name": "x"}],
                },
            ),
        )

    assert resp.status_code == 202
    queued.assert_not_awaited()
    assert test.status == "failed"
    assert test.failed_stage == "recording"
    assert test.error == recording_test_service.NOBODY_HEARD
    assert test.heard["unlinked"] == 1
    assert not folder.exists()
    assert test.audio_deleted_at is not None


async def test_stopped_early_before_anyone_spoke_is_stopped_not_failed(
    bot_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    audio_root: Path,
):
    await _bot_ready(db, campaign)
    test = await _test(db, campaign, gm_user)
    folder = _handed_over(audio_root, test, {})

    resp = await bot_client.post(
        f"/api/bot/recording-tests/{test.id}/audio",
        json=_handoff_body(
            folder, duration_seconds=4, stopped_early=True, heard={"speakers": []}
        ),
    )

    assert resp.status_code == 202
    assert test.status == "stopped"
    assert test.failed_stage is None and test.error is None
    assert not folder.exists()


# ── The run ──────────────────────────────────────────────────────────────────


def _configs(whisper=True, llm=True):
    whisper_cfg = SimpleNamespace(
        endpoint_url="http://whisper:9000",
        api_key="",
        provider="",
        model="",
        campaign_address=False,
    )
    llm_cfg = SimpleNamespace(
        endpoint_url="http://llm:8080",
        api_key="",
        model="m",
        provider="",
        context_tokens=8192,
        campaign_address=False,
    )
    return (
        patch(
            "app.services.settings_service.get_whisper_config",
            AsyncMock(return_value=whisper_cfg if whisper else None),
        ),
        patch(
            "app.services.settings_service.get_llm_config",
            AsyncMock(return_value=llm_cfg if llm else None),
        ),
        patch(
            "app.tasks.recording_tasks.resolve_asr_vocabulary",
            AsyncMock(return_value=()),
        ),
        patch(
            "app.tasks.recording_tasks.resolve_person_names",
            AsyncMock(return_value=frozenset()),
        ),
    )


def _segments(*lines):
    return (
        [
            {
                "start": float(i * 3),
                "end": float(i * 3 + 2),
                "text": text,
                "speaker": who,
                "track_owner_id": owner,
            }
            for i, (owner, who, text) in enumerate(lines)
        ],
        None,
        None,
    )


async def _run(db, test, *, transcribe, summary="Dana checked the bot could hear her."):
    patches = _configs()
    with patches[0], patches[1], patches[2], patches[3], patch(
        "app.services.audio_service.transcribe_with_optional_vad",
        AsyncMock(**transcribe),
    ) as asr, patch(
        "app.services.llm_service.generate_structured_text",
        AsyncMock(**summary)
        if isinstance(summary, dict)
        else AsyncMock(return_value=summary),
    ) as llm, patch(
        "app.services.notification_service.notify", AsyncMock()
    ) as notify, patch(
        "app.services.bot_pubsub.publish_bot_event_async", AsyncMock()
    ) as bot_event:
        await recording_test_service.run(db, test.id)
    return asr, llm, notify, bot_event


async def test_a_run_transcribes_deletes_the_audio_summarises_and_tells_nobody(
    db: AsyncSession, campaign: Campaign, gm_user: User, audio_root: Path
):
    await _member(db, campaign, gm_user, "d-dana", role=None)
    test = await _test(db, campaign, gm_user, status="transcribing")
    folder = _handed_over(audio_root, test, {"d-dana": "Dana"})

    asr, llm, notify, bot_event = await _run(
        db,
        test,
        transcribe={
            "return_value": _segments(
                ("d-dana", "GM", "Testing, one, two, can you hear me?")
            )
        },
    )

    assert test.status == "done", test.error
    assert "Testing, one, two" in test.transcript
    assert test.summary == "Dana checked the bot could hear her."
    assert {"transcribing", "summarising"} <= set(test.stages)
    assert test.stages["summarising"]["finished_at"]
    assert test.finished_at is not None
    # D150: the audio went the moment it was transcribed.
    assert not folder.exists()
    assert test.audio_deleted_at is not None
    # D124: nothing a test produces reaches anyone.
    notify.assert_not_awaited()
    bot_event.assert_not_awaited()
    # The campaign's own models, as a session would use.
    assert asr.await_args.args[1] == "http://whisper:9000"
    assert llm.await_args.kwargs["json_mode"] is False


@pytest.mark.parametrize(
    "queues, off",
    [({"celery"}, True), ({"celery", "recordings"}, None), (None, None)],
)
async def test_it_says_when_no_worker_takes_real_recordings(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    audio_root: Path,
    monkeypatch,
    queues,
    off,
):
    """Also when the test itself fails: the two are fixed apart (#1877)."""
    from app.services import workers

    monkeypatch.setattr(workers, "_ask", lambda wait: queues)
    test = await _test(db, campaign, gm_user, status="transcribing")
    _handed_over(audio_root, test, {"d-dana": "Dana"})
    await _run(db, test, transcribe={"side_effect": OSError("off")})
    await db.refresh(test)
    assert test.status == "failed"
    assert (test.heard or {}).get("recordings_off") is off


async def test_the_summary_prompt_carries_the_speakers_pronouns(
    db: AsyncSession, campaign: Campaign, gm_user: User, audio_root: Path
):
    """#1378: a test's summary is told the pronouns of who was heard."""
    await _member(db, campaign, gm_user, "d-dana", role=None)
    gm_user.pronouns = "they/them"
    await db.flush()
    test = await _test(db, campaign, gm_user, status="transcribing")
    _handed_over(audio_root, test, {"d-dana": "Dana"})

    _asr, llm, _notify, _bot_event = await _run(
        db,
        test,
        transcribe={"return_value": _segments(("d-dana", "GM", "Testing, one, two."))},
    )

    assert test.status == "done", test.error
    prompt = llm.await_args.args[0]
    assert "Pronouns, for the people who have given theirs:" in prompt
    assert "they/them (they, them, their, theirs, themselves)" in prompt
    assert prompt.index("they/them (they") < prompt.index("Transcript:")


async def test_a_failed_summary_keeps_the_transcript_and_says_who_can_fix_it(
    db: AsyncSession, campaign: Campaign, gm_user: User, audio_root: Path
):
    test = await _test(db, campaign, gm_user, status="transcribing")
    folder = _handed_over(audio_root, test, {"d-dana": "Dana"})

    await _run(
        db,
        test,
        transcribe={"return_value": _segments(("d-dana", "Dana", "Hello there."))},
        summary={"side_effect": RuntimeError("connection refused to 10.0.0.1")},
    )

    assert test.status == "failed"
    assert test.failed_stage == "summarising"
    assert test.error == (
        "The server's summary model didn't answer properly. It may be off or "
        "restarting. The server's administrator can check it."
    )
    assert "10.0.0.1" not in test.error
    assert "Hello there." in test.transcript
    assert not folder.exists()


async def test_a_failed_transcription_fails_there_and_deletes_the_audio(
    db: AsyncSession, campaign: Campaign, gm_user: User, audio_root: Path
):
    test = await _test(db, campaign, gm_user, status="transcribing")
    folder = _handed_over(audio_root, test, {"d-dana": "Dana"})

    _, llm, _, _ = await _run(
        db, test, transcribe={"side_effect": RuntimeError("Whisper 500 at /v1")}
    )

    assert test.status == "failed"
    assert test.failed_stage == "transcribing"
    assert "transcription model didn't answer" in test.error
    assert test.transcript is None
    llm.assert_not_awaited()
    assert not folder.exists()


async def test_a_server_that_is_off_is_known_before_anything_is_sent(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    audio_root: Path,
    monkeypatch,
):
    from app.services import recording_runs

    monkeypatch.setattr(recording_runs, "server_is_off", AsyncMock(return_value=True))
    test = await _test(db, campaign, gm_user, status="transcribing")
    folder = _handed_over(audio_root, test, {"d-dana": "Dana"})
    asr, *_ = await _run(db, test, transcribe={"return_value": ([], None, None)})
    asr.assert_not_awaited()
    assert test.failed_stage == "transcribing"
    assert "may be off" in test.error
    assert not folder.exists()


async def test_only_hallucinations_is_nothing_intelligible(
    db: AsyncSession, campaign: Campaign, gm_user: User, audio_root: Path
):
    test = await _test(db, campaign, gm_user, status="transcribing")
    _handed_over(audio_root, test, {"d-dana": "Dana"})

    await _run(
        db,
        test,
        transcribe={"return_value": _segments(("d-dana", "Dana", "Thank you."))},
    )

    assert test.status == "failed"
    assert test.failed_stage == "transcribing"


async def test_transcription_not_set_up_names_who_can_set_it_up(
    db: AsyncSession, campaign: Campaign, gm_user: User, audio_root: Path
):
    test = await _test(db, campaign, gm_user, status="transcribing")
    _handed_over(audio_root, test, {"d-dana": "Dana"})
    db.add(AppSetting(key="site_about", value={"operator_name": "Sam Reyes"}))
    await db.flush()

    patches = _configs(whisper=False)
    with patches[0], patches[1], patches[2], patches[3]:
        await recording_test_service.run(db, test.id)

    assert test.status == "failed"
    assert test.error == (
        "Transcription isn't set up on this server. Only the server's "
        "administrator, Sam Reyes, can set it up."
    )


async def test_a_campaigns_own_model_is_the_gms_to_fix(
    db: AsyncSession, campaign: Campaign
):
    with patch(
        "app.services.settings_service._campaign_override",
        AsyncMock(return_value=object()),
    ):
        said = await recording_test_service.did_not_answer(db, campaign.id, "asr")
    assert said.startswith("This campaign's own transcription model")
    assert "Settings → Recording, retention & AI" in said


async def test_a_successful_run_writes_a_usage_row_marked_as_a_test(
    db: AsyncSession, campaign: Campaign, gm_user: User, audio_root: Path
):
    """D227: a test's spend counts in the campaign's usage the same way a
    session's does, with no session for it to belong to."""
    from sqlalchemy import select as sa_select

    from app.models.session_usage import SessionUsage

    await _member(db, campaign, gm_user, "d-dana", role=None)
    test = await _test(db, campaign, gm_user, status="transcribing")
    _handed_over(audio_root, test, {"d-dana": "Dana"})

    await _run(
        db,
        test,
        transcribe={
            "return_value": _segments(
                ("d-dana", "GM", "Testing, one, two, can you hear me?")
            )
        },
    )

    row = (
        await db.execute(
            sa_select(SessionUsage).where(SessionUsage.recording_test_id == test.id)
        )
    ).scalar_one()
    assert row.session_id is None
    assert row.purpose == "test"
    assert row.status == "succeeded"
    assert row.asr_provider == "local_whisper"
    # The LLM call itself is mocked out in `_run`, so the meter never sees a
    # real call — the identity fallback is what this checks.
    assert row.llm_calls == 0
    assert row.llm_provider


async def test_a_failed_run_still_writes_a_usage_row(
    db: AsyncSession, campaign: Campaign, gm_user: User, audio_root: Path
):
    """Failures cost money too — see ``usage_service``'s own docstring."""
    from sqlalchemy import select as sa_select

    from app.models.session_usage import SessionUsage

    test = await _test(db, campaign, gm_user, status="transcribing")
    _handed_over(audio_root, test, {"d-dana": "Dana"})

    await _run(db, test, transcribe={"side_effect": RuntimeError("Whisper 500 at /v1")})

    assert test.status == "failed"
    row = (
        await db.execute(
            sa_select(SessionUsage).where(SessionUsage.recording_test_id == test.id)
        )
    ).scalar_one()
    assert row.session_id is None
    assert row.purpose == "test"
    assert row.status == "failed"


async def test_a_test_closed_while_it_ran_just_loses_its_audio(
    db: AsyncSession, campaign: Campaign, gm_user: User, audio_root: Path
):
    test = await _test(db, campaign, gm_user, status="transcribing")
    folder = _handed_over(audio_root, test, {"d-dana": "Dana"})
    test_id = test.id
    await db.delete(test)
    await db.flush()

    await recording_test_service.run(db, test_id)

    assert not folder.exists()


async def test_the_celery_task_runs_on_a_task_session(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    audio_root: Path,
    same_task_session,
):
    from app.tasks.recording_tasks import process_recording_test

    test = await _test(db, campaign, gm_user, status="transcribing")
    _handed_over(audio_root, test, {"d-dana": "Dana"})

    with patch("app.services.recording_test_service.run", AsyncMock()) as run:
        await recording_test_service.run_in_task(str(test.id))

    run.assert_awaited_once()
    assert run.await_args.args[1] == test.id
    assert (
        process_recording_test.name == "app.tasks.reminder_tasks.process_recording_test"
    )


# ── The sweep ────────────────────────────────────────────────────────────────


async def test_the_sweep_settles_lost_tests_and_forgets_unkept_results(
    db: AsyncSession, campaign: Campaign, gm_user: User, audio_root: Path
):
    now = datetime.now(timezone.utc)
    lost = await _test(db, campaign, gm_user, created_at=now - timedelta(minutes=10))
    fresh = await _test(db, campaign, gm_user, created_at=now - timedelta(seconds=20))
    stalled = await _test(
        db,
        campaign,
        gm_user,
        status="transcribing",
        created_at=now - timedelta(hours=2),
    )
    recording_test_service.stamp(
        stalled, "transcribing", started=now - timedelta(hours=2)
    )
    old_unkept = await _test(
        db, campaign, gm_user, status="done", created_at=now - timedelta(days=2)
    )
    old_kept = await _test(
        db,
        campaign,
        gm_user,
        status="done",
        keep=True,
        created_at=now - timedelta(days=2),
    )
    lost_folder = _handed_over(audio_root, lost, {"d-dana": "Dana"})
    orphan = audio_root / "tests" / str(uuid.uuid4())
    orphan.mkdir(parents=True)

    old = (now - timedelta(hours=2)).timestamp()
    os.utime(orphan, (old, old))
    stranger = audio_root / "tests" / "not-a-test"
    stranger.mkdir()
    os.utime(stranger, (old, old))
    # #1600: what the sweep's three safeguards protect.
    waiting = await _test(
        db,
        campaign,
        gm_user,
        status="transcribing",
        created_at=now - timedelta(seconds=30),
    )
    waiting_folder = _handed_over(audio_root, waiting, {"d-dana": "Dana"})
    os.utime(waiting_folder, (old, old))
    arriving = audio_root / "tests" / str(uuid.uuid4())
    arriving.mkdir()
    # A finished, kept run whose audio could not be removed the first time.
    left_folder = _handed_over(audio_root, old_kept, {"d-dana": "Dana"})
    await db.flush()

    counts = await recording_test_service.sweep(db, now)

    assert waiting_folder.exists()
    assert arriving.exists()
    assert not left_folder.exists()
    assert old_kept.audio_deleted_at is not None
    assert lost.status == "failed" and lost.failed_stage == "recording"
    assert lost.error == recording_test_service.BOT_LOST
    assert not lost_folder.exists()
    assert fresh.status == "recording"
    assert stalled.status == "failed" and stalled.failed_stage == "transcribing"
    remaining = {t.id for t in (await db.scalars(select(RecordingTest))).all()}
    assert old_unkept.id not in remaining
    assert old_kept.id in remaining
    assert not orphan.exists()
    assert stranger.exists()
    assert counts["lost"] == 1 and counts["stalled"] == 1 and counts["forgotten"] == 1


# ── How the rest of the backend reads a test ─────────────────────────────────


def test_a_tests_status_is_never_this_session_and_counts_nobody_here():
    from app.services import recording_presence

    payload = {
        "active": True,
        "test_id": str(uuid.uuid4()),
        "started_by": "Dana Whitlock",
        "campaign_name": "The Amberwake Accord",
        "speakers": [{"user_id": "d-priya", "seconds_captured": 4}],
    }
    session_id = uuid.uuid4()
    roster = recording_presence.Roster(
        players_total=1, player_by_discord_id={"d-priya": uuid.uuid4()}
    )

    assert recording_presence.is_other_session(payload, session_id)
    assert recording_presence.here(payload, session_id, roster) is None
    assert recording_presence.bare_other(payload)["test"] == {
        "started_by": "Dana Whitlock",
        "campaign_name": "The Amberwake Accord",
    }


async def test_describe_other_never_looks_a_test_up_as_a_session(db: AsyncSession):
    from app.services import recording_presence

    payload = {
        "active": True,
        "test_id": "t",
        "started_by": "Dana",
        "campaign_name": "A",
    }
    other = await recording_presence.describe_other(db, payload)
    assert other["test"]["started_by"] == "Dana"
    assert other["title"] is None and other["number"] is None


async def test_a_test_never_makes_the_live_bar_say_recording(
    player_client: AsyncClient, db: AsyncSession, campaign_with_player: Campaign
):
    campaign_with_player.guild_id = GUILD
    await db.flush()
    payload = {"active": True, "test_id": str(uuid.uuid4()), "elapsed_seconds": 5}

    with patch(
        "app.services.bot_pubsub.get_cached_recording_status_with_age",
        AsyncMock(return_value=(payload, 1.0)),
    ):
        resp = await player_client.get(f"/api/campaigns/{campaign_with_player.id}/live")

    assert resp.status_code == 200
    assert resp.json()["recording"]["state"] == "none"


async def test_the_session_page_says_who_is_testing_rather_than_going_live(
    gm_client: AsyncClient, db: AsyncSession, campaign: Campaign, gm_user: User
):
    """SE-033's panel, for a test: "Dana is testing the bot for …" (D124), and
    no "here" count, because a test is not this session."""
    from app.models.session import SchedulingMode, Session, SessionStatus

    await _bot_ready(db, campaign)
    session = Session(
        campaign_id=campaign.id,
        title="The Salt Stair",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()
    payload = {
        "active": True,
        "test_id": str(uuid.uuid4()),
        "started_by": "Dana Whitlock",
        "campaign_name": "The Amberwake Accord",
        "elapsed_seconds": 9,
        "speakers": [],
        "uncaptured_members": [],
    }

    with patch(CACHED, AsyncMock(return_value=payload)):
        resp = await gm_client.get(f"/api/sessions/{session.id}/record/live")

    assert resp.status_code == 200
    body = resp.json()
    assert body["other"]["test"] == {
        "started_by": "Dana Whitlock",
        "campaign_name": "The Amberwake Accord",
    }
    assert "here" not in body
