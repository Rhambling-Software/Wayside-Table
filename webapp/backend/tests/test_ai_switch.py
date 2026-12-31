"""A campaign's switch for AI features (#1857): while it is off, nothing from
the campaign goes to any AI, whichever way somebody asks."""

import ast
import asyncio
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.addons import api, policy
from app.models.app_setting import AppSetting
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.generation_result import GenerationResult
from app.models.lore_entry import LoreEntry, LoreType
from app.models.notification import Notification
from app.models.room_recording import RoomRecordingPart
from app.models.session import (
    AudioProcessingStatus,
    LoreGenerationStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.services import ai_switch, ai_use, notification_service, settings_service
from app.services.bot_pubsub import recording_status_key
from app.tasks.llm_task import LlmPolicy, llm_task
from tests.addons.test_ai_questions import APP, run_task

AI_OFF = settings_service.AI_OFF


@pytest.fixture
async def models(db):
    """A server that has both models, so only the switch is in the way."""
    for key in ("whisper_config", "llm_config"):
        row = await db.get(AppSetting, key)
        value = {"endpoint_url": "https://ai.example.com/v1", "model": "m"}
        if row is None:
            db.add(AppSetting(key=key, value=value))
        else:
            row.value = value
    await db.flush()


@pytest.fixture
async def off(db, campaign, models):
    campaign.ai_enabled = False
    await db.flush()
    return campaign


def says_off(resp) -> None:
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == AI_OFF


# ── Nothing is sent ──────────────────────────────────────────────────────────


async def test_the_switch_decides_whether_a_campaign_has_a_model(db, campaign, models):
    pick = (settings_service.get_llm_config, settings_service.get_whisper_config)
    for get in pick:
        assert await get(db, campaign_id=campaign.id) is not None
    campaign.ai_enabled = False
    await db.flush()
    for get in pick:
        assert await get(db, campaign_id=campaign.id) is None
        assert await get(db) is not None, "the server's own checks go on"
    with pytest.raises(settings_service.LlmNotConfiguredError, match="AI features"):
        await settings_service.require_llm_config(db, campaign_id=campaign.id)


async def test_a_campaigns_own_keys_are_no_way_around_it(db, off):
    with patch.object(settings_service, "_campaign_override") as own:
        assert await settings_service.get_llm_config(db, campaign_id=off.id) is None
        assert await settings_service.get_whisper_config(db, campaign_id=off.id) is None
    own.assert_not_called()


#: Picks the server's model for no campaign, and why that is right.
FOR_NO_CAMPAIGN = {
    ("services/preflight_service.py", "run_preflight"): "the server's health",
    (
        "tasks/canary_tasks.py",
        "_provider_canary_async",
    ): "a canned clip, to see if it answers",
    ("routers/users.py", "admin_test_llm"): "an administrator's test",
    ("routers/users.py", "admin_test_whisper"): "an administrator's test",
    ("routers/bot.py", "bot_get_settings"): "says whether there is one",
}


def test_every_other_use_names_its_campaign():
    """Only a pick that names its campaign meets the switch."""
    found = set()
    for path in sorted(APP.rglob("*.py")):
        for top in ast.parse(path.read_text()).body:
            if not isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in ast.walk(top):
                if not isinstance(node, ast.Call):
                    continue
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                if name in {"get_llm_config", "get_whisper_config"}:
                    if len(node.args) < 2 and not node.keywords:
                        found.add((Path(path).relative_to(APP).as_posix(), top.name))
    assert found == set(FOR_NO_CAMPAIGN), "name the campaign, or say here why not"


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("names/describe", {"kind": "npc", "style": "elf", "name": "Odile"}),
        ("workbench/instant_npc/generate", {"params": {}}),
        ("workbench/instant_npc/prefetch", {}),
        ("workbench/instant_npc/draw", {}),
        ("session-title-suggestions/generate", {}),
        ("recording-tests", {}),
        ("lore/{entry}/regenerate-summary", {}),
        ("lore/{entry}/drafts", {"mode": "expand_backstory"}),
    ],
)
async def test_every_button_of_a_campaign(gm_client, db, off, gm_user, path, body):
    entry = LoreEntry(
        campaign_id=off.id,
        entry_type=LoreType.npc,
        title="Odile",
        body="She keeps the ferry.",
        created_by=gm_user.id,
    )
    db.add(entry)
    # What was made while it was on isn't handed out either.
    off.guild_id = "g1"
    await db.flush()
    drawn = AsyncMock(return_value={"name": "Odile"})
    with patch("app.services.workbench_pool_service.draw_from_pool", drawn):
        says_off(
            await gm_client.post(
                f"/api/campaigns/{off.id}/{path.format(entry=entry.id)}", json=body
            )
        )
    drawn.assert_not_called()
    assert (await db.scalars(select(GenerationResult))).all() == []


