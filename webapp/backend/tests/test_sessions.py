"""Tests for session lifecycle, notes, attendance, and audio pipeline."""

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.app_setting import AppSetting
from app.models.campaign import Campaign
from app.models.session import (
    AudioProcessingStatus,
    LoreGenerationStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.timeslot import TimeSlot
from app.models.user import User
from app.providers.llm import LLMConfig


# ── Create session ─────────────────────────────────────────────────────────────


@patch("app.tasks.reminder_tasks.send_vote_nonresponders_reminder")
@patch("app.tasks.reminder_tasks.send_session_proposed")
async def test_create_vote_session(
    mock_task,
    mock_vote_reminder,
    gm_client: AsyncClient,
    campaign: Campaign,
):
    mock_task.delay = lambda *a, **kw: None
    mock_vote_reminder.apply_async.return_value = SimpleNamespace(
        id="vote-reminder-task"
    )
    future = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
    future2 = (datetime.now(timezone.utc) + timedelta(days=8)).isoformat()
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/sessions",
        json={
            "title": "Session One",
            "scheduling_mode": "vote",
            "proposed_times": [future, future2],
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["scheduling_mode"] == "vote"
    assert data["status"] == "proposed"
    assert len(data["time_slots"]) == 2
    mock_vote_reminder.apply_async.assert_called_once()
    assert mock_vote_reminder.apply_async.call_args.kwargs["args"] == [data["id"]]
    eta = mock_vote_reminder.apply_async.call_args.kwargs["eta"]
    assert (
        timedelta(days=2, hours=23)
        <= eta - datetime.now(timezone.utc)
        <= timedelta(days=3, minutes=1)
    )


@patch("app.tasks.reminder_tasks.send_session_confirmed")
async def test_create_direct_session_auto_confirms(
    mock_task, gm_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    campaign.guild_id = "guild-123"
    campaign.notification_channel_id = "channel-456"
    await db.flush()

    future = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/sessions",
        json={
            "title": "Direct Session",
            "scheduling_mode": "direct",
            "proposed_times": [future],
        },
    )
    assert resp.status_code == 201
    assert resp.json()["status"] == "confirmed"
    mock_task.delay.assert_called_once()
    assert mock_task.delay.call_args.kwargs["guild_id"] == "guild-123"
    assert mock_task.delay.call_args.kwargs["notification_channel_id"] == "channel-456"


@patch("app.tasks.reminder_tasks.send_session_confirmed")
async def test_create_direct_session_gets_no_instance_webhook_fallback(
    mock_task,
    gm_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
):
    """D67: instance-wide Discord never posts. A campaign with no webhook of
    its own gets no post, even with the stored instance fallback set — the
    admin settings row that used to hold it is gone (migration
    ``c4e6a8b0d2f1``), but this proves the *code path* no longer reads it
    either, in case the row somehow still exists on an unmigrated database.
    """
    from app.models.app_setting import AppSetting
    from app.services.session_service import _effective_webhook

    db.add(
        AppSetting(
            key="default_discord_webhook",
            value={"url": "https://discord.com/api/webhooks/test/fallback"},
        )
    )
    await db.flush()

    assert campaign.discord_webhook_url is None
    assert _effective_webhook(campaign) is None

    future = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    resp = await gm_client.post(
        f"/api/campaigns/{campaign.id}/sessions",
        json={
            "title": "Direct Session",
            "scheduling_mode": "direct",
            "proposed_times": [future],
        },
    )
    assert resp.status_code == 201
    assert resp.json()["status"] == "confirmed"
    # The session still confirms — D67 only removes the instance-wide Discord
    # post, never the ability to schedule. ``webhook_url`` is the 5th
    # positional argument to ``send_session_confirmed.delay``.
    assert mock_task.delay.call_args.args[4] == ""


async def test_create_session_player_forbidden(
    player_client: AsyncClient, campaign_with_player: Campaign
):
    future = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    resp = await player_client.post(
        f"/api/campaigns/{campaign_with_player.id}/sessions",
        json={"title": "Nope", "scheduling_mode": "direct", "proposed_times": [future]},
    )
    assert resp.status_code == 403


async def test_create_session_requires_auth(
    anon_client: AsyncClient, campaign: Campaign
):
    future = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    resp = await anon_client.post(
        f"/api/campaigns/{campaign.id}/sessions",
        json={"title": "Nope", "scheduling_mode": "direct", "proposed_times": [future]},
    )
    assert resp.status_code == 401


# ── List sessions ──────────────────────────────────────────────────────────────


async def test_list_sessions(
    gm_client: AsyncClient, campaign: Campaign, vote_session: Session
):
    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/sessions")
    assert resp.status_code == 200
    assert len(resp.json()) == 1


async def test_list_sessions_counts_a_votes_times(
    gm_client: AsyncClient,
    campaign: Campaign,
    vote_session: Session,
    confirmed_session: Session,
):
    """A vote in the list says how many times it offers (#729).

    The list does not load slots, and the sessions page read a `time_slots`
    the list never carried — so every open vote said "0 times" (J1 found it).
    A session that is not a vote is not counted at all.
    """
    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/sessions")
    assert resp.status_code == 200
    by_id = {row["id"]: row for row in resp.json()}
    assert by_id[str(vote_session.id)]["time_slot_count"] == 2
    assert by_id[str(confirmed_session.id)]["time_slot_count"] == 0


async def test_list_sessions_carries_the_recap_line(
    gm_client: AsyncClient,
    campaign: Campaign,
    confirmed_session: Session,
    ready_audio_session: Session,
):
    """D91 — a played session's row carries the summary's first sentence.

    Same cut as Home's card (home_service.first_sentence); null when there is
    no summary yet.
    """
    resp = await gm_client.get(f"/api/campaigns/{campaign.id}/sessions")
    assert resp.status_code == 200
    by_id = {row["id"]: row for row in resp.json()}
    assert by_id[str(ready_audio_session.id)]["recap_line"] == "AI-generated summary."
    assert by_id[str(confirmed_session.id)]["recap_line"] is None


async def test_list_sessions_non_member_forbidden(
    player_client: AsyncClient, campaign: Campaign
):
    resp = await player_client.get(f"/api/campaigns/{campaign.id}/sessions")
    assert resp.status_code == 403


# ── Get session ────────────────────────────────────────────────────────────────


async def test_get_session_gm_sees_transcript(
    gm_client: AsyncClient,
    campaign: Campaign,
    ready_audio_session: Session,
    db: AsyncSession,
):
    ready_audio_session.canonical_names = [
        {
            "category": "place",
            "prompt": "smuggler cove",
            "selected_name": "Blackwake",
            "options": [
                {"name": "Blackwake", "description": ""},
                {"name": "Saltreach", "description": ""},
            ],
        }
    ]
    await db.flush()
    resp = await gm_client.get(f"/api/sessions/{ready_audio_session.id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["transcript"] == "Full transcript text."
    assert data["summary"] == "AI-generated summary."
    assert data["canonical_names"][0]["selected_name"] == "Blackwake"


async def test_session_defaults_to_a_trusted_timeline(
    gm_client: AsyncClient, ready_audio_session: Session
):
    # Only sessions transcribed before the recording-clock fix are flagged;
    # everything produced afterwards is on a real session clock (#328).
    resp = await gm_client.get(f"/api/sessions/{ready_audio_session.id}")
    assert resp.status_code == 200
    assert resp.json()["pre_timeline_fix"] is False


async def test_pre_timeline_fix_marker_is_exposed(
    gm_client: AsyncClient, ready_audio_session: Session, db: AsyncSession
):
    # Set by a one-shot migration for every session that already had a
    # transcript. Those recordings cannot be repaired — the audio is gone — so
    # the marker is how a reader knows not to trust the ordering.
    ready_audio_session.pre_timeline_fix = True
    await db.flush()

    resp = await gm_client.get(f"/api/sessions/{ready_audio_session.id}")
    assert resp.status_code == 200
    assert resp.json()["pre_timeline_fix"] is True


async def test_lore_generation_status_reaches_the_client(
    gm_client: AsyncClient, ready_audio_session: Session, db: AsyncSession
):
    # It never did (#417): the response builder declared the field and never
    # populated it, so the session page's lore progress block — and the only
    # link it offers to the proposals queue — could not render at all.
    ready_audio_session.lore_generation_status = LoreGenerationStatus.ready
    await db.flush()

    resp = await gm_client.get(f"/api/sessions/{ready_audio_session.id}")
    assert resp.status_code == 200
    assert resp.json()["lore_generation_status"] == "ready"


async def test_content_approval_state_reaches_the_client(
    gm_client: AsyncClient, ready_audio_session: Session, db: AsyncSession
):
    approved_at = datetime.now(timezone.utc)
    ready_audio_session.content_approved_at = approved_at
    await db.flush()

    resp = await gm_client.get(f"/api/sessions/{ready_audio_session.id}")
    assert resp.status_code == 200
    assert resp.json()["content_approved_at"] is not None


async def test_erasure_notes_are_returned_without_re_identifying_the_member(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    gm_user: User,
    db: AsyncSession,
):
    # #118 erasure notices are a transparency notice for every member, and the
    # note text is deliberately anonymous. The stored dict also carries the
    # erased member's id, which would undo that — so it must not be served.
    # Asserted from a *player's* view, since that is who the anonymity protects.
    session = Session(
        campaign_id=campaign_with_player.id,
        title="Erased Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        erasure_notes=[
            {
                "note": "Contributions from a former member were removed on 2026-08-01",
                "member_user_id": "11111111-2222-3333-4444-555555555555",
                "erased_at": "2026-08-01T00:00:00+00:00",
            }
        ],
    )
    db.add(session)
    await db.flush()

    resp = await player_client.get(f"/api/sessions/{session.id}")
    assert resp.status_code == 200
    notes = resp.json()["erasure_notes"]
    assert len(notes) == 1
    assert "former member" in notes[0]["note"]
    assert notes[0]["erased_at"]
    assert "member_user_id" not in notes[0]


async def test_get_session_player_sees_summary_not_transcript(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    # Create a ready-audio session on campaign_with_player
    s = Session(
        campaign_id=campaign_with_player.id,
        title="Audio Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        audio_file_path="/tmp/questboard-audio-test/s.mp3",
        audio_processing_status=AudioProcessingStatus.ready,
        summary="Summary for all.",
        transcript="GM-only transcript.",
    )
    db.add(s)
    await db.flush()

    resp = await player_client.get(f"/api/sessions/{s.id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["summary"] == "Summary for all."
    assert data["transcript"] is None


async def test_get_session_non_member_forbidden(
    player_client: AsyncClient, vote_session: Session
):
    resp = await player_client.get(f"/api/sessions/{vote_session.id}")
    assert resp.status_code == 403


@patch("app.tasks.reminder_tasks.generate_lore_proposals")
async def test_generate_lore_proposals_from_completed_session(
    mock_lore_task,
    gm_client: AsyncClient,
    ready_audio_session: Session,
    db: AsyncSession,
):
    """Lore generation is now async — the endpoint queues a Celery task and returns 202."""
    mock_lore_task.delay = MagicMock(return_value=None)

    resp = await gm_client.post(
        f"/api/sessions/{ready_audio_session.id}/lore-proposals/generate"
    )

    assert resp.status_code == 202
    assert "queued" in resp.json()["detail"]
    mock_lore_task.delay.assert_called_once_with(str(ready_audio_session.id))

    await db.refresh(ready_audio_session)
    from app.models.session import LoreGenerationStatus

    assert ready_audio_session.lore_generation_status == LoreGenerationStatus.pending


async def test_generate_lore_proposals_requires_session_context(
    gm_client: AsyncClient,
    confirmed_session: Session,
):
    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/lore-proposals/generate"
    )
    assert resp.status_code == 400
    assert "summary or transcript" in resp.json()["detail"]


@patch("app.services.audio_service.generate_name_options", new_callable=AsyncMock)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_generate_name_options_for_session(
    mock_llm_config,
    mock_generate,
    gm_client: AsyncClient,
    confirmed_session: Session,
):
    mock_llm_config.return_value = LLMConfig(
        endpoint_url="https://api.openai.com/v1/chat/completions",
        api_key="test-key",
        model="gpt-4o-mini",
        context_tokens=128_000,
        provider="",
    )
    mock_generate.return_value = [
        {"name": "Blackwake", "description": ""},
        {"name": "Saltreach", "description": ""},
        {"name": "Harrow Bay", "description": ""},
    ]

    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/name-options/generate",
        json={"category": "place", "prompt": "smuggler cove", "count": 3},
    )

    assert resp.status_code == 200
    names = [opt["name"] for opt in resp.json()["options"]]
    assert names == ["Blackwake", "Saltreach", "Harrow Bay"]


@patch("app.services.audio_service.summarise", new_callable=AsyncMock)
@patch("app.services.settings_service.get_llm_config", new_callable=AsyncMock)
async def test_select_canonical_name_leaves_the_summary_alone(
    mock_llm_config,
    mock_summarise,
    gm_client: AsyncClient,
    ready_audio_session: Session,
    db: AsyncSession,
):
    """Inverted deliberately (#401).

    This test used to require the opposite — that picking a name refreshed the
    summary — and so it was the defect written down as the specification. What
    that behaviour actually did was discard a GM's hand-corrections and
    reintroduce the mistakes they had just fixed, from an action whose stated
    purpose is naming.

    The name still lands in canonical_names, which every later generation
    reads, so nothing is lost by not rewriting prose that was already approved.
    """
    mock_llm_config.return_value = LLMConfig(
        endpoint_url="https://api.openai.com/v1/chat/completions",
        api_key="test-key",
        model="gpt-4o-mini",
        context_tokens=128_000,
        provider="",
    )
    mock_summarise.return_value = "A regeneration that must never happen here."
    original_summary = ready_audio_session.summary

    resp = await gm_client.post(
        f"/api/sessions/{ready_audio_session.id}/canonical-names",
        json={
            "category": "place",
            "prompt": "smuggler cove",
            "selected_name": "Blackwake",
            "options": [
                {"name": "Blackwake", "description": ""},
                {"name": "Saltreach", "description": ""},
            ],
        },
    )

    assert resp.status_code == 200
    data = resp.json()
    assert data["summary"] == original_summary
    assert data["canonical_names"][0]["selected_name"] == "Blackwake"
    mock_summarise.assert_not_awaited()

    refreshed = await db.get(Session, ready_audio_session.id)
    assert refreshed is not None
    assert refreshed.summary == original_summary
    assert refreshed.canonical_names[0]["selected_name"] == "Blackwake"


# ── Confirm session ────────────────────────────────────────────────────────────


@patch("app.tasks.reminder_tasks.send_session_confirmed")
async def test_confirm_vote_session(
    mock_task,
    gm_client: AsyncClient,
    vote_session: Session,
    db: AsyncSession,
):
    campaign = await db.get(Campaign, vote_session.campaign_id)
    assert campaign is not None
    campaign.guild_id = "guild-123"
    campaign.notification_channel_id = "channel-456"
    await db.flush()

    # Fetch the first slot id
    slot = await db.scalar(
        select(TimeSlot).where(TimeSlot.session_id == vote_session.id)
    )

    resp = await gm_client.post(
        f"/api/sessions/{vote_session.id}/confirm",
        json={"time_slot_id": str(slot.id)},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "confirmed"
    mock_task.delay.assert_called_once()
    assert mock_task.delay.call_args.kwargs["guild_id"] == "guild-123"
    assert mock_task.delay.call_args.kwargs["notification_channel_id"] == "channel-456"


@patch("app.tasks.reminder_tasks.send_session_cancelled")
async def test_cancel_confirmed_session(
    mock_task,
    gm_client: AsyncClient,
    confirmed_session: Session,
):
    mock_task.delay = lambda *a, **kw: None
    resp = await gm_client.delete(f"/api/sessions/{confirmed_session.id}")
    assert resp.status_code == 204


# ── Reopen for voting ─────────────────────────────────────────────────────────


@patch("app.tasks.reminder_tasks.send_vote_nonresponders_reminder")
@patch("app.tasks.reminder_tasks.send_session_proposed")
async def test_reopen_confirmed_session_for_voting(
    mock_proposed,
    mock_vote_reminder,
    gm_client: AsyncClient,
    confirmed_session: Session,
    db: AsyncSession,
):
    mock_proposed.delay = lambda *a, **kw: None
    mock_vote_reminder.apply_async.return_value = SimpleNamespace(
        id="vote-reminder-task"
    )

    future1 = (datetime.now(timezone.utc) + timedelta(days=10)).isoformat()
    future2 = (datetime.now(timezone.utc) + timedelta(days=11)).isoformat()
    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/reopen-for-voting",
        json={"proposed_times": [future1, future2]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "proposed"
    assert body["scheduling_mode"] == "vote"
    assert body["confirmed_time"] is None
    assert len(body["time_slots"]) == 2


async def test_reopen_for_voting_requires_two_to_five_times(
    gm_client: AsyncClient,
    confirmed_session: Session,
):
    future = (datetime.now(timezone.utc) + timedelta(days=10)).isoformat()
    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/reopen-for-voting",
        json={"proposed_times": [future]},
    )
    assert resp.status_code == 422


async def test_reopen_for_voting_rejects_a_played_session(
    gm_client: AsyncClient,
    confirmed_session: Session,
    db: AsyncSession,
):
    # An open vote may now be started again (Q-19, see
    # test_scheduling_lane4.py); a session already played may not.
    confirmed_session.status = SessionStatus.completed
    await db.flush()
    future1 = (datetime.now(timezone.utc) + timedelta(days=10)).isoformat()
    future2 = (datetime.now(timezone.utc) + timedelta(days=11)).isoformat()
    resp = await gm_client.post(
        f"/api/sessions/{confirmed_session.id}/reopen-for-voting",
        json={"proposed_times": [future1, future2]},
    )
    assert resp.status_code == 400


@patch("app.tasks.reminder_tasks.send_session_confirmed")
async def test_reschedule_session_preserves_bot_routing(
    mock_confirmed,
    gm_client: AsyncClient,
    campaign: Campaign,
    gm_user: User,
    db: AsyncSession,
):
    """Rescheduling re-announces the new time and leaves reminders to the poller."""
    campaign.guild_id = "guild-123"
    campaign.notification_channel_id = "channel-456"
    db.add(AppSetting(key="bot_url", value={"url": "http://bot:8080"}))
    db.add(AppSetting(key="bot_api_key", value={"key": "secret-key"}))

    session = Session(
        campaign_id=campaign.id,
        title="Confirmed Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=3),
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()

    new_time = (datetime.now(timezone.utc) + timedelta(days=4)).isoformat()
    resp = await gm_client.patch(
        f"/api/sessions/{session.id}",
        json={"reschedule_time": new_time},
    )

    assert resp.status_code == 200
    mock_confirmed.delay.assert_called_once()
    kwargs = mock_confirmed.delay.call_args.kwargs
    assert kwargs["bot_url"] == "http://bot:8080"
    assert kwargs["bot_key"] == "secret-key"
    assert kwargs["guild_id"] == "guild-123"
    assert kwargs["notification_channel_id"] == "channel-456"
    assert session.celery_task_ids is None


async def test_confirm_session_player_forbidden(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    s = Session(
        campaign_id=campaign_with_player.id,
        title="S",
        scheduling_mode=SchedulingMode.vote,
        status=SessionStatus.proposed,
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()
    slot = TimeSlot(
        session_id=s.id, proposed_time=datetime.now(timezone.utc) + timedelta(days=7)
    )
    db.add(slot)
    await db.flush()

    resp = await player_client.post(
        f"/api/sessions/{s.id}/confirm",
        json={"time_slot_id": str(slot.id)},
    )
    assert resp.status_code == 403


async def test_complete_confirmed_session(
    gm_client: AsyncClient,
    confirmed_session: Session,
):
    resp = await gm_client.post(f"/api/sessions/{confirmed_session.id}/complete")
    assert resp.status_code == 200
    assert resp.json()["status"] == "completed"


async def test_complete_session_player_forbidden(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    session = Session(
        campaign_id=campaign_with_player.id,
        title="Complete Me",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=1),
        created_by=gm_user.id,
    )
    db.add(session)
    await db.flush()

    resp = await player_client.post(f"/api/sessions/{session.id}/complete")
    assert resp.status_code == 403


# ── Session notes ──────────────────────────────────────────────────────────────


async def test_upsert_private_note(
    gm_client: AsyncClient,
    campaign: Campaign,
    vote_session: Session,
):
    resp = await gm_client.put(
        f"/api/sessions/{vote_session.id}/my-note",
        json={"content": "My private note.", "visibility": "private"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["content"] == "My private note."
    assert data["visibility"] == "private"


async def test_gm_can_create_public_note(
    gm_client: AsyncClient,
    campaign: Campaign,
    vote_session: Session,
):
    resp = await gm_client.put(
        f"/api/sessions/{vote_session.id}/my-note",
        json={"content": "Public GM note.", "visibility": "public"},
    )
    assert resp.status_code == 200
    assert resp.json()["visibility"] == "public"


async def test_player_public_note_silently_becomes_private(
    player_client: AsyncClient,
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
):
    s = Session(
        campaign_id=campaign_with_player.id,
        title="Notes Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.proposed,
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()

    resp = await player_client.put(
        f"/api/sessions/{s.id}/my-note",
        json={"content": "Trying public.", "visibility": "public"},
    )
    assert resp.status_code == 200
    assert resp.json()["visibility"] == "private"


async def test_get_my_notes(
    gm_client: AsyncClient, campaign: Campaign, vote_session: Session
):
    await gm_client.put(
        f"/api/sessions/{vote_session.id}/my-note",
        json={"content": "Note A.", "visibility": "private"},
    )
    resp = await gm_client.get(f"/api/sessions/{vote_session.id}/my-notes")
    assert resp.status_code == 200
    notes = resp.json()
    assert any(n["content"] == "Note A." for n in notes)


# ── Attendance ─────────────────────────────────────────────────────────────────


async def test_set_and_get_attendance(
    gm_client: AsyncClient,
    campaign_with_player: Campaign,
    db: AsyncSession,
    gm_user: User,
    player_user: User,
):
    s = Session(
        campaign_id=campaign_with_player.id,
        title="Attendance Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=1),
        created_by=gm_user.id,
    )
    db.add(s)
    await db.flush()

    resp = await gm_client.put(
        f"/api/sessions/{s.id}/attendance/{player_user.id}",
        json={"attended": True},
    )
    assert resp.status_code == 200
    assert resp.json()["attended"] is True

    get_resp = await gm_client.get(f"/api/sessions/{s.id}/attendance")
    assert get_resp.status_code == 200
    records = get_resp.json()
    attended = [r for r in records if str(r["user_id"]) == str(player_user.id)]
    assert attended[0]["attended"] is True


async def test_set_attendance_non_member_rejected(
    gm_client: AsyncClient,
    campaign: Campaign,
    player_user: User,
    vote_session: Session,
):
    # player_user is NOT in campaign (only gm_user is)
    resp = await gm_client.put(
        f"/api/sessions/{vote_session.id}/attendance/{player_user.id}",
        json={"attended": True},
    )
    assert resp.status_code == 404


# ── Audio pipeline — approve ───────────────────────────────────────────────────


@patch("app.tasks.reminder_tasks.generate_session_title_suggestions")
@patch("app.tasks.reminder_tasks.generate_journal_entry")
async def test_approve_audio(
    mock_journal,
    mock_titles,
    gm_client: AsyncClient,
    campaign: Campaign,
    ready_audio_session: Session,
):
    resp = await gm_client.post(f"/api/sessions/{ready_audio_session.id}/audio/approve")
    assert resp.status_code == 200


@patch("app.tasks.reminder_tasks.generate_session_title_suggestions")
@patch("app.tasks.reminder_tasks.generate_journal_entry")
async def test_approve_audio_bot_event_extra_shape(
    mock_journal,
    mock_titles,
    gm_client: AsyncClient,
    campaign: Campaign,
    ready_audio_session: Session,
    db: AsyncSession,
):
    """Payload sent to bot must nest title/summary/campaign_name under 'extra'.

    This is the root cause of the blank-embed bug: the dispatcher reads
    payload['extra'] and ignores top-level keys, so anything outside 'extra'
    is silently dropped.
    """
    campaign.guild_id = "111222333444555666"
    campaign.notification_channel_id = "999888777666555444"
    await db.flush()

    with patch(
        "app.services.bot_pubsub.publish_bot_event_async", new_callable=AsyncMock
    ) as mock_publish:
        resp = await gm_client.post(
            f"/api/sessions/{ready_audio_session.id}/audio/approve"
        )

    assert resp.status_code == 200
    mock_publish.assert_called_once()
    payload = mock_publish.call_args[0][0]

    assert payload["event_type"] == "session_summary_approved"
    assert "extra" in payload, "Fields must be nested under 'extra', not at top level"
    extra = payload["extra"]
    assert extra["title"] == ready_audio_session.title
    assert extra["summary"] == ready_audio_session.summary
    assert "campaign_name" in extra
    assert "title" not in {
        k for k in payload if k != "extra"
    }, "'title' must not appear at the top level of the payload"


async def test_approve_audio_without_summary_rejected(
    gm_client: AsyncClient,
    campaign: Campaign,
    failed_audio_session: Session,
):
    """A session with nothing to approve is still rejected.

    The 409 now comes from "no summary", NOT from the audio being in the
    wrong state — approval is deliberately no longer gated on audio status
    (that gate made approval unreachable under the default retention mode).
    """
    resp = await gm_client.post(
        f"/api/sessions/{failed_audio_session.id}/audio/approve"
    )
    assert resp.status_code == 409
    assert resp.json()["detail"] == "Session has no summary to approve."


async def test_approve_audio_player_forbidden(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    s = Session(
        campaign_id=campaign_with_player.id,
        title="Audio S",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        audio_file_path="/tmp/questboard-audio-test/s.mp3",
        audio_processing_status=AudioProcessingStatus.ready,
    )
    db.add(s)
    await db.flush()

    resp = await player_client.post(f"/api/sessions/{s.id}/audio/approve")
    assert resp.status_code == 403


# ── Content approval (POST /sessions/{id}/approve) ─────────────────────────────


async def test_approve_content_works_when_audio_already_deleted(
    gm_client: AsyncClient,
    campaign: Campaign,
    approved_audio_session: Session,
    db: AsyncSession,
):
    """Regression: approval must be reachable even when the audio is already gone,
    where audio_processing_status jumps straight to 'approved' (deleted) and
    never passes through 'ready'."""
    resp = await gm_client.post(f"/api/sessions/{approved_audio_session.id}/approve")
    assert resp.status_code == 200
    assert resp.json() == {"detail": "Session content approved."}

    await db.refresh(approved_audio_session)
    assert approved_audio_session.content_approved_at is not None
    # Audio state must be left completely alone — it was already deleted.
    assert (
        approved_audio_session.audio_processing_status == AudioProcessingStatus.approved
    )
    assert approved_audio_session.audio_trashed_at is None
    assert approved_audio_session.audio_trashed_by_id is None


async def test_approve_content_trashes_audio_when_ready(
    gm_client: AsyncClient,
    campaign: Campaign,
    ready_audio_session: Session,
    db: AsyncSession,
    gm_user: User,
):
    """Under the instance default (trash_after_approval, #834)."""
    resp = await gm_client.post(f"/api/sessions/{ready_audio_session.id}/approve")
    assert resp.status_code == 200

    await db.refresh(ready_audio_session)
    assert ready_audio_session.content_approved_at is not None
    assert ready_audio_session.audio_processing_status == AudioProcessingStatus.trashed
    assert ready_audio_session.audio_trashed_at is not None
    assert ready_audio_session.audio_trashed_by_id == gm_user.id


async def test_approve_content_leaves_audio_alone_under_retain_days(
    gm_client: AsyncClient,
    campaign: Campaign,
    ready_audio_session: Session,
    db: AsyncSession,
):
    """#834, A1: "Keep for N days" keeps it N days from transcription whether
    or not anyone approves — approval must not bin it early any more.

    Before #834 this endpoint trashed the audio under *every* mode whenever it
    was still `ready`, which made "Keep for 30 days" mean "30 days or
    approval, whichever comes first". The nightly sweep still bins it on its
    own schedule (`retention.audio_window_catches`); this only checks that
    approving does not.
    """
    from app.services.settings_service import AUDIO_RETENTION_RETAIN_DAYS

    campaign.audio_retention_mode = AUDIO_RETENTION_RETAIN_DAYS
    campaign.audio_retention_days = 30
    await db.flush()

    resp = await gm_client.post(f"/api/sessions/{ready_audio_session.id}/approve")
    assert resp.status_code == 200

    await db.refresh(ready_audio_session)
    assert ready_audio_session.content_approved_at is not None
    assert ready_audio_session.audio_processing_status == AudioProcessingStatus.ready
    assert ready_audio_session.audio_trashed_at is None
    assert ready_audio_session.audio_trashed_by_id is None


async def test_approve_content_leaves_audio_alone_under_retain_indefinitely(
    gm_client: AsyncClient,
    campaign: Campaign,
    ready_audio_session: Session,
    db: AsyncSession,
):
    """#834, A1: "Keep it" keeps it until somebody removes it — approval
    must not be a removal."""
    from app.services.settings_service import AUDIO_RETENTION_RETAIN_INDEFINITELY

    campaign.audio_retention_mode = AUDIO_RETENTION_RETAIN_INDEFINITELY
    await db.flush()

    resp = await gm_client.post(f"/api/sessions/{ready_audio_session.id}/approve")
    assert resp.status_code == 200

    await db.refresh(ready_audio_session)
    assert ready_audio_session.content_approved_at is not None
    assert ready_audio_session.audio_processing_status == AudioProcessingStatus.ready
    assert ready_audio_session.audio_trashed_at is None


async def test_approve_content_publishes_highlights_and_fires_bot_event(
    gm_client: AsyncClient,
    campaign: Campaign,
    ready_audio_session: Session,
    db: AsyncSession,
):
    from app.models.session_highlight import HighlightKind, SessionHighlight

    highlight = SessionHighlight(
        session_id=ready_audio_session.id,
        campaign_id=campaign.id,
        kind=HighlightKind.quote,
        speaker="Grog",
        text="I attack the darkness.",
        approved=False,
    )
    db.add(highlight)
    await db.flush()

    campaign.guild_id = "111222333444555666"
    campaign.notification_channel_id = "999888777666555444"
    await db.flush()

    with patch(
        "app.services.bot_pubsub.publish_bot_event_async", new_callable=AsyncMock
    ) as mock_publish:
        resp = await gm_client.post(f"/api/sessions/{ready_audio_session.id}/approve")

    assert resp.status_code == 200
    mock_publish.assert_called_once()
    payload = mock_publish.call_args[0][0]
    assert payload["event_type"] == "session_summary_approved"

    await db.refresh(highlight)
    assert highlight.approved is True


async def test_approve_content_double_approve_rejected(
    gm_client: AsyncClient,
    campaign: Campaign,
    ready_audio_session: Session,
):
    resp = await gm_client.post(f"/api/sessions/{ready_audio_session.id}/approve")
    assert resp.status_code == 200

    resp = await gm_client.post(f"/api/sessions/{ready_audio_session.id}/approve")
    assert resp.status_code == 409
    assert resp.json()["detail"] == "Session content was already approved."


@patch("app.tasks.reminder_tasks.generate_lore_proposals")
async def test_approve_content_queues_lore_generation_when_none_has_run(
    mock_lore_task,
    gm_client: AsyncClient,
    campaign: Campaign,
    ready_audio_session: Session,
    db: AsyncSession,
):
    """#610 — approving is the moment a GM has decided the summary is
    trustworthy, so it also starts wiki-suggestion generation, exactly like
    the manual "Suggest wiki updates" endpoint, as long as nothing has run
    for this session yet."""
    mock_lore_task.delay = MagicMock(return_value=None)

    resp = await gm_client.post(f"/api/sessions/{ready_audio_session.id}/approve")

    assert resp.status_code == 200
    mock_lore_task.delay.assert_called_once_with(str(ready_audio_session.id))

    await db.refresh(ready_audio_session)
    assert ready_audio_session.lore_generation_status == LoreGenerationStatus.pending
    assert ready_audio_session.lore_generation_error is None
    assert ready_audio_session.lore_generation_progress_at is not None


@patch("app.tasks.reminder_tasks.generate_lore_proposals")
async def test_approve_content_does_not_requeue_lore_generation_when_already_run(
    mock_lore_task,
    gm_client: AsyncClient,
    campaign: Campaign,
    ready_audio_session: Session,
    db: AsyncSession,
):
    """An approve → withdraw → re-approve cycle with no content change in
    between must not pay for a second extraction over the same transcript."""
    ready_audio_session.lore_generation_status = LoreGenerationStatus.ready
    await db.flush()
    mock_lore_task.delay = MagicMock(return_value=None)

    resp = await gm_client.post(f"/api/sessions/{ready_audio_session.id}/approve")

    assert resp.status_code == 200
    mock_lore_task.delay.assert_not_called()

    await db.refresh(ready_audio_session)
    assert ready_audio_session.lore_generation_status == LoreGenerationStatus.ready


async def test_approve_content_no_summary_rejected(
    gm_client: AsyncClient,
    campaign: Campaign,
    confirmed_session: Session,
):
    # confirmed_session has no summary set.
    resp = await gm_client.post(f"/api/sessions/{confirmed_session.id}/approve")
    assert resp.status_code == 409
    assert resp.json()["detail"] == "Session has no summary to approve."


# ── The recap email fires on approval, once (D162, O15, lane 10 PR 3, #736) ────


@patch("app.tasks.reminder_tasks.send_recap_email")
async def test_approve_content_queues_the_recap_email(
    mock_recap_task,
    gm_client: AsyncClient,
    campaign: Campaign,
    ready_audio_session: Session,
    db: AsyncSession,
):
    """It used to fire the moment the summary was first written — before the
    GM had even seen it. It now fires here instead, exactly once."""
    mock_recap_task.delay = MagicMock(return_value=None)

    resp = await gm_client.post(f"/api/sessions/{ready_audio_session.id}/approve")

    assert resp.status_code == 200
    mock_recap_task.delay.assert_called_once_with(str(ready_audio_session.id))

    await db.refresh(ready_audio_session)
    assert ready_audio_session.post_session_tasks["recap_email"]["status"] == "queued"


@patch("app.tasks.reminder_tasks.send_recap_email")
async def test_approve_content_does_not_requeue_the_recap_email_when_already_sent(
    mock_recap_task,
    gm_client: AsyncClient,
    campaign: Campaign,
    ready_audio_session: Session,
    db: AsyncSession,
):
    """D105's rule, carried over to email: a summary already emailed stays
    emailed — an approve → withdraw → re-approve cycle must not re-mail the
    whole party a second time."""
    ready_audio_session.post_session_tasks = {
        "recap_email": {
            "status": "succeeded",
            "error": None,
            "at": "2026-09-01T00:00:00+00:00",
        }
    }
    await db.flush()
    mock_recap_task.delay = MagicMock(return_value=None)

    resp = await gm_client.post(f"/api/sessions/{ready_audio_session.id}/approve")

    assert resp.status_code == 200
    mock_recap_task.delay.assert_not_called()

    await db.refresh(ready_audio_session)
    assert (
        ready_audio_session.post_session_tasks["recap_email"]["status"] == "succeeded"
    )


@patch("app.tasks.reminder_tasks.send_recap_email")
async def test_a_broker_failure_queueing_the_recap_does_not_fail_the_approval(
    mock_recap_task,
    gm_client: AsyncClient,
    campaign: Campaign,
    ready_audio_session: Session,
    db: AsyncSession,
):
    mock_recap_task.delay = MagicMock(side_effect=RuntimeError("broker down"))

    resp = await gm_client.post(f"/api/sessions/{ready_audio_session.id}/approve")

    assert resp.status_code == 200
    await db.refresh(ready_audio_session)
    assert ready_audio_session.post_session_tasks["recap_email"]["status"] == "failed"


# ── Audio pipeline — retry ─────────────────────────────────────────────────────


@patch("app.tasks.reminder_tasks.process_audio")
async def test_retry_failed_audio(
    mock_task,
    gm_client: AsyncClient,
    campaign: Campaign,
    failed_audio_session: Session,
    db: AsyncSession,
):
    mock_task.delay = lambda *a, **kw: None
    audio_dir = Path(settings.audio_temp_dir) / str(failed_audio_session.id)
    audio_dir.mkdir(parents=True, exist_ok=True)
    failed_audio_session.audio_file_path = str(audio_dir)
    # The failed run's stamp, a day old. A retry is a new run and must restart
    # the elapsed timer rather than inherit it (#534).
    stale = datetime.now(timezone.utc) - timedelta(days=1)
    failed_audio_session.audio_processing_started_at = stale
    await db.flush()
    resp = await gm_client.post(f"/api/sessions/{failed_audio_session.id}/audio/retry")
    assert resp.status_code == 202

    await db.refresh(failed_audio_session)
    assert failed_audio_session.audio_processing_started_at > stale + timedelta(
        hours=23
    )


@patch("app.tasks.reminder_tasks.process_audio")
async def test_retry_non_failed_audio_rejected(
    mock_task,
    gm_client: AsyncClient,
    campaign: Campaign,
    ready_audio_session: Session,
):
    mock_task.delay = lambda *a, **kw: None
    resp = await gm_client.post(f"/api/sessions/{ready_audio_session.id}/audio/retry")
    assert resp.status_code == 409


@patch("app.tasks.reminder_tasks.process_audio")
async def test_retry_failed_audio_rejects_invalid_stored_path(
    mock_task,
    gm_client: AsyncClient,
    failed_audio_session: Session,
    db: AsyncSession,
):
    mock_task.delay = lambda *a, **kw: None
    failed_audio_session.audio_file_path = "/tmp/questboard-audio-test-evil/session-dir"
    await db.flush()

    resp = await gm_client.post(f"/api/sessions/{failed_audio_session.id}/audio/retry")
    assert resp.status_code == 409
    assert "Stored audio path is invalid" in resp.json()["detail"]


# ── ICS download ───────────────────────────────────────────────────────────────


async def test_download_ics_confirmed_session(
    gm_client: AsyncClient, confirmed_session: Session
):
    resp = await gm_client.get(f"/api/sessions/{confirmed_session.id}/calendar.ics")
    assert resp.status_code == 200
    assert "text/calendar" in resp.headers["content-type"]
    assert "BEGIN:VCALENDAR" in resp.text


async def test_download_ics_proposed_session_rejected(
    gm_client: AsyncClient, vote_session: Session
):
    """No scheduled time, nothing to put in a calendar. 400, not 404: the
    session exists, it just has no date yet."""
    resp = await gm_client.get(f"/api/sessions/{vote_session.id}/calendar.ics")
    assert resp.status_code == 400


async def test_download_ics_carries_the_session_times(
    gm_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    """The event's times come from the session, computed server-side once."""
    confirmed_session.confirmed_time = datetime(2026, 5, 1, 18, 30, tzinfo=timezone.utc)
    confirmed_session.end_time = datetime(2026, 5, 1, 22, 0, tzinfo=timezone.utc)
    await db.flush()

    body = (
        await gm_client.get(f"/api/sessions/{confirmed_session.id}/calendar.ics")
    ).text
    assert "BEGIN:VEVENT" in body
    assert f"UID:{confirmed_session.id}@questboard" in body
    assert "DTSTAMP:" in body
    assert "DTSTART:20260501T183000Z" in body
    assert "DTEND:20260501T220000Z" in body
    # The number, not the title, is what SUMMARY carries now (D86, lane 10
    # #736) — the title moved into DESCRIPTION.
    assert f"SUMMARY:Session {confirmed_session.number} \xb7 Test Campaign" in body
    assert "DESCRIPTION:Confirmed Session" in body
    assert (
        'attachment; filename="Confirmed_Session.ics"'
        in (
            (
                await gm_client.get(
                    f"/api/sessions/{confirmed_session.id}/calendar.ics"
                )
            ).headers["content-disposition"]
        )
    )


async def test_download_ics_is_open_to_any_member(
    player_client: AsyncClient,
    campaign_with_player: Campaign,
    confirmed_session: Session,
):
    """Adding the game to your own calendar is not a GM action (#389)."""
    resp = await player_client.get(f"/api/sessions/{confirmed_session.id}/calendar.ics")
    assert resp.status_code == 200
    assert "text/calendar" in resp.headers["content-type"]


async def test_download_ics_is_closed_to_non_members(
    player_client: AsyncClient, campaign: Campaign, confirmed_session: Session
):
    """`campaign` has no player member, so this is an outsider."""
    resp = await player_client.get(f"/api/sessions/{confirmed_session.id}/calendar.ics")
    assert resp.status_code == 403


async def test_download_ics_follows_a_session_past_confirmed(
    gm_client: AsyncClient, confirmed_session: Session, db: AsyncSession
):
    """The page offers this wherever it offers the Google link — i.e. whenever
    the session has a time — so the endpoint must agree (#389)."""
    confirmed_session.status = SessionStatus.completed
    await db.flush()

    resp = await gm_client.get(f"/api/sessions/{confirmed_session.id}/calendar.ics")
    assert resp.status_code == 200
    assert "STATUS:CONFIRMED" in resp.text

    confirmed_session.status = SessionStatus.cancelled
    await db.flush()

    resp = await gm_client.get(f"/api/sessions/{confirmed_session.id}/calendar.ics")
    assert resp.status_code == 200
    # How a calendar client is told to drop an event it already has.
    assert "STATUS:CANCELLED" in resp.text


# ── Recording dashboard live status ───────────────────────────────────────────


async def test_record_live_passes_uncaptured_members(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    campaign.guild_id = "guild-123"
    db.add(AppSetting(key="bot_url", value={"url": "http://bot:8080"}))
    db.add(AppSetting(key="bot_api_key", value={"key": "secret-key"}))
    await db.flush()

    bot_payload = {
        "active": True,
        "session_id": str(confirmed_session.id),
        "session_title": confirmed_session.title,
        "elapsed_seconds": 42,
        "speakers": [
            {"user_id": "111", "display_name": "Aster", "seconds_captured": 40}
        ],
        "uncaptured_members": [{"user_id": "222", "display_name": "Bryn"}],
    }
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = bot_payload
    mock_instance = MagicMock()
    mock_instance.__aenter__ = AsyncMock(return_value=mock_instance)
    mock_instance.__aexit__ = AsyncMock(return_value=None)
    mock_instance.get = AsyncMock(return_value=mock_response)

    with patch(
        "app.services.bot_pubsub.get_cached_recording_status",
        new_callable=AsyncMock,
        return_value=None,
    ), patch("httpx.AsyncClient", return_value=mock_instance):
        resp = await gm_client.get(f"/api/sessions/{confirmed_session.id}/record/live")

    assert resp.status_code == 200
    assert resp.json()["uncaptured_members"] == [
        {"user_id": "222", "display_name": "Bryn"}
    ]


async def test_record_live_uses_cached_redis_status(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    campaign.guild_id = "guild-123"
    cached_payload = {
        "active": True,
        "session_id": str(confirmed_session.id),
        "elapsed_seconds": 7,
        "speakers": [],
        "uncaptured_members": [],
    }
    await db.flush()

    with patch(
        "app.services.bot_pubsub.get_cached_recording_status",
        new_callable=AsyncMock,
        return_value=cached_payload,
    ), patch("httpx.AsyncClient") as mock_http:
        resp = await gm_client.get(f"/api/sessions/{confirmed_session.id}/record/live")

    assert resp.status_code == 200
    assert resp.json() == cached_payload
    mock_http.assert_not_called()


async def test_record_stream_emits_cached_and_live_updates(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
):
    campaign.guild_id = "guild-123"
    await db.flush()

    cached_payload = {
        "active": False,
    }
    live_payload = {
        "active": True,
        "session_id": str(confirmed_session.id),
        "elapsed_seconds": 9,
        "speakers": [{"display_name": "Aster", "seconds_captured": 8}],
        "uncaptured_members": [],
    }

    async def fake_subscribe(guild_id: str):
        assert guild_id == "guild-123"
        yield live_payload

    with patch(
        "app.services.bot_pubsub.get_cached_recording_status",
        new_callable=AsyncMock,
        return_value=cached_payload,
    ), patch(
        "app.services.bot_pubsub.subscribe_recording_status",
        fake_subscribe,
    ):
        response = await asyncio.wait_for(
            gm_client.get(f"/api/sessions/{confirmed_session.id}/record/stream"),
            timeout=2.0,
        )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "event: recording" in response.text
    assert '"active": false' in response.text
    assert '"active": true' in response.text


# ── audio_processing_started_at migration (#534) ───────────────────────────────


def _alembic_scripts():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    backend_root = Path(__file__).resolve().parent.parent
    config = Config(str(backend_root / "alembic.ini"))
    config.set_main_option("script_location", str(backend_root / "alembic"))
    return ScriptDirectory.from_config(config)


def test_the_processing_started_at_migration_is_on_the_one_chain():
    """It was the head; #643 chained ``d3e4f5a6b7c8`` onto it.

    What stays true as migrations land: exactly one head, and this migration is
    still on the way to it. The current tip is pinned by
    ``tests/test_campaign_ownership.py``.
    """
    scripts = _alembic_scripts()
    heads = list(scripts.get_heads())
    assert len(heads) == 1, heads
    chain = {rev.revision for rev in scripts.iterate_revisions(heads[0], "base")}
    assert "c2d3e4f5a6b7" in chain
    assert scripts.get_revision("c2d3e4f5a6b7").down_revision == "b1c2d3e4f5a6"


def test_the_processing_started_at_migration_is_raw_ddl_and_backfills():
    """Raw SQL per CLAUDE.md. The backfill is the part that matters: a session
    mid-pipeline during the upgrade keeps the anchor its timer already had,
    rather than blanking."""
    source = (
        Path(__file__).resolve().parent.parent
        / "alembic"
        / "versions"
        / "c2d3e4f5a6b7_audio_processing_started_at.py"
    ).read_text(encoding="utf-8")

    assert "ADD COLUMN audio_processing_started_at TIMESTAMPTZ" in source
    assert "SET audio_processing_started_at = updated_at" in source
    assert "WHERE audio_processing_status = 'processing'" in source
    assert "op.add_column(" not in source
