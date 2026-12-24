"""The weekly email digest (#11).

What is worth pinning: nobody gets one who did not ask (off by default), the
hour is the *reader's* Monday morning, a person is sent at most one a week, a
campaign that is archived, trashed or muted contributes nothing, an empty week
sends nothing, and no session content (summary, transcript) is ever in the body.
"""

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.notification import CampaignMute
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_attendance import RsvpStatus, SessionAttendance
from app.models.timeslot import TimeSlot
from app.models.user import User
from app.models.vote import Availability, Vote
from app.services import digest_service, settings_service
from app.tasks.celery_app import celery_app
from app.tasks import digest_tasks

SETTINGS = "/api/me/notification-settings"
#: A Monday, 08:30 UTC.
NOW = datetime(2026, 11, 9, 8, 30, tzinfo=timezone.utc)
SECRET_SUMMARY = "The duke was the traitor all along, and she dies in the vault."
SECRET_TRANSCRIPT = "GM: you open the door and the ghoul lunges"


def test_the_fixed_now_is_a_monday():
    assert NOW.weekday() == 0


async def _smtp(db: AsyncSession) -> None:
    await settings_service.set_setting(
        db,
        settings_service.KEY_SMTP,
        {
            "host": "smtp.test.example",
            "port": 587,
            "username": "",
            "password": "",
            "from_address": "noreply@test.example",
            "use_tls": False,
        },
    )
    await db.flush()


async def _user(
    db: AsyncSession, name="Dana", *, tz: str | None = "UTC", opted: bool = True
) -> User:
    user = User(
        oidc_sub=f"{name}-{uuid.uuid4()}",
        oidc_issuer="http://test-issuer",
        display_name=name,
        email=f"{name.lower()}@test.example",
        timezone=tz,
        digest_email_opt_in=opted,
    )
    db.add(user)
    await db.flush()
    return user


async def _campaign(db, owner, member, name="The Amberwake Accord", **fields):
    campaign = Campaign(name=name, game_system="D&D 5e", owner_id=owner.id, **fields)
    db.add(campaign)
    await db.flush()
    db.add(
        CampaignMember(campaign_id=campaign.id, user_id=owner.id, role=MemberRole.gm)
    )
    if member.id != owner.id:
        db.add(
            CampaignMember(
                campaign_id=campaign.id, user_id=member.id, role=MemberRole.player
            )
        )
    await db.flush()
    return campaign


async def _session(
    db,
    campaign,
    gm,
    *,
    days: float = 2,
    status=SessionStatus.confirmed,
    title="The Council",
    **fields,
) -> Session:
    session = Session(
        campaign_id=campaign.id,
        title=title,
        scheduling_mode=fields.pop("scheduling_mode", SchedulingMode.direct),
        status=status,
        confirmed_time=NOW + timedelta(days=days),
        created_by=gm.id,
        **fields,
    )
    db.add(session)
    await db.flush()
    return session


async def _queue(db) -> list[tuple]:
    """What was queued, as ``(to, subject, html, text)``; the fifth argument,
    the person's stop link, is checked on its own."""
    sent: list[tuple] = []

    def queue_one(*a):
        assert a[4].startswith("http") and "/email/stop?t=" in a[4]
        sent.append(a[:4])

    await digest_service.queue_due_digests(db, NOW, queue_one)
    return sent


# ── Opt-in and the settings row ───────────────────────────────────────────────


async def test_the_digest_is_off_by_default(db: AsyncSession):
    user = User(
        oidc_sub=f"x-{uuid.uuid4()}", oidc_issuer="i", display_name="X", email="x@y.z"
    )
    db.add(user)
    await db.flush()
    await db.refresh(user)
    assert user.digest_email_opt_in is False
    assert user.digest_sent_at is None


async def test_the_row_is_hidden_without_mail(
    db: AsyncSession, player_client: AsyncClient
):
    assert (await player_client.get(SETTINGS)).json()["digest"] is None
    await _smtp(db)
    assert (await player_client.get(SETTINGS)).json()["digest"] == {"email": False}