@pytest.mark.parametrize(
    "path",
    ["lore-proposals/generate", "prep/plan", "audio/retry", "record/start"],
)
async def test_every_button_of_a_session(
    gm_client, db, off, failed_audio_session, path, tmp_path, monkeypatch
):
    monkeypatch.setattr("app.config.settings.audio_temp_dir", str(tmp_path))
    session = failed_audio_session
    folder = tmp_path / str(session.id)
    folder.mkdir()
    session.audio_file_path = str(folder)
    session.summary = "They crossed the bridge."
    off.guild_id = "g1"
    if path == "record/start":
        session.status = SessionStatus.in_progress
    await db.flush()
    with patch("app.services.settings_service.get_bot_url", return_value="http://b"):
        says_off(await gm_client.post(f"/api/sessions/{session.id}/{path}", json={}))
    assert session.audio_processing_status == AudioProcessingStatus.failed
    assert session.lore_generation_status is None


async def test_recording_the_room(gm_client, db, off, confirmed_session):
    confirmed_session.status = SessionStatus.in_progress
    await db.flush()
    for kind in ("mic", "file"):
        says_off(
            await gm_client.post(
                f"/api/sessions/{confirmed_session.id}/room-recording/parts",
                json={
                    "kind": kind,
                    "content_type": "audio/webm;codecs=opus",
                    "filename": "a.webm",
                    "size": 9,
                },
            )
        )


async def test_discords_commands(bot_client, db, off, confirmed_session):
    off.guild_id = "g1"
    confirmed_session.confirmed_time = datetime.now(timezone.utc)
    await db.flush()
    start = f"/api/bot/sessions/{confirmed_session.id}/recording-started?dry_run=true"
    says_off(await bot_client.post(start, json={"guild_id": "g1"}))
    asks = {"question": "Who is Odile?", "discord_user_id": "1"}
    says_off(await bot_client.post("/api/bot/guilds/g1/sessions/ask", json=asks))


@pytest.mark.parametrize("how", [LlmPolicy.SKIP, LlmPolicy.REQUIRE])
async def test_a_job_that_was_waiting(db, off, same_task_session, how):
    reached = AsyncMock()

    @llm_task(task_name="t", subject="campaign", llm=how, feature="wiki.summary")
    async def body(db, obj, llm):
        await llm()
        await reached()

    if how is LlmPolicy.SKIP:
        await body(str(off.id))
    else:
        with pytest.raises(policy.AddonRefused, match="AI features are off"):
            await body(str(off.id))
    reached.assert_not_awaited()


async def test_wiki_suggestions_that_were_waiting(
    db, off, confirmed_session, same_task_session
):
    from app.tasks import wiki_tasks

    confirmed_session.summary = "They crossed the bridge."
    confirmed_session.lore_generation_status = LoreGenerationStatus.pending
    await db.flush()
    await run_task(wiki_tasks.generate_lore_proposals, str(confirmed_session.id))
    await db.refresh(confirmed_session)
    assert confirmed_session.lore_generation_status == LoreGenerationStatus.failed
    assert confirmed_session.lore_generation_error == AI_OFF


