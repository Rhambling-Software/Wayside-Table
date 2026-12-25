"""Nudging the people who have not answered "Are you in?" (#1158, D302, D303).

What matters here is what is *enqueued*: the event the bot is handed, and the
notification rows that go out by email. Neither sender is mocked beyond the
last hop (the stream publish, the delivery queue).
"""

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.notification import (
    CampaignMute,
    Notification,
    NotificationSetting,
)
from app.models.platform_link import PlatformLink, PlatformType
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_attendance import RsvpStatus, SessionAttendance
from app.models.user import User
from app.services import bot_features, rsvp_nudge_service
from app.tasks.reminder_tasks import _poll_rsvp_nudges_async

PUBLISH = "app.services.rsvp_nudge_service.publish_bot_event"
QUEUE = "app.services.notification_service._queue_deliveries"


@pytest.fixture(autouse=True)
def _no_delivery_queue():
    """A nudge writes in-app rows for the unlinked; nothing is really queued."""
    with patch(QUEUE, lambda _ids: None):
        yield


@pytest.fixture
def bot_can_nudge(monkeypatch):
    """A bot whose ``/identity`` lists ``rsvp_nudge``."""

    async def _features(_db):
        return frozenset({"rsvp_nudge"})

    monkeypatch.setattr(bot_features, "bot_features", _features)


async def _user(
    db: AsyncSession, name: str, *, email: str | None = None, discord: str | None = None
) -> User:
    user = User(
        oidc_sub=f"{name}-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name=name,
        email=email,
        timezone="UTC",
    )
    db.add(user)
    await db.flush()
    if discord:
        db.add(
            PlatformLink(
                user_id=user.id,
                platform=PlatformType.discord,
                platform_user_id=discord,
                verified_at=datetime.now(timezone.utc),
            )
        )
        await db.flush()
    return user


async def _join(db, campaign, user, role=MemberRole.player) -> None:
    db.add(CampaignMember(campaign_id=campaign.id, user_id=user.id, role=role))
    await db.flush()


async def _answer(db, session, user, status: RsvpStatus) -> None:
    db.add(
        SessionAttendance(
            session_id=session.id,
            user_id=user.id,
            rsvp_status=status,
            rsvp_at=datetime.now(timezone.utc),
        )
    )
    await db.flush()


async def _session(
    db, campaign, gm, *, days: float = 3, status=SessionStatus.confirmed, **fields
) -> Session:
    s = Session(
        campaign_id=campaign.id,
        title="The Amberwake Council",
        scheduling_mode=fields.pop("scheduling_mode", SchedulingMode.direct),
        status=status,
        confirmed_time=datetime.now(timezone.utc) + timedelta(days=days),
        created_by=gm.id,
        **fields,
    )
    db.add(s)
    await db.flush()
    return s


@pytest_asyncio.fixture
async def discord_table(db: AsyncSession, campaign: Campaign, gm_user: User) -> dict:
    """A campaign with a Discord channel and a mixed table.

    Unanswered: Ana (linked), Bea (linked), Dev (not linked). Answered: Cal
    (yes), Eli (maybe), Fay (no). Muted and unanswered: Gus (linked).
    """
    campaign.guild_id = "777666555444333222"
    campaign.notification_channel_id = "999888777666555444"
    campaign.timezone = "America/Chicago"
    people = {
        "ana": await _user(db, "Ana", discord="1001"),
        "bea": await _user(db, "Bea", discord="1002"),
        "dev": await _user(db, "Dev"),
        "cal": await _user(db, "Cal", discord="1004"),
        "eli": await _user(db, "Eli", discord="1005"),
        "fay": await _user(db, "Fay", discord="1006"),
        "gus": await _user(db, "Gus", discord="1007"),
    }
    for person in people.values():
        await _join(db, campaign, person)
    session = await _session(db, campaign, gm_user)
    await _answer(db, session, people["cal"], RsvpStatus.yes)
    await _answer(db, session, people["eli"], RsvpStatus.maybe)
    await _answer(db, session, people["fay"], RsvpStatus.no)
    db.add(CampaignMute(user_id=people["gus"].id, campaign_id=campaign.id))
    await db.flush()
    return {"campaign": campaign, "session": session, "people": people}


