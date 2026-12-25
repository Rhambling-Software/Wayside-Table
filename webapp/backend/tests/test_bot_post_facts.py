"""What every Discord post needs to know about its session (lane 10, #736).

Since lane 10 every bot post names the session by number and says Where (the
campaign's voice channel, D159). These pin the helper that reads both, the
"Who's in" line's source, and that each event carrying them does so — all
additively, so the bot contract stays at 2.
"""

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.session_attendance import RsvpStatus, SessionAttendance
from app.models.user import User
from app.services.bot_post_facts import (
    display_name,
    played_facts,
    rsvp_facts,
    session_facts,
    when_iso,
)

# ── The pieces ────────────────────────────────────────────────────────────────


def test_session_facts_are_the_number_and_the_voice_channel():
    session = SimpleNamespace(number=14)
    campaign = SimpleNamespace(voice_channel_id="123456789012345678")
    assert session_facts(session, campaign) == {
        "number": 14,
        "voice_channel_id": "123456789012345678",
    }


def test_the_sessions_own_title_travels_stripped():
    campaign = SimpleNamespace(voice_channel_id=None)
    facts = session_facts(
        SimpleNamespace(number=14, title="  The Lantern Market at Dusk \n"), campaign
    )
    assert facts["title"] == "The Lantern Market at Dusk"


def test_a_session_with_no_title_sends_none_never_a_placeholder():
    campaign = SimpleNamespace(voice_channel_id=None)
    for title in (None, "", "   \n"):
        facts = session_facts(SimpleNamespace(number=14, title=title), campaign)
        assert "title" not in facts
    assert "title" not in session_facts(SimpleNamespace(number=14), campaign)


def test_no_voice_channel_means_no_where_rather_than_a_wrong_one():
    """IS-456: a blank or non-snowflake channel is left out entirely."""
    for voice in (None, "", "  ", "the-accord"):
        facts = session_facts(
            SimpleNamespace(number=14), SimpleNamespace(voice_channel_id=voice)
        )
        assert facts == {"number": 14}


def test_the_campaigns_zone_travels_with_every_session_post():
    """#1167: the bot names the zone beside Discord's own local time."""
    campaign = SimpleNamespace(voice_channel_id=None, timezone="Europe/Berlin")
    assert session_facts(SimpleNamespace(number=14), campaign) == {
        "number": 14,
        "timezone": "Europe/Berlin",
    }
    assert played_facts(SimpleNamespace(number=3, recorded_seconds=None), campaign) == {
        "number": 3,
        "timezone": "Europe/Berlin",
    }
    for blank in (None, "", "  "):
        campaign = SimpleNamespace(voice_channel_id=None, timezone=blank)
        assert "timezone" not in session_facts(SimpleNamespace(number=14), campaign)


def test_played_facts_add_the_recordings_length_only_when_there_was_one():
    campaign = SimpleNamespace(voice_channel_id=None)
    assert played_facts(
        SimpleNamespace(number=3, recorded_seconds=13200), campaign
    ) == {
        "number": 3,
        "duration_s": 13200,
    }
    assert played_facts(SimpleNamespace(number=3, recorded_seconds=None), campaign) == {
        "number": 3
    }


def test_display_name_prefers_the_override():
    assert (
        display_name(SimpleNamespace(display_name_override="Dana", display_name="D W"))
        == "Dana"
    )
    assert (
        display_name(SimpleNamespace(display_name_override=None, display_name="Dana"))
        == "Dana"
    )
    assert display_name(None) is None


def test_when_iso_is_aware_utc():
    naive = datetime(2026, 9, 28, 19, 0)
    assert when_iso(naive) == "2026-09-28T19:00:00+00:00"
    assert when_iso(None) is None


async def test_who_is_in_counts_only_answers_given(
    db: AsyncSession,
    campaign_with_player: Campaign,
    confirmed_session: Session,
    gm_user: User,
    player_user: User,
):
    """Not answering is not "no": someone silent is in none of the lists."""
    db.add(
        SessionAttendance(
            session_id=confirmed_session.id,
            user_id=player_user.id,
            rsvp_status=RsvpStatus.maybe,
        )
    )
    await db.flush()

    facts = await rsvp_facts(db, confirmed_session.id, campaign_with_player.id)

    assert facts == {
        "rsvp": {"yes": [], "maybe": [player_user.effective_display_name], "no": []}
    }