async def test_the_row_saves_and_cannot_be_turned_on_without_mail(
    db: AsyncSession, player_client: AsyncClient, player_user: User
):
    refused = await player_client.put(
        SETTINGS, json={"grid": {}, "digest": {"email": True}}
    )
    assert refused.status_code == 400

    await _smtp(db)
    ok = await player_client.put(SETTINGS, json={"grid": {}, "digest": {"email": True}})
    assert ok.status_code == 200
    assert ok.json()["digest"] == {"email": True}
    await db.refresh(player_user)
    assert player_user.digest_email_opt_in is True

    bad = await player_client.put(
        SETTINGS, json={"grid": {}, "digest": {"discord_dm": True}}
    )
    assert bad.status_code == 400


# ── Who is due ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("tz", "now", "due"),
    [
        ("UTC", datetime(2026, 11, 9, 8, 0, tzinfo=timezone.utc), True),
        ("UTC", datetime(2026, 11, 9, 8, 59, tzinfo=timezone.utc), True),
        ("UTC", datetime(2026, 11, 9, 9, 0, tzinfo=timezone.utc), True),
        # Still due late that evening: a missed hour isn't a missed week (#1641).
        ("UTC", datetime(2026, 11, 9, 23, 59, tzinfo=timezone.utc), True),
        ("UTC", datetime(2026, 11, 9, 7, 59, tzinfo=timezone.utc), False),
        # Their Monday 08:30 is 13:30 UTC (EST, UTC-5).
        ("America/New_York", datetime(2026, 11, 9, 13, 30, tzinfo=timezone.utc), True),
        ("America/New_York", datetime(2026, 11, 9, 8, 30, tzinfo=timezone.utc), False),
        # Sunday night in UTC is already Monday 08:30 in Sydney (UTC+11).
        ("Australia/Sydney", datetime(2026, 11, 8, 21, 30, tzinfo=timezone.utc), True),
        # Tuesday 08:30 is the wrong day.
        ("UTC", datetime(2026, 11, 10, 8, 30, tzinfo=timezone.utc), False),
        # No zone, or a nonsense one, is UTC.
        (None, datetime(2026, 11, 9, 8, 30, tzinfo=timezone.utc), True),
        ("Not/AZone", datetime(2026, 11, 9, 8, 30, tzinfo=timezone.utc), True),
    ],
)
def test_it_is_due_from_the_readers_monday_morning(tz, now, due):
    assert digest_service.is_due(User(timezone=tz, digest_sent_at=None), now) is due


@pytest.mark.parametrize("weekday", range(7))
def test_each_person_is_sent_on_the_day_they_picked(weekday):
    """2026-11-09 is a Monday, so Nov 9 + n is weekday n at 08:30."""
    user = User(timezone="UTC", digest_sent_at=None, digest_weekday=weekday)
    for other in range(7):
        day = datetime(2026, 11, 9 + other, 8, 30, tzinfo=timezone.utc)
        assert digest_service.is_due(user, day) is (other == weekday)


def test_the_chosen_day_is_the_readers_local_day():
    # Sunday 21:30 UTC is already Monday 08:30 in Sydney.
    instant = datetime(2026, 11, 8, 21, 30, tzinfo=timezone.utc)
    sydney = User(timezone="Australia/Sydney", digest_sent_at=None, digest_weekday=0)
    assert digest_service.is_due(sydney, instant) is True
    sydney.digest_weekday = 6
    assert digest_service.is_due(sydney, instant) is False
    # New York's Sunday 08:30 is 13:30 UTC on Sunday.
    ny = User(timezone="America/New_York", digest_sent_at=None, digest_weekday=6)
    assert digest_service.is_due(ny, datetime(2026, 11, 8, 13, 30, tzinfo=timezone.utc))
    assert not digest_service.is_due(
        ny, datetime(2026, 11, 8, 8, 30, tzinfo=timezone.utc)
    )


async def test_the_weekday_defaults_to_monday_and_saves(
    db: AsyncSession, player_client: AsyncClient, player_user: User
):
    await _smtp(db)
    body = (await player_client.get(SETTINGS)).json()
    assert body["digest_weekday"] == 0

    ok = await player_client.put(SETTINGS, json={"grid": {}, "digest_weekday": 4})
    assert ok.status_code == 200
    assert ok.json()["digest_weekday"] == 4
    await db.refresh(player_user)
    assert player_user.digest_weekday == 4
    # Absent leaves it alone.
    again = await player_client.put(SETTINGS, json={"grid": {}})
    assert again.json()["digest_weekday"] == 4