# ── The GM's button ──────────────────────────────────────────────────────────


async def test_it_names_only_the_unanswered_and_only_those_not_muted(
    gm_client: AsyncClient, discord_table: dict, bot_can_nudge, db: AsyncSession
):
    session = discord_table["session"]
    with patch(PUBLISH) as publish:
        resp = await gm_client.post(f"/api/sessions/{session.id}/remind-unanswered")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["reminded"] == 3
    assert body["via"] == "discord"
    assert body["at"]

    publish.assert_called_once()
    event = publish.call_args.args[0]
    assert event["event_type"] == "rsvp_nudge"
    assert event["session_id"] == str(session.id)
    assert event["guild_id"] == "777666555444333222"
    assert event["channel_id"] == "999888777666555444"
    extra = event["extra"]
    # Linked accounts are mentioned; the one not linked is named. The GM, the
    # three answers (a maybe is an answer) and the muted member are absent.
    assert sorted(extra["discord_user_ids"]) == ["1001", "1002"]
    assert extra["unlinked_count"] == 1
    assert extra["unanswered_count"] == 3
    # Nothing a person typed rides in the event; the zone is a name to resolve.
    assert "title" not in extra and "campaign_name" not in extra
    assert "unlinked_names" not in extra and "Dev" not in str(event)
    assert "The Amberwake Council" not in str(event)
    assert extra["timezone"] == discord_table["campaign"].timezone
    assert extra["confirmed_time"].startswith(
        session.confirmed_time.astimezone(timezone.utc).isoformat()[:16]
    )
    assert "BOT_API_KEY" not in str(event)

    await db.refresh(session)
    assert session.rsvp_nudged_at is not None
    assert session.rsvp_auto_nudged_for is None  # the button is not the automatic one


async def test_it_is_audited(
    gm_client: AsyncClient,
    discord_table: dict,
    bot_can_nudge,
    db: AsyncSession,
    gm_user,
):
    session = discord_table["session"]
    with patch(PUBLISH):
        await gm_client.post(f"/api/sessions/{session.id}/remind-unanswered")

    row = await db.scalar(
        select(AuditLog).where(
            AuditLog.event == "session.rsvp_nudged",
            AuditLog.target_id == str(session.id),
        )
    )
    assert row is not None
    assert row.actor_id == gm_user.id
    assert "3 people" in row.description


async def test_a_second_press_inside_twelve_hours_is_a_409_that_says_when(
    gm_client: AsyncClient, discord_table: dict, bot_can_nudge
):
    session = discord_table["session"]
    with patch(PUBLISH) as publish:
        first = await gm_client.post(f"/api/sessions/{session.id}/remind-unanswered")
        second = await gm_client.post(f"/api/sessions/{session.id}/remind-unanswered")

    assert first.status_code == 200
    assert second.status_code == 409
    assert "after" in second.json()["detail"]
    assert publish.call_count == 1


async def test_it_can_go_again_once_twelve_hours_have_passed(
    gm_client: AsyncClient, discord_table: dict, bot_can_nudge, db: AsyncSession
):
    session = discord_table["session"]
    session.rsvp_nudged_at = datetime.now(timezone.utc) - timedelta(hours=12, minutes=1)
    await db.flush()
    with patch(PUBLISH) as publish:
        resp = await gm_client.post(f"/api/sessions/{session.id}/remind-unanswered")
    assert resp.status_code == 200
    assert publish.call_count == 1


async def test_a_player_cannot_press_it(
    player_client: AsyncClient, discord_table: dict, bot_can_nudge
):
    session = discord_table["session"]
    with patch(PUBLISH) as publish:
        resp = await player_client.post(f"/api/sessions/{session.id}/remind-unanswered")
    assert resp.status_code in (403, 404)
    publish.assert_not_called()


