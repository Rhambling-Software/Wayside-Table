"""A read-only campaign can be read and taken elsewhere, and not changed (#1143).

``docs/design/add-on-seam.md``, section 2. The first test is the one that keeps
it so: a new route that changes something must find its campaign through a check,
or be listed here with the reason it needs none.
"""

from datetime import date, datetime, time, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from fastapi.routing import APIRoute
from sqlalchemy import select

from app.main import app
from app.models.campaign import Campaign
from app.models.discussion import DiscussionThread
from app.models.lore_entry import LoreEntry
from app.models.room_recording import RoomRecordingPart
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_series import SeriesCadence, SessionSeries
from app.models.timeslot import TimeSlot
from app.services import (
    campaign_access,
    campaign_service,
    email_tokens,
    foundry_link,
    series_service,
    trash_service,
)
from app.tasks import cleanup_tasks

GUILD = "g1"
DISCORD_ID = "discord-uid-12345"
REASON = "Dana's plan has ended. The owner can start it again."

#: The dependencies that find a campaign and check it.
CHECKS = {
    "require_campaign_member",
    "require_gm",
    "require_gm_or_owner",
    "require_owner",
    "require_owner_or_admin",
    "require_membership_manager",
    "get_session_for_member",
    "get_session_for_gm",
    "get_series_for_gm",
    "get_series_for_member",
    "get_item_for_gm",
}

#: Routes that check in their own body, each tried in a test below or named for
#: the function that checks for it.
CHECK_THEMSELVES = {
    # _reject_if_trashed
    "make_reference_entry_ours",
    # discussion_service.load_thread
    "update_discussion",
    "reply_to_discussion",
    "mark_answer",
    "rumour_verdict",
    "lock_discussion",
    "unlock_discussion",
    "delete_discussion",
    "restore_discussion",
    "edit_discussion_post",
    "hide_discussion_post",
    "unhide_discussion_post",
    "make_discussion_post_canon",
    # campaign_access.refuse
    "answer_email",
    # invite_service: the link doesn't work
    "join_campaign",
    # _live_session and _resolve_guild_campaign, for the bot
    "bot_submit_vote",
    "bot_set_attendance",
    "bot_create_note",
    "bot_upsert_transcript_feedback",
    "bot_create_lore_proposals",
    "bot_ask_question",
}

#: Routes that change nothing in a campaign that is there to be read.
NEED_NO_CHECK = {
    # A person's own account, and the reminders they get.
    "logout",
    "ask_for_code",
    "check_code",
    "ask_to_confirm",
    "confirm_its_me",
    "ask_for_new_address",
    "use_new_address",
    "restore_address",
    "sign_out_everywhere",
    "start_adding",
    "add_passkey",
    "was_offered",
    "rename_passkey",
    "remove_passkey",
    "start_signing_in",
    "sign_in_with_passkey",
    "start_confirming",
    "confirm_with_passkey",
    "admin_set_sign_in_address",
    "make_my_account",
    "delete_my_account",
    "add_platform_link",
    "remove_platform_link",
    "confirm_discord_link",
    "bot_store_linking_token",
    "bot_unlink_discord",
    "bot_report_dm_status",
    "update_me",
    "generate_my_calendar_feed",
    "revoke_my_calendar_feed",
    "replace_my_availability",
    "create_my_absence",
    "delete_my_absence",
    "mark_all_read",
    "mark_read",
    "update_my_notification_settings",
    "unmute_campaign",
    "stop_email",
    "undo_stop_email",
    "stop_email_one_click",
    # A table screen that no campaign has yet.
    "create_screen",
    # A campaign that isn't there yet, or is in the trash.
    "create_campaign",
    "import_campaign_endpoint",
    "undelete_campaign",
    # A person's own privacy.
    "erase_member_recordings_endpoint",
    # What the bot has already done, and must not lose.
    "bot_report_delivery_status",
    "bot_upload_audio",
    "bot_set_summary_message_id",
}


def _changing_routes():
    def walk(routes):
        for route in routes:
            inner = getattr(route, "original_router", None)
            if inner is not None:
                yield from walk(inner.routes)
            elif isinstance(route, APIRoute):
                yield route

    for route in walk(app.routes):
        if route.methods - {"GET", "HEAD", "OPTIONS"}:
            yield route


def _dependencies(dependant) -> set[str]:
    found = set()
    for inner in dependant.dependencies:
        found.add(getattr(inner.call, "__name__", ""))
        found |= _dependencies(inner)
    return found


def test_every_route_that_changes_something_is_checked_or_has_a_reason():
    unchecked = set()
    for route in _changing_routes():
        name = route.endpoint.__name__
        needs = _dependencies(route.dependant)
        if needs & CHECKS or "require_admin" in needs:
            continue
        if name in campaign_access.ALLOWED | CHECK_THEMSELVES | NEED_NO_CHECK:
            continue
        unchecked.add(f"{sorted(route.methods)} {route.path} {name}")
    assert unchecked == set()


