"""Tests for per-member iCalendar (iTIP) invite emails on session
confirm / reschedule / cancel (issue #189).

Mirrors the pattern in test_recap_email.py: these Celery tasks open their own
DB session outside the per-test transactional ``db`` fixture, so rows are
seeded/cleaned up via a throwaway NullPool session pointed at the same test
database, and smtplib.SMTP is patched to capture raw outgoing messages instead
of sending them.
"""

import asyncio
import re
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from email import message_from_string
from email.message import Message
from unittest.mock import patch

from sqlalchemy import delete as sa_delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import settings
from app.models.app_setting import AppSetting
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.user import User
from app.services import settings_service
from app.tasks.announcement_tasks import (
    send_session_cancelled,
    send_session_confirmed,
    withdraw_calendar_invites,
)


def _nullpool_sessionmaker():
    """Fresh throwaway engine per call — avoids the pooled app engine's
    cross-event-loop asyncpg errors (see test_recap_email.py)."""
    engine = create_async_engine(settings.database_url, echo=False, poolclass=NullPool)
    return engine, async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False
    )


@asynccontextmanager
async def _pg_session():
    engine, factory = _nullpool_sessionmaker()
    try:
        async with factory() as session:
            yield session
    finally:
        await engine.dispose()


class _FakeSMTP:
    """Captures the raw RFC 822 message instead of sending it."""

    sent: list[str] = []

    def __init__(self, host, port, timeout=None):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def ehlo(self):
        pass

    def starttls(self, context=None):
        pass

    def login(self, username, password):
        pass

    def sendmail(self, from_address, to_email, message):
        type(self).sent.append(message)


SMTP_CONFIG = {
    "host": "smtp.test.example",
    "port": 587,
    "username": "",
    "password": "",
    "from_address": "organizer@test.example",
    "use_tls": False,
}


async def _seed(
    *,
    confirmed_time: datetime | None = None,
    campaign_name: str | None = None,
    session_title: str = "Test Session",
) -> dict:
    """A campaign with three members:

    - opted-in-with-email — should receive invites
    - opted-out (has email, calendar_invite_opt_in=False) — should not
    - no-email (calendar_invite_opt_in=True, email=None) — should not
    """
    suffix = uuid.uuid4()
    async with _pg_session() as db:
        opted_in = User(
            oidc_sub=f"opted-in-{suffix}",
            oidc_issuer="http://test-issuer",
            display_name="Opted In",
            email=f"opted-in-{suffix}@test.example",
            calendar_invite_opt_in=True,
        )
        opted_out = User(
            oidc_sub=f"opted-out-{suffix}",
            oidc_issuer="http://test-issuer",
            display_name="Opted Out",
            email=f"opted-out-{suffix}@test.example",
            calendar_invite_opt_in=False,
        )
        no_email = User(
            oidc_sub=f"no-email-{suffix}",
            oidc_issuer="http://test-issuer",
            display_name="No Email",
            email=None,
            calendar_invite_opt_in=True,
        )
        db.add_all([opted_in, opted_out, no_email])
        await db.flush()

        campaign = Campaign(
            name=campaign_name or f"Camp {suffix}", owner_id=opted_in.id
        )
        db.add(campaign)
        await db.flush()

        for user in (opted_in, opted_out, no_email):
            db.add(
                CampaignMember(
                    campaign_id=campaign.id, user_id=user.id, role=MemberRole.player
                )
            )
        await db.flush()

        when = confirmed_time or (datetime.now(timezone.utc) + timedelta(days=3))
        session = Session(
            campaign_id=campaign.id,
            title=session_title,
            scheduling_mode=SchedulingMode.direct,
            status=SessionStatus.confirmed,
            confirmed_time=when,
            created_by=opted_in.id,
        )
        db.add(session)
        await db.flush()

        await settings_service.set_setting(db, settings_service.KEY_SMTP, SMTP_CONFIG)
        await db.commit()

        return {
            "session_id": session.id,
            "campaign_id": campaign.id,
            "campaign_name": campaign.name,
            "opted_in_email": opted_in.email,
            "opted_out_email": opted_out.email,
            "user_ids": [opted_in.id, opted_out.id, no_email.id],
        }