async def test_nobody_unanswered_sends_nothing_and_claims_nothing(
    gm_client: AsyncClient,
    discord_table: dict,
    bot_can_nudge,
    db: AsyncSession,
):
    session = discord_table["session"]
    for key in ("ana", "bea", "dev", "gus"):
        await _answer(db, session, discord_table["people"][key], RsvpStatus.yes)
    with patch(PUBLISH) as publish:
        resp = await gm_client.post(f"/api/sessions/{session.id}/remind-unanswered")
    assert resp.status_code == 409
    assert "answered" in resp.json()["detail"]
    publish.assert_not_called()
    await db.refresh(session)
    assert session.rsvp_nudged_at is None


@pytest.mark.parametrize(
    "status",
    [
        SessionStatus.proposed,  # a vote, or a pencilled-in session (D100)
        SessionStatus.cancelled,
        SessionStatus.in_progress,
        SessionStatus.completed,
    ],
)
async def test_states_that_never_send(
    gm_client: AsyncClient,
    discord_table: dict,
    bot_can_nudge,
    db: AsyncSession,
    status,
):
    session = discord_table["session"]
    session.status = status
    await db.flush()
    with patch(PUBLISH) as publish:
        resp = await gm_client.post(f"/api/sessions/{session.id}/remind-unanswered")
    assert resp.status_code == 409
    publish.assert_not_called()


async def test_a_pencilled_in_session_is_not_nudged(
    gm_client: AsyncClient,
    discord_table: dict,
    bot_can_nudge,
    db: AsyncSession,
    gm_user,
):
    campaign = discord_table["campaign"]
    pencilled = await _session(
        db,
        campaign,
        gm_user,
        status=SessionStatus.proposed,
        scheduling_mode=SchedulingMode.tentative,
    )
    with patch(PUBLISH) as publish:
        resp = await gm_client.post(f"/api/sessions/{pencilled.id}/remind-unanswered")
    assert resp.status_code == 409
    publish.assert_not_called()


async def test_a_session_that_has_started_is_not_nudged(
    gm_client: AsyncClient, discord_table: dict, bot_can_nudge, db: AsyncSession
):
    session = discord_table["session"]
    session.confirmed_time = datetime.now(timezone.utc) - timedelta(minutes=5)
    await db.flush()
    with patch(PUBLISH) as publish:
        resp = await gm_client.post(f"/api/sessions/{session.id}/remind-unanswered")
    assert resp.status_code == 409
    publish.assert_not_called()


async def test_an_archived_campaign_is_not_nudged(
    gm_client: AsyncClient, discord_table: dict, bot_can_nudge, db: AsyncSession
):
    campaign = discord_table["campaign"]
    campaign.is_archived = True
    await db.flush()
    with patch(PUBLISH) as publish:
        resp = await gm_client.post(
            f"/api/sessions/{discord_table['session'].id}/remind-unanswered"
        )
    assert resp.status_code == 409
    publish.assert_not_called()


async def test_a_binned_campaign_is_not_nudged(
    discord_table: dict, bot_can_nudge, db: AsyncSession
):
    campaign = discord_table["campaign"]
    campaign.deleted_at = datetime.now(timezone.utc)
    await db.flush()
    with patch(PUBLISH) as publish:
        with pytest.raises(rsvp_nudge_service.NudgeRefused):
            await rsvp_nudge_service.send_nudge(
                db, discord_table["session"], None, automatic=False
            )
    publish.assert_not_called()


async def test_an_older_bot_is_never_handed_the_event(
    gm_client: AsyncClient, discord_table: dict, monkeypatch, db: AsyncSession
):
    async def _only_dm(_db):
        return frozenset({"dm", "record_test"})

    monkeypatch.setattr(bot_features, "bot_features", _only_dm)
    session = discord_table["session"]
    with patch(PUBLISH) as publish:
        resp = await gm_client.post(f"/api/sessions/{session.id}/remind-unanswered")
    assert resp.status_code == 409
    assert resp.json() == {
        "detail": "The bot is an older version and can't post this yet. "
        "Ask whoever runs Wayside Table to update it."
    }
    publish.assert_not_called()
    await db.refresh(session)
    assert session.rsvp_nudged_at is None