def test_the_lists_name_routes_that_exist_and_only_one_each():
    names = [route.endpoint.__name__ for route in _changing_routes()]
    listed = campaign_access.ALLOWED | CHECK_THEMSELVES | NEED_NO_CHECK
    assert {name: names.count(name) for name in listed if names.count(name) != 1} == {}


async def _read_only(db, campaign: Campaign) -> None:
    await campaign_access.set_read_only(db, campaign.id, REASON)
    await db.flush()
    await db.refresh(campaign)


def _refused(resp) -> bool:
    return resp.status_code == 403 and resp.json() == {"detail": REASON}


# ── In the app ────────────────────────────────────────────────────────────────


async def test_it_is_read_and_not_changed(db, gm_client, campaign):
    url = f"/api/campaigns/{campaign.id}"
    page = {"title": "Mirela", "entry_type": "npc", "body": "A ferrier."}
    made = await gm_client.post(f"{url}/lore", json=page)
    assert made.status_code == 201, made.text
    await _read_only(db, campaign)

    assert _refused(await gm_client.patch(url, json={"name": "Another name"}))
    assert _refused(await gm_client.post(f"{url}/lore", json=page))
    assert _refused(await gm_client.post(f"{url}/sessions", json={}))
    assert _refused(await gm_client.post(f"{url}/invites", json={}))

    seen = await gm_client.get(url)
    assert seen.status_code == 200
    assert seen.json()["read_only_reason"] == REASON
    assert (await gm_client.get(f"{url}/lore")).status_code == 200
    listed = (await gm_client.get("/api/campaigns")).json()
    assert [c["read_only_reason"] for c in listed] == [REASON]


async def test_it_can_be_changed_again(db, gm_client, campaign):
    url = f"/api/campaigns/{campaign.id}"
    await _read_only(db, campaign)
    await campaign_access.clear_read_only(db, campaign.id)
    await db.refresh(campaign)
    resp = await gm_client.patch(url, json={"name": "Another name"})
    assert resp.status_code == 200, resp.text
    assert (await gm_client.get(url)).json()["read_only_reason"] is None


async def test_the_owner_can_archive_and_delete_it(db, gm_client, campaign):
    url = f"/api/campaigns/{campaign.id}"
    await _read_only(db, campaign)
    assert (await gm_client.post(f"{url}/archive")).status_code < 300
    assert (await gm_client.post(f"{url}/restore")).status_code < 300
    assert (
        await gm_client.delete(url, params={"confirm_name": campaign.name})
    ).status_code == 204


async def test_a_player_can_write_to_the_gms_and_leave(
    db, player_client, campaign_with_player
):
    url = f"/api/campaigns/{campaign_with_player.id}"
    await _read_only(db, campaign_with_player)
    sent = await player_client.post(
        f"{url}/safety/submissions", json={"kind": "concern", "text": "A concern."}
    )
    assert sent.status_code < 300, sent.text
    assert (await player_client.delete(f"{url}/members/me")).status_code < 300


async def test_a_thread_is_read_and_not_answered(db, gm_client, campaign):
    started = await gm_client.post(
        f"/api/campaigns/{campaign.id}/discussions",
        json={"kind": "question", "title": "Snacks", "body": "Who brings them?"},
    )
    assert started.status_code < 300, started.text
    thread = await db.scalar(select(DiscussionThread.id))
    await _read_only(db, campaign)

    url = f"/api/discussions/{thread}"
    assert (await gm_client.get(url)).status_code == 200
    assert (await gm_client.post(f"{url}/read")).status_code < 300
    assert _refused(await gm_client.post(f"{url}/posts", json={"body": "Me."}))
    assert _refused(await gm_client.post(f"{url}/lock"))
    assert _refused(await gm_client.delete(url))


async def test_a_series_is_not_changed_and_makes_no_sessions(
    db, gm_client, gm_user, campaign
):
    series = SessionSeries(
        campaign_id=campaign.id,
        cadence=SeriesCadence.weekly,
        weekday=2,
        time_of_day=time(19, 0),
        start_date=date.today(),
        default_duration_minutes=180,
        created_by=gm_user.id,
    )
    db.add(series)
    await db.flush()
    await _read_only(db, campaign)
    assert _refused(await gm_client.delete(f"/api/series/{series.id}"))
    await series_service.make_sessions_now(db, series)
    assert (await db.scalars(select(Session))).all() == []