@pytest.mark.parametrize("bad", [-1, 7, 100, "mon"])
async def test_a_weekday_outside_0_to_6_is_refused(
    player_client: AsyncClient, player_user: User, bad
):
    resp = await player_client.put(SETTINGS, json={"grid": {}, "digest_weekday": bad})
    assert resp.status_code == 422
    assert "detail" in resp.json()


async def test_the_database_refuses_a_weekday_outside_0_to_6(db: AsyncSession):
    from sqlalchemy.exc import IntegrityError

    user = await _user(db)
    user.digest_weekday = 7
    with pytest.raises(IntegrityError):
        await db.flush()
    await db.rollback()


async def test_a_picked_day_selects_only_that_days_people(db: AsyncSession):
    gm = await _user(db, "Gm", opted=False)
    mon = await _user(db, "Mon")
    wed = await _user(db, "Wed")
    wed.digest_weekday = 2
    await db.flush()
    assert [u.id for u in await digest_service.due_users(db, NOW)] == [mon.id]
    wednesday = NOW + timedelta(days=2)
    assert [u.id for u in await digest_service.due_users(db, wednesday)] == [wed.id]
    assert gm.id not in [u.id for u in await digest_service.due_users(db, NOW)]


def test_nobody_is_sent_two_inside_six_days():
    user = User(timezone="UTC", digest_sent_at=NOW - timedelta(days=5, hours=23))
    assert digest_service.is_due(user, NOW) is False
    user.digest_sent_at = NOW - timedelta(days=6, minutes=1)
    assert digest_service.is_due(user, NOW) is True


async def test_only_the_opted_in_with_an_address_are_considered(db: AsyncSession):
    on = await _user(db, "On")
    await _user(db, "Off", opted=False)
    no_mail = await _user(db, "NoMail")
    no_mail.email = None
    system = await _user(db, "Ghost")
    system.is_system = True
    await db.flush()
    assert [u.id for u in await digest_service.due_users(db, NOW)] == [on.id]


# ── What goes in, and what is left out ────────────────────────────────────────


async def test_one_email_across_all_a_persons_campaigns(db: AsyncSession):
    gm = await _user(db, "Gm", opted=False)
    dana = await _user(db)
    first = await _campaign(db, gm, dana, "Amberwake")
    second = await _campaign(db, gm, dana, "Ironvale")
    await _session(db, first, gm, days=2, title="The Council")
    await _session(db, second, gm, days=4, title="The Siege")
    db.add(
        SessionAttendance(
            session_id=(await _session(db, second, gm, days=5, title="Late")).id,
            user_id=dana.id,
            rsvp_status=RsvpStatus.yes,
        )
    )
    await db.flush()

    sent = await _queue(db)
    assert len(sent) == 1
    to, subject, html_body, text_body = sent[0]
    assert to == "dana@test.example"
    assert subject == digest_service.SUBJECT
    for part in (html_body, text_body):
        assert "The Council" in part and "The Siege" in part
        assert "Amberwake" in part and "Ironvale" in part
    assert "you're in" in text_body
    assert "you haven't answered" in text_body
    assert digest_service.H_UPCOMING in html_body
    # Links to APP_URL pages, and the way out.
    assert "/sessions/" in text_body
    assert "/profile/notifications" in text_body
    assert "/profile/notifications" in html_body


async def test_times_are_in_the_readers_zone(db: AsyncSession):
    gm = await _user(db, "Gm", opted=False)
    dana = await _user(db, tz="America/New_York")
    campaign = await _campaign(db, gm, dana)
    session = await _session(db, campaign, gm, days=2)
    session.confirmed_time = datetime(2026, 11, 11, 1, 0, tzinfo=timezone.utc)
    await db.flush()
    content = await digest_service.collect(
        db, dana, datetime(2026, 11, 9, 13, 30, tzinfo=timezone.utc)
    )
    _, _, text_body = digest_service.build_digest_email(content, dana)
    assert "Tue 10 Nov, 8:00 PM EST" in text_body