async def test_a_bot_that_does_not_answer_is_not_called_out_of_date(
    gm_client: AsyncClient, discord_table: dict, monkeypatch, db: AsyncSession
):
    async def _unreachable(_db):
        return None

    monkeypatch.setattr(bot_features, "bot_features", _unreachable)
    session = discord_table["session"]
    with patch(PUBLISH) as publish:
        resp = await gm_client.post(f"/api/sessions/{session.id}/remind-unanswered")
    assert resp.status_code == 503
    assert resp.json() == {"detail": "The bot isn't answering. Try again in a minute."}
    publish.assert_not_called()
    await db.refresh(session)
    assert session.rsvp_nudged_at is None


async def test_a_failed_publish_gives_the_claim_back(
    gm_client: AsyncClient, discord_table: dict, bot_can_nudge, db: AsyncSession
):
    session = discord_table["session"]
    with patch(PUBLISH, side_effect=RuntimeError("redis down")):
        resp = await gm_client.post(f"/api/sessions/{session.id}/remind-unanswered")
    assert resp.status_code == 409
    await db.refresh(session)
    assert session.rsvp_nudged_at is None
    with patch(PUBLISH) as publish:
        again = await gm_client.post(f"/api/sessions/{session.id}/remind-unanswered")
    assert again.status_code == 200
    assert publish.call_count == 1


async def _unlink(db: AsyncSession, *users: User) -> None:
    for user in users:
        for link in (
            await db.scalars(
                select(PlatformLink).where(PlatformLink.user_id == user.id)
            )
        ).all():
            await db.delete(link)
    await db.flush()


async def test_every_unanswered_player_unlinked_posts_nothing_but_claims_it(
    gm_client: AsyncClient, discord_table: dict, monkeypatch, db: AsyncSession
):
    # An older bot does not matter either: there is nothing to hand it.
    async def _only_dm(_db):
        return frozenset({"dm"})

    monkeypatch.setattr(bot_features, "bot_features", _only_dm)
    people = discord_table["people"]
    await _unlink(db, people["ana"], people["bea"])
    session = discord_table["session"]
    with patch(PUBLISH) as publish:
        resp = await gm_client.post(f"/api/sessions/{session.id}/remind-unanswered")

    assert resp.status_code == 200, resp.text
    assert resp.json()["via"] == "app"
    assert resp.json()["reminded"] == 3
    publish.assert_not_called()
    await db.refresh(session)
    assert session.rsvp_nudged_at is not None
    # ...and all three are reminded in Wayside Table, in the bell.
    rows = await _rows(db, session)
    assert {r.user_id for r in rows} == {
        people["ana"].id,
        people["bea"].id,
        people["dev"].id,
    }
    assert all(r.kind == "session_reminder" and r.in_bell is True for r in rows)


async def _rows(db: AsyncSession, session: Session) -> list[Notification]:
    return list(
        (
            await db.execute(
                select(Notification).where(Notification.subject_id == session.id)
            )
        )
        .scalars()
        .all()
    )


async def test_mixed_table_pings_the_linked_and_reminds_the_unlinked_in_the_app(
    gm_client: AsyncClient, discord_table: dict, bot_can_nudge, db: AsyncSession
):
    session = discord_table["session"]
    people = discord_table["people"]
    with patch(PUBLISH) as publish:
        resp = await gm_client.post(f"/api/sessions/{session.id}/remind-unanswered")

    assert resp.status_code == 200, resp.text
    assert resp.json()["via"] == "discord"
    assert resp.json()["reminded"] == 3  # two pinged, one in the app
    publish.assert_called_once()
    assert publish.call_args.args[0]["extra"]["unlinked_count"] == 1
    # Only the unlinked one has a row; the pinged get no extra in-app one.
    rows = await _rows(db, session)
    assert [r.user_id for r in rows] == [people["dev"].id]
    assert rows[0].kind == "session_reminder" and rows[0].in_bell is True