async def test_an_email_button_records_nothing(
    db, anon_client, campaign_with_player, player_user, confirmed_session
):
    confirmed_session.confirmed_time = datetime.now(timezone.utc) + timedelta(days=1)
    token = email_tokens.make_answer_token(player_user.id, confirmed_session.id)
    await _read_only(db, campaign_with_player)
    resp = await anon_client.post("/api/email/answer", json={"t": token, "rsvp": "yes"})
    assert _refused(resp)


async def test_only_its_members_are_told_why(
    db, player_client, bot_client, campaign, gm_user, discord_link, confirmed_session
):
    """The player is in no campaign here."""
    series = SessionSeries(
        campaign_id=campaign.id,
        cadence=SeriesCadence.weekly,
        weekday=2,
        time_of_day=time(19, 0),
        start_date=date.today(),
        default_duration_minutes=180,
        created_by=gm_user.id,
    )
    thread = DiscussionThread(
        campaign_id=campaign.id,
        kind="question",
        title="Snacks",
        started_by=gm_user.id,
        audience_kind="party",
    )
    db.add_all([series, thread])
    await _read_only(db, campaign)
    url = f"/api/campaigns/{campaign.id}"
    session = f"/api/sessions/{confirmed_session.id}"
    answers = [
        await player_client.patch(url, json={"name": "Another name"}),
        await player_client.post(f"{url}/invites", json={}),
        await player_client.post(f"{url}/lore", json={"title": "A page"}),
        await player_client.patch(session, json={"title": "Another"}),
        await player_client.delete(f"/api/series/{series.id}"),
        await player_client.post(
            f"/api/discussions/{thread.id}/posts", json={"body": "Me."}
        ),
        await bot_client.put(
            f"/api/bot/sessions/{confirmed_session.id}/attendance",
            json={"discord_user_id": DISCORD_ID, "rsvp": "yes"},
        ),
    ]
    assert [a.status_code for a in answers[:5]] == [403] * 5
    assert answers[5].status_code == 404
    for answer in answers:
        assert answer.status_code in (403, 404), answer.text
        assert REASON not in answer.text


# ── The room ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("received", "hours_ago", "goes_on"), [(9, 2, True), (0, 2, False), (9, 25, False)]
)
async def test_a_recording_in_the_room_goes_on_only_if_it_had_begun(
    db, gm_client, campaign, gm_user, confirmed_session, received, hours_ago, goes_on
):
    confirmed_session.status = SessionStatus.in_progress
    now = datetime.now(timezone.utc)
    db.add(
        RoomRecordingPart(
            session_id=confirmed_session.id,
            seq=1,
            kind="mic",
            content_type="audio/webm",
            bytes_received=received,
            created_at=now - timedelta(hours=hours_ago),
            closed_at=now,
            created_by_id=gm_user.id,
        )
    )
    await _read_only(db, campaign)
    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/room-recording/parts",
        json={"kind": "mic", "content_type": "audio/webm;codecs=opus"},
    )
    assert resp.status_code == 201 if goes_on else _refused(resp), resp.text


async def test_sound_from_after_it_became_read_only_starts_nothing(
    db, gm_client, campaign, gm_user, confirmed_session
):
    confirmed_session.status = SessionStatus.in_progress
    now = datetime.now(timezone.utc)
    await _read_only(db, campaign)
    campaign.read_only_since = now - timedelta(hours=3)
    db.add(
        RoomRecordingPart(
            session_id=confirmed_session.id,
            seq=1,
            kind="mic",
            content_type="audio/webm",
            bytes_received=9,
            created_at=now - timedelta(hours=1),
            closed_at=now,
            created_by_id=gm_user.id,
        )
    )
    await db.flush()
    assert _refused(
        await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/room-recording/parts",
            json={"kind": "mic", "content_type": "audio/webm;codecs=opus"},
        )
    )


# ── The bot ───────────────────────────────────────────────────────────────────


@pytest.fixture
async def on_discord(db, campaign_with_player, discord_link) -> Campaign:
    campaign_with_player.guild_id = GUILD
    await db.flush()
    return campaign_with_player


async def test_the_bot_is_told_why(
    db, bot_client, on_discord, vote_session, confirmed_session
):
    slot = await db.scalar(
        select(TimeSlot.id).where(TimeSlot.session_id == vote_session.id).limit(1)
    )
    await _read_only(db, on_discord)
    vote = await bot_client.put(
        f"/api/bot/sessions/{vote_session.id}/timeslots/{slot}/vote",
        json={"discord_user_id": DISCORD_ID, "availability": "yes"},
    )
    assert _refused(vote)
    ask = await bot_client.post(
        f"/api/bot/guilds/{GUILD}/sessions/ask",
        json={"question": "Who is Mirela?", "discord_user_id": DISCORD_ID},
    )
    assert _refused(ask)
    # A reaction the bot takes off by itself is quiet.
    off = await bot_client.delete(
        f"/api/bot/sessions/{confirmed_session.id}/attendance/{DISCORD_ID}",
        params={"answer": "yes"},
    )
    assert off.json() == {"withdrawn": False}