async def test_played_and_waiting_sections(db: AsyncSession):
    gm = await _user(db, "Gm", opted=False)
    dana = await _user(db)
    campaign = await _campaign(db, gm, dana)
    played = await _session(
        db, campaign, gm, days=-3, status=SessionStatus.completed, title="The Heist"
    )
    old = await _session(
        db, campaign, gm, days=-9, status=SessionStatus.completed, title="Ancient"
    )
    voting = await _session(
        db,
        campaign,
        gm,
        status=SessionStatus.proposed,
        scheduling_mode=SchedulingMode.vote,
        title="Pick a night",
    )
    voted = await _session(
        db,
        campaign,
        gm,
        status=SessionStatus.proposed,
        scheduling_mode=SchedulingMode.vote,
        title="Already answered",
    )
    for session in (voting, voted):
        db.add(TimeSlot(session_id=session.id, proposed_time=NOW + timedelta(days=9)))
    await db.flush()
    slot = (
        await db.execute(
            TimeSlot.__table__.select().where(TimeSlot.session_id == voted.id)
        )
    ).first()
    db.add(Vote(time_slot_id=slot.id, user_id=dana.id, availability=Availability.yes))
    await db.flush()

    content = await digest_service.collect(db, dana, NOW)
    assert [s.session_id for s in content.played] == [played.id]
    assert old.id not in [s.session_id for s in content.played]
    assert [s.session_id for s in content.awaiting_vote] == [voting.id]


async def test_archived_trashed_and_muted_campaigns_are_skipped(db: AsyncSession):
    gm = await _user(db, "Gm", opted=False)
    dana = await _user(db)
    archived = await _campaign(db, gm, dana, "Archived", is_archived=True)
    trashed = await _campaign(db, gm, dana, "Trashed", deleted_at=NOW)
    muted = await _campaign(db, gm, dana, "Muted")
    live = await _campaign(db, gm, dana, "Live")
    for campaign in (archived, trashed, muted, live):
        await _session(db, campaign, gm, title=f"S-{campaign.name}")
    db.add(CampaignMute(user_id=dana.id, campaign_id=muted.id))
    await db.flush()

    content = await digest_service.collect(db, dana, NOW)
    assert [s.campaign_name for s in content.upcoming] == ["Live"]


async def test_somebody_elses_campaign_is_not_in_it(db: AsyncSession):
    gm = await _user(db, "Gm", opted=False)
    dana = await _user(db)
    other = await _user(db, "Other", opted=False)
    await _campaign(db, gm, other, "Not Yours")
    await _session(db, (await _campaign(db, gm, gm, "Solo")), gm)
    assert (await digest_service.collect(db, dana, NOW)).is_empty()


async def test_an_empty_week_sends_nothing_and_stamps_nothing(db: AsyncSession):
    gm = await _user(db, "Gm", opted=False)
    dana = await _user(db)
    await _campaign(db, gm, dana)
    assert await _queue(db) == []
    await db.refresh(dana)
    assert dana.digest_sent_at is None


async def test_no_summary_or_transcript_is_ever_in_the_body(db: AsyncSession):
    gm = await _user(db, "Gm", opted=False)
    dana = await _user(db)
    campaign = await _campaign(db, gm, dana)
    await _session(
        db,
        campaign,
        gm,
        days=-1,
        status=SessionStatus.completed,
        title="The Vault",
        summary=SECRET_SUMMARY,
        transcript=SECRET_TRANSCRIPT,
        description="A secret description",
    )
    await _session(
        db, campaign, gm, days=3, summary=SECRET_SUMMARY, transcript=SECRET_TRANSCRIPT
    )
    sent = await _queue(db)
    assert len(sent) == 1
    for body in sent[0][2:]:
        assert "The Vault" in body
        assert "traitor" not in body
        assert "ghoul" not in body
        assert "secret description" not in body


async def test_titles_are_escaped_in_the_html(db: AsyncSession):
    gm = await _user(db, "Gm", opted=False)
    dana = await _user(db)
    campaign = await _campaign(db, gm, dana, "<b>Camp</b>")
    await _session(db, campaign, gm, title="<script>alert(1)</script>")
    _, html_body, _ = (await _queue(db))[0][1:]
    assert "<script>" not in html_body
    assert "&lt;script&gt;" in html_body


# ── Idempotence ───────────────────────────────────────────────────────────────