# ── The events carry them ─────────────────────────────────────────────────────


async def test_the_timeslots_read_carries_the_number(
    bot_client: AsyncClient, vote_session: Session
):
    resp = await bot_client.get(f"/api/bot/sessions/{vote_session.id}/timeslots")
    assert resp.status_code == 200
    assert resp.json()["number"] == vote_session.number


async def test_approval_names_the_session_and_who_approved_it(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
):
    """EX-035: "The summary · Session 14", "Approved by …"."""
    campaign.guild_id = "777"
    campaign.notification_channel_id = "999"
    campaign.voice_channel_id = "555"
    session = Session(
        campaign_id=campaign.id,
        title="The Amberwake Council",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        audio_processing_status=AudioProcessingStatus.ready,
        summary="The accord was signed at the amber gate.",
    )
    db.add(session)
    await db.flush()

    with (
        patch(
            "app.services.bot_pubsub.publish_bot_event_async", new_callable=AsyncMock
        ) as publish,
        patch("app.tasks.wiki_tasks.generate_lore_proposals"),
    ):
        resp = await gm_client.post(f"/api/sessions/{session.id}/approve")

    assert resp.status_code == 200, resp.text
    extra = publish.await_args.args[0]["extra"]
    assert extra["number"] == session.number
    assert extra["voice_channel_id"] == "555"
    assert extra["approved_by"] == display_name(gm_user)
    assert extra["summary"] == "The accord was signed at the amber gate."


async def test_a_cancellation_carries_who_and_when(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
    confirmed_session: Session,
    gm_user: User,
):
    """EX-028: "Dana cancelled Session 14, planned for …: “reason”"."""
    campaign.guild_id = "777"
    campaign.notification_channel_id = "999"
    await db.flush()

    with patch("app.services.session_service.enqueue", new_callable=AsyncMock) as enq:
        resp = await gm_client.post(
            f"/api/sessions/{confirmed_session.id}/cancel",
            json={"reason": "Half of us are ill."},
        )

    assert resp.status_code == 200, resp.text
    calls = [c for c in enq.await_args_list if "post_extra" in c.kwargs]
    assert len(calls) == 1
    post_extra = calls[0].kwargs["post_extra"]
    assert post_extra["number"] == confirmed_session.number
    assert post_extra["cancelled_by"] == display_name(gm_user)
    assert post_extra["confirmed_time"].startswith(
        confirmed_session.confirmed_time.date().isoformat()
    )


async def test_a_reminder_says_where_and_who_is_in(
    db: AsyncSession,
    campaign_with_player: Campaign,
    gm_user: User,
    player_user: User,
    same_task_session,
):
    """EX-026: When, Where and "Who's in: Priya · Ines maybe"."""
    from app.tasks.reminder_tasks import _poll_session_reminders_async

    campaign = campaign_with_player
    campaign.guild_id = "guild-123"
    campaign.notification_channel_id = "channel-123"
    campaign.voice_channel_id = "555444333222111000"
    campaign.reminder_offsets_minutes = [60]

    upcoming = Session(
        campaign_id=campaign.id,
        title="Next Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.confirmed,
        confirmed_time=datetime.now(timezone.utc) + timedelta(minutes=60, seconds=-10),
        created_by=gm_user.id,
    )
    db.add(upcoming)
    await db.flush()
    db.add(
        SessionAttendance(
            session_id=upcoming.id, user_id=player_user.id, rsvp_status=RsvpStatus.yes
        )
    )
    await db.flush()

    published: list[dict] = []
    with patch(
        "app.tasks.reminder_tasks.publish_bot_event", side_effect=published.append
    ):
        await _poll_session_reminders_async()

    assert len(published) == 1
    extra = published[0]["extra"]
    assert extra["number"] == upcoming.number
    assert extra["voice_channel_id"] == "555444333222111000"
    assert extra["rsvp"] == {
        "yes": [player_user.effective_display_name],
        "maybe": [],
        "no": [],
    }