async def test_an_extra_is_left_out(db, off):
    assert not await ai_use.allowed(db, off.id, "wiki.merge", None)


async def test_an_invitation_doesnt_say_sessions_are_recorded(
    anon_client, db, off, gm_user
):
    from datetime import timedelta

    from app.models.campaign_invite import CampaignInvite

    off.guild_id = "g1"
    db.add(
        CampaignInvite(
            campaign_id=off.id,
            code="come-in",
            created_by=gm_user.id,
            expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        )
    )
    await db.flush()
    with patch("app.services.settings_service.get_bot_url", return_value="http://b"):
        answer = await anon_client.get("/api/invites/come-in")
        assert answer.json()["records_sessions"] is False
        off.ai_enabled = True
        await db.flush()
        answer = await anon_client.get("/api/invites/come-in")
        assert answer.json()["records_sessions"] is True


# ── The switch itself ────────────────────────────────────────────────────────


async def test_a_new_campaign_starts_with_it_off(gm_client):
    made = await gm_client.post("/api/campaigns", json={"name": "Hollow & Ash"})
    assert made.json()["ai_enabled"] is False
    body = {"name": "Tidewater Nights", "ai_enabled": True}
    made = await gm_client.post("/api/campaigns", json=body)
    assert made.json()["ai_enabled"] is True
    listed = {
        c["name"]: c["ai_enabled"]
        for c in (await gm_client.get("/api/campaigns")).json()
    }
    assert listed == {"Hollow & Ash": False, "Tidewater Nights": True}


async def test_turning_it_on_and_off_tells_the_other_members(
    gm_client, db, campaign_with_player, gm_user, player_user
):
    url = f"/api/campaigns/{campaign_with_player.id}/ai-features"
    for on in (False, False, True):
        resp = await gm_client.put(url, json={"on": on})
        assert resp.json() == {"on": on}
        await db.refresh(campaign_with_player)
        assert campaign_with_player.ai_enabled is on
    told = (
        await db.scalars(select(Notification).order_by(Notification.created_at))
    ).all()
    assert {n.user_id for n in told} == {player_user.id}
    assert sorted(n.kind for n in told) == ["ai_turned_off", "ai_turned_on"]
    said = {(await notification_service.render(db, n, player_user)).what for n in told}
    who = gm_user.effective_display_name
    assert said == {
        f"{who} turned off AI features in Test Campaign. Sessions can’t be recorded",
        f"{who} turned on AI features in Test Campaign. Sessions can be recorded",
    }


async def test_whether_there_are_recordings_to_keep(
    gm_client, db, campaign, confirmed_session
):
    url = f"/api/campaigns/{campaign.id}/ai-features"
    assert (await gm_client.get(url)).json() == {"on": True, "recordings": False}
    confirmed_session.transcript = "Odile: The bridge is out."
    await db.commit()
    assert (await gm_client.get(url)).json() == {"on": True, "recordings": True}


async def test_a_player_cant_and_an_owner_who_plays_can(
    player_client, db, campaign_with_player, player_user
):
    url = f"/api/campaigns/{campaign_with_player.id}/ai-features"
    resp = await player_client.put(url, json={"on": False})
    assert resp.status_code == 403
    campaign_with_player.owner_id = player_user.id
    await db.flush()
    assert (await player_client.put(url, json={"on": False})).status_code == 200


async def test_the_settings_form_cant_change_it(gm_client, db, campaign):
    await gm_client.patch(f"/api/campaigns/{campaign.id}", json={"ai_enabled": False})
    await db.refresh(campaign)
    assert campaign.ai_enabled is True