async def test_stamped_in_the_same_pass_so_a_second_poll_sends_nothing(
    db: AsyncSession,
):
    gm = await _user(db, "Gm", opted=False)
    dana = await _user(db)
    campaign = await _campaign(db, gm, dana)
    await _session(db, campaign, gm)
    assert len(await _queue(db)) == 1
    await db.refresh(dana)
    assert dana.digest_sent_at == NOW
    assert await _queue(db) == []
    # Still nothing at 08:50, still nothing the next day.
    again = []
    await digest_service.queue_due_digests(
        db, NOW + timedelta(minutes=20), lambda *a: again.append(a)
    )
    assert again == []


async def test_a_failed_enqueue_leaves_the_person_unstamped(db: AsyncSession):
    gm = await _user(db, "Gm", opted=False)
    dana = await _user(db)
    campaign = await _campaign(db, gm, dana)
    await _session(db, campaign, gm)

    def boom(*_args):
        raise RuntimeError("broker down")

    assert await digest_service.queue_due_digests(db, NOW, boom) == 0
    await db.refresh(dana)
    assert dana.digest_sent_at is None


async def test_the_poll_does_nothing_without_mail(db: AsyncSession, same_task_session):
    gm = await _user(db, "Gm", opted=False)
    dana = await _user(db)
    campaign = await _campaign(db, gm, dana)
    await _session(db, campaign, gm)
    with patch.object(digest_tasks.send_weekly_digest, "delay") as delay:
        assert await digest_tasks._poll_weekly_digests_async(NOW) == 0
        delay.assert_not_called()

        await _smtp(db)
        assert await digest_tasks._poll_weekly_digests_async(NOW) == 1
        delay.assert_called_once()


# ── Beat and transport ────────────────────────────────────────────────────────


def test_the_beat_entry_exists_and_runs_hourly():
    entry = celery_app.conf.beat_schedule["poll-weekly-digests"]
    assert entry["task"] == "app.tasks.digest_tasks.poll_weekly_digests"
    assert entry["schedule"] == 3600.0
    assert entry["task"] in celery_app.tasks


def test_the_message_has_a_text_part_and_an_html_part():
    from email import message_from_string

    from app.notifications.email import EmailNotificationBackend
    from app.services.settings_service import SmtpConfig

    captured = {}

    def deliver(cfg, to_addr, msg, **_kw):
        captured["msg"] = message_from_string(msg.as_string())

    cfg = SmtpConfig(
        host="h", port=25, username="", password="", from_address="a@b.c", use_tls=False
    )
    backend = EmailNotificationBackend()
    with (
        patch.object(backend, "_load_config", return_value=cfg),
        patch.object(EmailNotificationBackend, "_deliver", staticmethod(deliver)),
    ):
        backend.send_digest(
            to_address="d@e.f", subject="S", html_body="<p>h</p>", text_body="t"
        )
    kinds = [p.get_content_type() for p in captured["msg"].get_payload()]
    assert kinds == ["text/plain", "text/html"]


# ── Stopping from the email (RFC 8058) ────────────────────────────────────────


async def test_the_footer_carries_a_signed_stop_link(db: AsyncSession):
    from app.services import email_tokens

    dana = await _user(db)
    content = digest_service.DigestContent(
        played=[digest_service.DigestSession(uuid.uuid4(), "C", "A title")]
    )
    _, html_body, text_body = digest_service.build_digest_email(content, dana)
    assert "Stop these emails" in html_body
    assert "Stop these emails" in text_body
    url = digest_service.stop_url_for(dana)
    assert url in text_body
    token = url.split("t=", 1)[1]
    assert email_tokens.read_stop_token(token) == (dana.id, email_tokens.DIGEST_WHAT)


def test_the_sent_message_has_the_one_click_headers():
    from email import message_from_string

    from app.notifications.email import EmailNotificationBackend
    from app.services.settings_service import SmtpConfig

    captured = {}

    def deliver(cfg, to_addr, msg, **_kw):
        captured["msg"] = message_from_string(msg.as_string())

    cfg = SmtpConfig(
        host="h", port=25, username="", password="", from_address="a@b.c", use_tls=False
    )
    backend = EmailNotificationBackend()
    with (
        patch.object(backend, "_load_config", return_value=cfg),
        patch.object(EmailNotificationBackend, "_deliver", staticmethod(deliver)),
    ):
        backend.send_digest(
            to_address="d@e.f",
            subject="S",
            html_body="<p>h</p>",
            text_body="t",
            stop_url="https://qb.example/email/stop?t=abc.def",
        )
    msg = captured["msg"]
    assert msg["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert msg["List-Unsubscribe"].startswith(
        "<https://qb.example/api/email/stop/one-click?t=abc.def>"
    )