async def test_an_unlinked_player_who_muted_the_campaign_is_not_counted(
    gm_client: AsyncClient, discord_table: dict, bot_can_nudge, db: AsyncSession
):
    session = discord_table["session"]
    people = discord_table["people"]
    db.add(
        CampaignMute(user_id=people["dev"].id, campaign_id=discord_table["campaign"].id)
    )
    await db.flush()
    with patch(PUBLISH) as publish:
        resp = await gm_client.post(f"/api/sessions/{session.id}/remind-unanswered")

    assert resp.status_code == 200, resp.text
    assert resp.json()["reminded"] == 2
    assert publish.call_args.args[0]["extra"]["unlinked_count"] == 0
    assert await _rows(db, session) == []


async def test_nobody_left_to_remind_is_refused_and_claims_nothing(
    gm_client: AsyncClient, discord_table: dict, bot_can_nudge, db: AsyncSession
):
    session = discord_table["session"]
    people = discord_table["people"]
    await _answer(db, session, people["ana"], RsvpStatus.yes)
    await _answer(db, session, people["bea"], RsvpStatus.yes)
    db.add(
        CampaignMute(user_id=people["dev"].id, campaign_id=discord_table["campaign"].id)
    )
    await db.flush()
    with patch(PUBLISH) as publish:
        resp = await gm_client.post(f"/api/sessions/{session.id}/remind-unanswered")

    assert resp.status_code == 409
    assert "nobody to remind" in resp.json()["detail"]
    publish.assert_not_called()
    await db.refresh(session)
    assert session.rsvp_nudged_at is None
    assert await _rows(db, session) == []


async def test_the_automatic_nudge_with_nobody_linked_posts_nothing_and_goes_once(
    discord_table: dict, bot_can_nudge, same_task_session, db: AsyncSession
):
    people = discord_table["people"]
    await _unlink(db, people["ana"], people["bea"])
    session = discord_table["session"]
    session.confirmed_time = datetime.now(timezone.utc) + timedelta(minutes=2880)
    await db.flush()

    assert await _poll() == []
    await db.refresh(session)
    assert session.rsvp_auto_nudged_for is not None
    assert await _poll() == []


async def test_the_gm_reads_when_it_last_went_and_a_player_does_not(
    gm_client: AsyncClient, discord_table: dict, bot_can_nudge
):
    session = discord_table["session"]
    with patch(PUBLISH):
        await gm_client.post(f"/api/sessions/{session.id}/remind-unanswered")
    seen = await gm_client.get(f"/api/sessions/{session.id}")
    assert seen.json()["rsvp_nudged_at"] is not None


# ── A campaign with no Discord: email ────────────────────────────────────────


async def test_without_discord_it_is_an_email_to_the_reachable_unanswered(
    gm_client: AsyncClient, campaign: Campaign, gm_user: User, db: AsyncSession
):
    ana = await _user(db, "Ana", email="ana@example.test")
    bea = await _user(db, "Bea", email="bea@example.test")
    off = await _user(db, "Off", email="off@example.test")
    nomail = await _user(db, "Nomail")
    muted = await _user(db, "Muted", email="muted@example.test")
    said = await _user(db, "Said", email="said@example.test")
    for person in (ana, bea, off, nomail, muted, said):
        await _join(db, campaign, person)
    session = await _session(db, campaign, gm_user)
    await _answer(db, session, said, RsvpStatus.maybe)
    db.add(CampaignMute(user_id=muted.id, campaign_id=campaign.id))
    db.add(
        NotificationSetting(
            user_id=off.id, category="sessions", channel="email", enabled=False
        )
    )
    await db.flush()

    with patch(QUEUE, lambda _ids: None), patch(PUBLISH) as publish:
        resp = await gm_client.post(f"/api/sessions/{session.id}/remind-unanswered")

    assert resp.status_code == 200, resp.text
    assert resp.json()["via"] == "email"
    assert resp.json()["reminded"] == 2
    publish.assert_not_called()  # nothing goes to the bot
    rows = (
        (
            await db.execute(
                select(Notification).where(Notification.subject_id == session.id)
            )
        )
        .scalars()
        .all()
    )
    assert {r.user_id for r in rows} == {ana.id, bea.id}
    assert all(r.kind == "session_reminder" and r.in_bell is False for r in rows)