async def _bump_confirmed_time(
    session_id, new_time: datetime, new_updated_at: datetime
):
    """Simulate a reschedule: move confirmed_time and bump updated_at to a
    deterministically later value (rather than relying on wall-clock drift
    between two test calls within the same second)."""
    async with _pg_session() as db:
        session = await db.get(Session, session_id)
        session.confirmed_time = new_time
        session.updated_at = new_updated_at
        await db.commit()


async def _clear_smtp_config():
    async with _pg_session() as db:
        await db.execute(
            sa_delete(AppSetting).where(AppSetting.key == settings_service.KEY_SMTP)
        )
        await db.commit()


async def _cleanup(seed: dict):
    async with _pg_session() as db:
        await db.execute(sa_delete(Session).where(Session.id == seed["session_id"]))
        await db.execute(sa_delete(Campaign).where(Campaign.id == seed["campaign_id"]))
        await db.execute(sa_delete(User).where(User.id.in_(seed["user_ids"])))
        await db.execute(
            sa_delete(AppSetting).where(AppSetting.key == settings_service.KEY_SMTP)
        )
        await db.commit()


async def _run_confirmed(
    session_id, campaign_name: str, confirmed_time: datetime
) -> list[str]:
    _FakeSMTP.sent = []
    engine, factory = _nullpool_sessionmaker()
    try:
        with patch("smtplib.SMTP", _FakeSMTP), patch(
            "app.database.AsyncSessionLocal", factory
        ):
            await asyncio.to_thread(
                send_session_confirmed.run,
                session_id=str(session_id),
                campaign_name=campaign_name,
                session_title="Test Session",
                confirmed_time_iso=confirmed_time.astimezone(timezone.utc).isoformat(),
                webhook_url="",
                guild_id="",
                notification_channel_id="",
                campaign_id="",
                bot_url="",
                bot_key="",
            )
    finally:
        await engine.dispose()
    return list(_FakeSMTP.sent)


async def _run_cancelled(
    session_id, campaign_id, campaign_name: str, reason: str = ""
) -> list[str]:
    _FakeSMTP.sent = []
    engine, factory = _nullpool_sessionmaker()
    try:
        with patch("smtplib.SMTP", _FakeSMTP), patch(
            "app.database.AsyncSessionLocal", factory
        ):
            await asyncio.to_thread(
                send_session_cancelled.run,
                session_id=str(session_id),
                campaign_id=str(campaign_id),
                campaign_name=campaign_name,
                session_title="Test Session",
                guild_id="",
                notification_channel_id="",
                bot_url="",
                bot_key="",
                reason=reason,
            )
    finally:
        await engine.dispose()
    return list(_FakeSMTP.sent)


def _calendar_messages(raws: list[str]) -> list[Message]:
    """Parse raw RFC 822 messages, keeping only those with a text/calendar part
    (i.e. calendar invites — excludes the plain-HTML single-address
    confirmation email that EmailNotificationBackend.send_confirmation also
    sends via the same SMTP config)."""
    out = []
    for raw in raws:
        msg = message_from_string(raw)
        if any(part.get_content_type() == "text/calendar" for part in msg.walk()):
            out.append(msg)
    return out


def _calendar_part(msg: Message) -> Message:
    for part in msg.walk():
        if part.get_content_type() == "text/calendar":
            return part
    raise AssertionError("no text/calendar part in message")


def _calendar_body(msg: Message) -> str:
    return _calendar_part(msg).get_payload(decode=True).decode("utf-8")


def _html_body(msg: Message) -> str:
    for part in msg.walk():
        if part.get_content_type() == "text/html":
            return part.get_payload(decode=True).decode("utf-8")
    raise AssertionError("no text/html part in message")


def _sequence(body: str) -> int:
    match = re.search(r"SEQUENCE:(\d+)", body)
    assert match, "no SEQUENCE line in ICS body"
    return int(match.group(1))


def _has_ics_attachment(msg: Message) -> bool:
    for part in msg.walk():
        if part.get_content_type() == "application/ics":
            disposition = part.get("Content-Disposition", "")
            return "attachment" in disposition and "invite.ics" in disposition
    return False