async def test_a_file_sent_before_doesnt_let_the_microphone_in(
    db, gm_client, campaign, confirmed_session, tmp_path, monkeypatch
):
    monkeypatch.setattr("app.config.settings.audio_temp_dir", str(tmp_path))
    confirmed_session.status = SessionStatus.in_progress
    now = datetime.now(timezone.utc)
    db.add(
        RoomRecordingPart(
            session_id=confirmed_session.id,
            seq=1,
            kind="file",
            content_type="audio/mpeg",
            bytes_received=9,
            created_at=now - timedelta(hours=1),
            closed_at=now,
        )
    )
    await _read_only(db, campaign)
    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/room-recording/parts",
        json={"kind": "mic", "content_type": "audio/webm;codecs=opus"},
    )
    assert (resp.status_code, resp.json()["detail"]) == (403, REASON)


async def test_no_recording_starts_and_one_that_has_begun_goes_on(
    db, bot_client, on_discord, confirmed_session
):
    confirmed_session.confirmed_time = datetime.now(timezone.utc)
    await _read_only(db, on_discord)
    url = f"/api/bot/sessions/{confirmed_session.id}/recording-started"
    body = {"guild_id": GUILD}
    # The bot asks first, and only then joins the voice channel.
    # It stops for a 409, and records in spite of any other answer.
    asked = await bot_client.post(url, params={"dry_run": True}, json=body)
    assert (asked.status_code, asked.json()) == (409, {"detail": REASON})
    # By now it has joined, and is recording.
    assert (await bot_client.post(url, json=body)).status_code == 200


# ── What Wayside Table does by itself ─────────────────────────────────────────


async def test_it_is_quiet_like_an_archived_one(db, campaign):
    async def loud():
        await db.refresh(campaign)
        found = await db.scalars(select(Campaign.id).where(~Campaign.is_quiet))
        assert (campaign.id in set(found)) is not campaign.is_quiet
        return campaign_service.campaign_accepts_outbound(campaign)

    assert await loud()
    await _read_only(db, campaign)
    assert not await loud()
    await campaign_access.clear_read_only(db, campaign.id)
    assert await loud()
    campaign.is_archived = True
    await db.flush()
    assert not await loud()


async def test_retention_leaves_it_alone(
    db, campaign, gm_user, same_task_session, monkeypatch
):
    swept = []

    async def sweep(_db, campaign_id, *_args):
        swept.append(campaign_id)
        return {}

    monkeypatch.setattr(cleanup_tasks, "_sweep_trashed_audio", sweep)
    monkeypatch.setattr(cleanup_tasks, "_sweep_retention_windows", sweep)
    warned = Session(
        campaign_id=campaign.id,
        title="Played",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        audio_deletion_warned_at=datetime.now(timezone.utc),
    )
    db.add(warned)
    await _read_only(db, campaign)
    await cleanup_tasks._enforce_retention_async()
    assert swept == []

    await campaign_access.clear_read_only(db, campaign.id)
    await db.refresh(warned)
    # Its GMs get the whole notice again.
    assert warned.audio_deletion_warned_at is None
    await cleanup_tasks._enforce_retention_async()
    assert swept == [campaign.id, campaign.id]


async def test_the_trash_waits_and_keeps_its_days(db, gm_client, campaign, gm_user):
    url = f"/api/campaigns/{campaign.id}"
    page = {"title": "Mirela", "entry_type": "npc", "body": "A ferrier."}
    made = (await gm_client.post(f"{url}/lore", json=page)).json()
    entry = await db.get(LoreEntry, made["id"])
    now = datetime.now(timezone.utc)
    entry.deleted_at = now - timedelta(days=40)
    await _read_only(db, campaign)
    campaign.read_only_since = now - timedelta(days=30)
    await db.flush()

    assert await trash_service.due_ids(db, LoreEntry, 14, now) == ([], 0)
    [listed] = (await gm_client.get(f"{url}/lore-trash")).json()
    assert listed["purge_at"] is None

    await campaign_access.clear_read_only(db, campaign.id)
    await db.refresh(entry)
    # Ten days had passed when it became read-only, so four are left.
    left = entry.deleted_at + timedelta(days=14) - now
    assert abs(left - timedelta(days=4)) < timedelta(minutes=1)
    assert await trash_service.due_ids(db, LoreEntry, 14, now) == ([], 1)


async def test_foundry_is_closed_for_now_and_not_unpaired(db, campaign):
    await _read_only(db, campaign)
    with pytest.raises(foundry_link._Close) as closed:
        await foundry_link._token_authorised(db, MagicMock(), campaign)
    assert closed.value.code == foundry_link.CLOSE_GOING_AWAY