def test_the_tasks_splat_the_facts_under_their_own_keys():
    """A task queued before lane 10 has no post_extra and still runs; one
    queued after carries the facts, and they never override the task's own
    keys. The task's own title argument is the display name ("Session 14" for
    an untitled session) and is never sent as the bot's ``title`` (#1184): the
    real title comes only from ``session_facts``."""
    from app.tasks import announcement_tasks

    published: list[dict] = []
    with patch.object(announcement_tasks, "publish_bot_event", published.append):
        announcement_tasks.send_session_cancelled.run(
            str(uuid.uuid4()),
            str(uuid.uuid4()),
            "The Amberwake Accord",
            "The Amberwake Council",
            "777",
            "999",
            reason="Ill.",
            post_extra={
                "number": 14,
                "cancelled_by": "Dana",
                "title": "The Lantern Market",
            },
        )
        announcement_tasks.send_session_cancelled.run(
            str(uuid.uuid4()),
            str(uuid.uuid4()),
            "The Amberwake Accord",
            "The Amberwake Council",
            "777",
            "999",
        )

    first, second = (p["extra"] for p in published)
    assert first["number"] == 14
    assert first["cancelled_by"] == "Dana"
    assert first["title"] == "The Lantern Market"
    assert "number" not in second
    assert "title" not in second


async def test_a_proposed_vote_says_when_it_closes(
    gm_client: AsyncClient,
    db: AsyncSession,
    campaign: Campaign,
):
    """EX-019: "Voting closes Thursday" — only when the campaign closes votes
    itself."""
    campaign.guild_id = "777"
    campaign.notification_channel_id = "999"
    campaign.vote_auto_close_hours = 48
    await db.flush()
    now = datetime.now(timezone.utc)

    with (
        patch("app.services.session_service.enqueue", new_callable=AsyncMock) as enq,
        patch(
            "app.services.session_service.off_loop",
            new_callable=AsyncMock,
            return_value=SimpleNamespace(id="task-1"),
        ),
    ):
        resp = await gm_client.post(
            f"/api/campaigns/{campaign.id}/sessions",
            json={
                "title": "The Amberwake Council",
                "scheduling_mode": "vote",
                "proposed_times": [
                    (now + timedelta(days=7)).isoformat(),
                    (now + timedelta(days=8)).isoformat(),
                ],
            },
        )

    assert resp.status_code == 201, resp.text
    calls = [c for c in enq.await_args_list if "post_extra" in c.kwargs]
    assert len(calls) == 1
    post_extra = calls[0].kwargs["post_extra"]
    assert post_extra["number"] == resp.json()["number"]
    closes = datetime.fromisoformat(post_extra["closes_at"])
    assert timedelta(hours=47) < closes - now < timedelta(hours=49)


def test_a_one_shots_first_session_carries_its_premise():
    """#1519: the campaign's description is a one-shot's pitch."""
    from app.services.bot_post_facts import PREMISE_MAX, premise_facts

    one_shot = SimpleNamespace(
        is_one_shot=True, description="  Five bears, one vault.  "
    )
    assert premise_facts(SimpleNamespace(number=1), one_shot) == {
        "premise": "Five bears, one vault."
    }
    assert premise_facts(SimpleNamespace(number=None), one_shot) == {
        "premise": "Five bears, one vault."
    }
    # A later session, a long campaign, or nothing written sends nothing.
    assert premise_facts(SimpleNamespace(number=2), one_shot) == {}
    long_campaign = SimpleNamespace(is_one_shot=False, description="A saga.")
    assert premise_facts(SimpleNamespace(number=1), long_campaign) == {}
    assert (
        premise_facts(
            SimpleNamespace(number=1), SimpleNamespace(is_one_shot=True, description="")
        )
        == {}
    )
    # A long premise is cut to fit a post, and says so.
    long = SimpleNamespace(is_one_shot=True, description="x" * (PREMISE_MAX + 50))
    text = premise_facts(SimpleNamespace(number=1), long)["premise"]
    assert len(text) == PREMISE_MAX and text.endswith("…")