async def test_the_one_click_post_turns_the_digest_off_without_a_session(
    anon_client: AsyncClient, db: AsyncSession, player_user: User
):
    from app.services import email_tokens

    player_user.digest_email_opt_in = True
    await db.commit()
    token = email_tokens.make_stop_token(player_user.id, email_tokens.DIGEST_WHAT)

    for _ in range(2):  # the second is the idempotent one
        resp = await anon_client.post(
            "/api/email/stop/one-click",
            params={"t": token},
            content="List-Unsubscribe=One-Click",
            headers={"content-type": "application/x-www-form-urlencoded"},
        )
        assert resp.status_code == 200
        assert "digest" in resp.json()["what"]
        await db.refresh(player_user)
        assert player_user.digest_email_opt_in is False


async def test_the_stop_page_describes_without_acting_and_undo_restores(
    anon_client: AsyncClient, db: AsyncSession, player_user: User
):
    from app.services import email_tokens

    player_user.digest_email_opt_in = True
    await db.commit()
    token = email_tokens.make_stop_token(player_user.id, email_tokens.DIGEST_WHAT)
    described = await anon_client.get("/api/email/stop", params={"t": token})
    assert described.status_code == 200
    await db.refresh(player_user)
    assert player_user.digest_email_opt_in is True

    await anon_client.post("/api/email/stop", json={"t": token})
    await db.refresh(player_user)
    assert player_user.digest_email_opt_in is False
    await anon_client.post("/api/email/stop/undo", json={"t": token})
    await db.refresh(player_user)
    assert player_user.digest_email_opt_in is True


async def test_tampered_wrong_kind_and_foreign_tokens_stop_nothing(
    anon_client: AsyncClient, db: AsyncSession, player_user: User
):
    from app.services import email_tokens

    other = await _user(db, "Other")
    player_user.digest_email_opt_in = True
    await db.commit()
    good = email_tokens.make_stop_token(player_user.id, email_tokens.DIGEST_WHAT)
    body, _, sig = good.partition(".")
    for bad in (
        "garbage",
        f"{body}.{sig[:-2]}xx",
        email_tokens.make_answer_token(player_user.id, uuid.uuid4()),
    ):
        resp = await anon_client.post("/api/email/stop", json={"t": bad})
        assert resp.status_code == 404
        assert "detail" in resp.json()
    # Another person's token changes only that person.
    other.digest_email_opt_in = True
    await db.commit()
    token = email_tokens.make_stop_token(other.id, email_tokens.DIGEST_WHAT)
    assert (
        await anon_client.post("/api/email/stop", json={"t": token})
    ).status_code == 200
    await db.refresh(player_user)
    await db.refresh(other)
    assert player_user.digest_email_opt_in is True
    assert other.digest_email_opt_in is False


async def test_one_person_whose_digest_fails_does_not_stop_the_rest(
    db: AsyncSession, monkeypatch
):
    """The loop used to end at the first digest that could not be read (#1641)."""
    people = [await _user(db, name) for name in ("Ana", "Bo", "Cass")]
    campaign = await _campaign(db, people[0], people[1])
    db.add(
        CampaignMember(
            campaign_id=campaign.id, user_id=people[2].id, role=MemberRole.player
        )
    )
    await _session(db, campaign, people[0])
    broken = (await digest_service.due_users(db, NOW))[0]
    real = digest_service.collect

    async def collect(session, user, now):
        if user.id == broken.id:
            # A failed query, which also ends the transaction unless contained.
            await session.execute(text("SELECT 1/0"))
        return await real(session, user, now)

    monkeypatch.setattr(digest_service, "collect", collect)
    broken_id, broken_email = broken.id, broken.email
    others = {p.email for p in people if p.id != broken_id}

    assert {to for to, *_ in await _queue(db)} == others
    await db.refresh(broken)
    assert broken.digest_sent_at is None
    assert broken_email not in others