# ── Confirm ──────────────────────────────────────────────────────────────────


async def test_confirm_emails_only_opted_in_members_with_email(engine):
    seed = await _seed()
    try:
        when = datetime.now(timezone.utc) + timedelta(days=3)
        raws = await _run_confirmed(seed["session_id"], seed["campaign_name"], when)
        invites = _calendar_messages(raws)

        assert len(invites) == 1
        msg = invites[0]
        assert msg["To"] == seed["opted_in_email"]
        assert not any(m["To"] == seed["opted_out_email"] for m in invites)

        body = _calendar_body(msg)
        assert "METHOD:REQUEST" in body
        assert f"UID:{seed['session_id']}@questboard" in body
        assert "STATUS:CONFIRMED" in body
        assert (
            f"ATTENDEE;ROLE=REQ-PARTICIPANT;RSVP=FALSE:mailto:{seed['opted_in_email']}"
            in body
        )
        assert "ORGANIZER;CN=Wayside Table:mailto:organizer@test.example" in body
        # The number, not the title, is what SUMMARY carries now (D86); the
        # title moved into DESCRIPTION.
        assert "SUMMARY:Session " in body
        assert "Test Session" in body  # the title, in DESCRIPTION
        assert "URL:" in body

        calendar_part = _calendar_part(msg)
        assert calendar_part.get_param("method") == "REQUEST"
        assert _has_ics_attachment(msg)
    finally:
        await _cleanup(seed)


async def test_invite_html_body_escapes_campaign_name_and_title(engine):
    # Campaign name / session title are GM-controlled free text and must be
    # HTML-escaped in the invite email body (no stored XSS).
    seed = await _seed(
        campaign_name="Camp <script>alert(1)</script>",
        session_title="Title <img src=x onerror=alert(2)>",
    )
    try:
        when = datetime.now(timezone.utc) + timedelta(days=3)
        raws = await _run_confirmed(seed["session_id"], seed["campaign_name"], when)
        html_body = _html_body(_calendar_messages(raws)[0])

        assert "<script>" not in html_body
        assert "<img src=x" not in html_body
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_body
        assert "&lt;img src=x onerror=alert(2)&gt;" in html_body
    finally:
        await _cleanup(seed)


# ── Reschedule ───────────────────────────────────────────────────────────────


async def test_reschedule_resends_request_with_higher_sequence(engine):
    seed = await _seed()
    try:
        first_time = datetime.now(timezone.utc) + timedelta(days=3)
        first_raws = await _run_confirmed(
            seed["session_id"], seed["campaign_name"], first_time
        )
        first_invite = _calendar_messages(first_raws)[0]
        first_sequence = _sequence(_calendar_body(first_invite))

        # Simulate a reschedule: move confirmed_time forward and bump
        # updated_at to a deterministically later value (session_service's
        # reschedule path re-invokes send_session_confirmed after doing the
        # same underlying DB update — see app/services/session_service.py
        # update_session()'s reschedule_time branch).
        new_time = first_time + timedelta(days=1)
        new_updated_at = datetime.now(timezone.utc) + timedelta(hours=2)
        await _bump_confirmed_time(seed["session_id"], new_time, new_updated_at)

        second_raws = await _run_confirmed(
            seed["session_id"], seed["campaign_name"], new_time
        )
        second_invite = _calendar_messages(second_raws)[0]
        second_body = _calendar_body(second_invite)
        second_sequence = _sequence(second_body)

        assert second_sequence > first_sequence
        assert "METHOD:REQUEST" in second_body
        # Same UID across the reschedule so calendar clients update in place.
        assert f"UID:{seed['session_id']}@questboard" in second_body
    finally:
        await _cleanup(seed)


# ── Cancel ───────────────────────────────────────────────────────────────────