async def test_not_while_the_room_is_being_recorded(
    gm_client, db, campaign, confirmed_session, gm_user
):
    part = RoomRecordingPart(
        session_id=confirmed_session.id,
        seq=1,
        kind="mic",
        content_type="audio/webm",
        created_by_id=gm_user.id,
    )
    db.add(part)
    await db.flush()
    url = f"/api/campaigns/{campaign.id}/ai-features"
    resp = await gm_client.put(url, json={"on": False})
    assert resp.status_code == 409
    assert resp.json()["session"]["id"] == str(confirmed_session.id)
    assert campaign.ai_enabled is True
    part.closed_at = datetime.now(timezone.utc)
    await db.flush()
    assert (await gm_client.put(url, json={"on": False})).status_code == 200


async def test_not_while_discord_is_recording_it(db, campaign, confirmed_session):
    campaign.guild_id = "g1"
    await db.flush()
    where = "app.services.bot_pubsub.get_cached_recording_status"
    status = {"active": True, "session_id": str(confirmed_session.id)}
    with patch(where, AsyncMock(return_value=status)):
        assert (await ai_switch.being_recorded(db, campaign)).id == confirmed_session.id
    for other in (
        {"active": False, "session_id": str(confirmed_session.id)},
        {"active": True, "test_id": "t"},
        {"active": True, "session_id": str(uuid.uuid4())},
        None,
    ):
        with patch(where, AsyncMock(return_value=other)):
            assert await ai_switch.being_recorded(db, campaign) is None


async def test_what_is_recorded_now_in_all_of_an_owners_campaigns(
    db, campaign, confirmed_session, gm_user, player_user
):
    """In the room or in Discord, and nobody else's (``api.being_recorded``)."""
    campaign.guild_id = "g-owner"
    second = Campaign(name="Second", owner_id=gm_user.id)
    others = Campaign(name="Not theirs", owner_id=player_user.id, guild_id="g-owner")
    db.add_all([second, others])
    await db.flush()
    made = {"scheduling_mode": SchedulingMode.direct, "created_by": gm_user.id}
    in_the_room = Session(campaign_id=second.id, title="Room", **made)
    not_theirs = Session(campaign_id=others.id, title="Other", **made)
    db.add_all([in_the_room, not_theirs])
    await db.flush()
    part = RoomRecordingPart(
        session_id=in_the_room.id,
        seq=1,
        kind="mic",
        content_type="audio/webm",
        created_by_id=gm_user.id,
    )
    db.add(part)
    await db.flush()

    async def now(**status):
        client = AsyncMock()
        client.mget.return_value = [json.dumps(status)]
        with patch("app.services.bot_pubsub.redis_pool.client", lambda: client):
            found = await api.being_recorded(db, gm_user.id)
        client.mget.assert_awaited_once_with([recording_status_key("g-owner")])
        return found

    both = await now(active=True, session_id=str(confirmed_session.id))
    assert both == {confirmed_session.id, in_the_room.id}
    only = {in_the_room.id}
    assert await now(active=False, session_id=str(confirmed_session.id)) == only
    assert await now(active=True, test_id="t") == only
    assert await now(active=True, session_id=str(not_theirs.id)) == only
    # Redis is down: what the database knows still counts.
    assert await api.being_recorded(db, gm_user.id) == only
    part.closed_at = datetime.now(timezone.utc)
    await db.flush()
    assert await now(active=False) == set()