async def test_the_email_carries_the_answer_buttons_the_session_emails_do():
    """The kind it rides on is the one that is offered answer buttons."""
    from app.tasks.notifications import _ANSWERABLE_KINDS

    assert "session_reminder" in _ANSWERABLE_KINDS


# ── The automatic nudge ──────────────────────────────────────────────────────


async def _poll(published: list | None = None) -> list[dict]:
    with patch(PUBLISH) as publish:
        await _poll_rsvp_nudges_async()
    return [c.args[0] for c in publish.call_args_list]


async def test_a_campaign_defaults_to_forty_eight_hours(discord_table: dict):
    assert discord_table["campaign"].rsvp_nudge_minutes == 2880


async def test_the_automatic_nudge_goes_once_at_its_time(
    discord_table: dict, bot_can_nudge, same_task_session, db: AsyncSession
):
    session = discord_table["session"]
    session.confirmed_time = datetime.now(timezone.utc) + timedelta(minutes=2880)
    await db.flush()

    first = await _poll()
    second = await _poll()

    assert [e["event_type"] for e in first] == ["rsvp_nudge"]
    assert first[0]["session_id"] == str(session.id)
    assert second == []
    await db.refresh(session)
    assert session.rsvp_auto_nudged_for is not None
    assert session.rsvp_nudged_at is not None


async def test_it_is_not_sent_late_to_a_session_confirmed_after_its_time(
    discord_table: dict, bot_can_nudge, same_task_session, db: AsyncSession
):
    session = discord_table["session"]
    session.confirmed_time = datetime.now(timezone.utc) + timedelta(hours=20)
    await db.flush()
    assert await _poll() == []


async def test_it_is_not_sent_before_its_time(
    discord_table: dict, bot_can_nudge, same_task_session, db: AsyncSession
):
    session = discord_table["session"]
    session.confirmed_time = datetime.now(timezone.utc) + timedelta(days=5)
    await db.flush()
    assert await _poll() == []


async def test_it_is_not_sent_when_the_campaign_has_it_off(
    discord_table: dict, bot_can_nudge, same_task_session, db: AsyncSession
):
    campaign, session = discord_table["campaign"], discord_table["session"]
    campaign.rsvp_nudge_minutes = None
    session.confirmed_time = datetime.now(timezone.utc) + timedelta(minutes=2880)
    await db.flush()
    assert await _poll() == []


async def test_it_uses_the_campaigns_own_time(
    discord_table: dict, bot_can_nudge, same_task_session, db: AsyncSession
):
    campaign, session = discord_table["campaign"], discord_table["session"]
    campaign.rsvp_nudge_minutes = 600
    session.confirmed_time = datetime.now(timezone.utc) + timedelta(minutes=600)
    await db.flush()
    assert len(await _poll()) == 1


async def test_a_manual_nudge_inside_twelve_hours_counts_for_the_automatic_one(
    discord_table: dict, bot_can_nudge, same_task_session, db: AsyncSession
):
    session = discord_table["session"]
    session.confirmed_time = datetime.now(timezone.utc) + timedelta(minutes=2880)
    session.rsvp_nudged_at = datetime.now(timezone.utc) - timedelta(hours=1)
    await db.flush()
    assert await _poll() == []