async def test_cancel_sends_method_cancel(engine):
    seed = await _seed()
    try:
        raws = await _run_cancelled(
            seed["session_id"], seed["campaign_id"], seed["campaign_name"]
        )
        invites = _calendar_messages(raws)

        assert len(invites) == 1
        msg = invites[0]
        assert msg["To"] == seed["opted_in_email"]

        body = _calendar_body(msg)
        assert "METHOD:CANCEL" in body
        assert "STATUS:CANCELLED" in body
        assert f"UID:{seed['session_id']}@questboard" in body

        calendar_part = _calendar_part(msg)
        assert calendar_part.get_param("method") == "CANCEL"
        # No reason given, so no "Why" line (D101).
        assert "Why:" not in _html_body(msg)
    finally:
        await _cleanup(seed)


async def _run_withdrawn(session_id, was: datetime, until: datetime) -> list[str]:
    _FakeSMTP.sent = []
    engine, factory = _nullpool_sessionmaker()
    try:
        with patch("smtplib.SMTP", _FakeSMTP), patch(
            "app.database.AsyncSessionLocal", factory
        ):
            await asyncio.to_thread(
                withdraw_calendar_invites.run,
                str(session_id),
                was.isoformat(),
                until.isoformat(),
            )
    finally:
        await engine.dispose()
    return list(_FakeSMTP.sent)


async def test_back_to_a_vote_takes_the_old_time_off_calendars(engine):
    """The session has no time by then, so the old one comes with the task (#1635)."""
    was = datetime(2031, 3, 4, 19, 0, tzinfo=timezone.utc)
    seed = await _seed(confirmed_time=was)
    try:
        async with _pg_session() as db:
            session = await db.get(Session, seed["session_id"])
            session.confirmed_time = None
            session.status = SessionStatus.proposed
            await db.commit()

        raws = await _run_withdrawn(seed["session_id"], was, was + timedelta(hours=2))

        (msg,) = _calendar_messages(raws)
        assert msg["To"] == seed["opted_in_email"]
        body = _calendar_body(msg)
        assert "METHOD:CANCEL" in body
        assert f"UID:{seed['session_id']}@questboard" in body
        assert "20310304T190000" in body
        assert "20310304T210000" in body
        # Not canceled: a new time is being chosen.
        assert "Back to a vote" in _html_body(msg)
        assert "canceled" not in _html_body(msg)

        async with _pg_session() as db:
            session = await db.get(Session, seed["session_id"])
            assert session.confirmed_time is None
    finally:
        await _cleanup(seed)


async def test_a_session_confirmed_again_first_keeps_its_new_invite(engine):
    seed = await _seed()
    try:
        was = datetime(2031, 3, 4, 19, 0, tzinfo=timezone.utc)
        raws = await _run_withdrawn(seed["session_id"], was, was + timedelta(hours=2))
        assert raws == []
    finally:
        await _cleanup(seed)


async def test_cancel_email_says_why_escaped(engine):
    """The GM's reason goes to the people told (D101) — free text, so escaped."""
    seed = await _seed()
    try:
        raws = await _run_cancelled(
            seed["session_id"],
            seed["campaign_id"],
            seed["campaign_name"],
            reason="Three of us are out & I have <no> voice",
        )
        msg = _calendar_messages(raws)[0]
        html_body = _html_body(msg)

        assert (
            "<strong>Why:</strong> Three of us are out &amp; I have &lt;no&gt; voice"
            in html_body
        )
        # And at the top of the .ics DESCRIPTION too (lane 10, #736) — not
        # only the email body.
        ics_body = _calendar_body(msg)
        assert "Canceled: Three of us are out" in ics_body
    finally:
        await _cleanup(seed)


# ── SMTP unconfigured ──────────────────────────────────────────────────────


async def test_smtp_unconfigured_is_silent_noop(engine):
    seed = await _seed()
    try:
        await _clear_smtp_config()

        when = datetime.now(timezone.utc) + timedelta(days=3)
        # Must not raise even though SMTP is unconfigured and no notification
        # channel (webhook/bot) is set either.
        raws = await _run_confirmed(seed["session_id"], seed["campaign_name"], when)
        assert _calendar_messages(raws) == []

        cancel_raws = await _run_cancelled(
            seed["session_id"], seed["campaign_id"], seed["campaign_name"]
        )
        assert _calendar_messages(cancel_raws) == []
    finally:
        await _cleanup(seed)