async def test_turning_it_off_cancels_what_is_waiting(
    gm_client, db, campaign, confirmed_session, failed_audio_session, dnd5e_campaign
):
    confirmed_session.audio_processing_status = AudioProcessingStatus.processing
    confirmed_session.audio_processing_waiting = True
    failed_audio_session.lore_generation_status = LoreGenerationStatus.extracting
    elsewhere = Session(
        campaign_id=dnd5e_campaign.id,
        title="Another campaign's",
        scheduling_mode=confirmed_session.scheduling_mode,
        created_by=confirmed_session.created_by,
        audio_processing_status=AudioProcessingStatus.processing,
    )
    db.add(elsewhere)
    await db.flush()
    with patch("app.services.provider_slots.clear_session_wait", AsyncMock()) as clear:
        url = f"/api/campaigns/{campaign.id}/ai-features"
        assert (await gm_client.put(url, json={"on": False})).status_code == 200
    clear.assert_awaited_once_with(str(confirmed_session.id))
    for session in (confirmed_session, failed_audio_session, elsewhere):
        await db.refresh(session)
    assert confirmed_session.audio_processing_status == AudioProcessingStatus.failed
    assert confirmed_session.audio_processing_error == ai_switch.STOPPED
    assert confirmed_session.audio_processing_waiting is False
    assert failed_audio_session.lore_generation_status is None
    assert elsewhere.audio_processing_status == AudioProcessingStatus.processing


async def test_only_members_read_it(player_client, db, campaign, player_user):
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=player_user.id, role=MemberRole.player
        )
    )
    await db.flush()
    body = (await player_client.get(f"/api/campaigns/{campaign.id}")).json()
    assert body["ai_enabled"] is True
    assert isinstance(await db.get(Campaign, campaign.id), Campaign)


# ── What is already at work ──────────────────────────────────────────────────


async def _send(target):
    from app.providers.registry import llm_provider_for
    from app.services import llm_transport

    return await llm_transport.send(
        "Hollow Ash", target, provider=llm_provider_for(target), timeout=1
    )


async def test_a_job_at_work_sends_nothing_more(
    db, campaign, gm_user, models, tmp_path
):
    """Its model was picked while AI was on."""
    from app import ai_gate
    from app.providers.asr import transcribe_to_completion

    target = await settings_service.get_llm_config(db, campaign.id)
    speech = AsyncMock()
    speech.submit.return_value.result = None
    speech.poll.return_value = None

    async def transcribe():
        ai_gate.working_for(campaign.id)
        await transcribe_to_completion(
            speech, track_id="t", audio_path=tmp_path, poll_interval=0, max_polls=1
        )

    async def nothing_is_sent():
        speech.submit.reset_mock()
        with patch("app.services.llm_transport.ai_client") as client:
            with pytest.raises(ai_gate.AiTurnedOff):
                await _send(target)
            with pytest.raises(ai_gate.AiTurnedOff):
                await asyncio.create_task(transcribe())
        client.assert_not_called()
        speech.submit.assert_not_called()

    await ai_switch.turn(db, campaign, False, actor_id=gm_user.id)
    await nothing_is_sent()
    # The server's own work, and another campaign's, goes on.
    await ai_gate.check()
    await ai_gate.check(uuid.uuid4())
    await ai_switch.turn(db, campaign, True, actor_id=gm_user.id)
    await ai_gate.check(campaign.id)
    with pytest.raises(RuntimeError, match="did not complete"):
        await asyncio.create_task(transcribe())
    speech.submit.assert_awaited_once()


async def test_what_a_speech_service_has_is_taken_back(db, campaign, gm_user, tmp_path):
    from app import ai_gate
    from app.providers.asr import transcribe_to_completion

    speech = AsyncMock()
    speech.submit.return_value.result = None

    async def turned_off_meanwhile(_):
        await ai_gate.mark(campaign.id, False)

    speech.poll.side_effect = turned_off_meanwhile
    ai_gate.working_for(campaign.id)
    with pytest.raises(ai_gate.AiTurnedOff):
        await transcribe_to_completion(
            speech, track_id="t", audio_path=tmp_path, poll_interval=0
        )
    speech.poll.assert_awaited_once()
    speech.discard.assert_awaited_once()


async def test_redis_being_away_stops_nothing(campaign, monkeypatch):
    from app import ai_gate

    def down():
        raise ConnectionError

    monkeypatch.setattr(ai_gate.redis_pool, "client", down)
    await ai_gate.mark(campaign.id, False)
    await ai_gate.check(campaign.id)