async def test_the_poll_carries_on_past_a_session_already_nudged(
    discord_table: dict,
    bot_can_nudge,
    same_task_session,
    db: AsyncSession,
    gm_user: User,
):
    """#1115: a session already sent is passed over, and the next is sent."""
    campaign = discord_table["campaign"]
    soon = datetime.now(timezone.utc) + timedelta(minutes=2880)
    done = discord_table["session"]
    done.confirmed_time = soon
    done.rsvp_auto_nudged_for = soon
    other = await _session(db, campaign, gm_user)
    other.confirmed_time = soon
    await db.flush()

    sent = await _poll()

    assert [e["session_id"] for e in sent] == [str(other.id)]


async def test_a_session_moved_to_a_new_time_is_nudged_again(
    discord_table: dict, bot_can_nudge, same_task_session, db: AsyncSession
):
    session = discord_table["session"]
    old = datetime.now(timezone.utc) + timedelta(days=9)
    session.rsvp_auto_nudged_for = old
    session.confirmed_time = datetime.now(timezone.utc) + timedelta(minutes=2880)
    await db.flush()
    assert len(await _poll()) == 1


async def test_a_pencilled_in_or_cancelled_session_is_left_alone_by_the_poll(
    discord_table: dict, bot_can_nudge, same_task_session, db: AsyncSession
):
    session = discord_table["session"]
    session.confirmed_time = datetime.now(timezone.utc) + timedelta(minutes=2880)
    session.status = SessionStatus.cancelled
    await db.flush()
    assert await _poll() == []


async def test_an_archived_campaign_is_left_alone_by_the_poll(
    discord_table: dict, bot_can_nudge, same_task_session, db: AsyncSession
):
    campaign, session = discord_table["campaign"], discord_table["session"]
    campaign.is_archived = True
    session.confirmed_time = datetime.now(timezone.utc) + timedelta(minutes=2880)
    await db.flush()
    assert await _poll() == []


async def test_the_automatic_nudge_emails_a_campaign_without_discord(
    campaign: Campaign,
    gm_user: User,
    same_task_session,
    db: AsyncSession,
):
    ana = await _user(db, "Ana", email="ana@example.test")
    await _join(db, campaign, ana)
    session = await _session(db, campaign, gm_user)
    session.confirmed_time = datetime.now(timezone.utc) + timedelta(minutes=2880)
    await db.flush()

    with patch(QUEUE, lambda _ids: None):
        sent = await _poll()

    assert sent == []
    rows = (
        (
            await db.execute(
                select(Notification).where(Notification.subject_id == session.id)
            )
        )
        .scalars()
        .all()
    )
    assert [r.user_id for r in rows] == [ana.id]


# ── The campaign's setting ───────────────────────────────────────────────────


async def test_the_setting_is_read_changed_and_turned_off(
    gm_client: AsyncClient, campaign: Campaign
):
    seen = await gm_client.get(f"/api/campaigns/{campaign.id}")
    assert seen.json()["rsvp_nudge_minutes"] == 2880

    changed = await gm_client.patch(
        f"/api/campaigns/{campaign.id}", json={"rsvp_nudge_minutes": 1440}
    )
    assert changed.status_code == 200
    assert changed.json()["rsvp_nudge_minutes"] == 1440

    untouched = await gm_client.patch(
        f"/api/campaigns/{campaign.id}", json={"name": "Renamed"}
    )
    assert untouched.json()["rsvp_nudge_minutes"] == 1440

    off = await gm_client.patch(
        f"/api/campaigns/{campaign.id}", json={"rsvp_nudge_minutes": None}
    )
    assert off.json()["rsvp_nudge_minutes"] is None


async def test_the_setting_must_be_a_positive_number_of_minutes(
    gm_client: AsyncClient, campaign: Campaign
):
    resp = await gm_client.patch(
        f"/api/campaigns/{campaign.id}", json={"rsvp_nudge_minutes": 0}
    )
    assert resp.status_code == 422
