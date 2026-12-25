"""Tests for recap email escaping and /ask error hygiene."""

import asyncio
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from email import message_from_string
from email.header import decode_header
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy import delete as sa_delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import settings
from app.models.campaign import Campaign, CampaignMember, MemberRole
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_attendance import SessionAttendance
from app.models.user import User
from app.services import settings_service
from app.notifications.email import email_backend
from app.tasks.announcement_tasks import _send_calendar_invites, send_recap_email


def _nullpool_sessionmaker():
    """send_recap_email uses the pooled app engine, which is bound to whichever
    event loop first used it.  The task runs in its own loop, so give it a
    NullPool factory (what task_session does) to avoid cross-loop connections."""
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


async def _seed_recap(
    title: str,
    summary: str,
    campaign_name: str,
    *,
    is_archived: bool = False,
    in_the_trash: bool = False,
):
    suffix = uuid.uuid4()
    async with _pg_session() as db:
        user = User(
            oidc_sub=f"recap-{suffix}",
            oidc_issuer="http://test-issuer",
            display_name="Recap Player",
            email=f"recap-{suffix}@test.example",
            recap_email_opt_in=True,
        )
        db.add(user)
        await db.flush()
        campaign = Campaign(
            name=campaign_name,
            owner_id=user.id,
            recap_email_enabled=True,
            is_archived=is_archived,
            deleted_at=datetime.now(timezone.utc) if in_the_trash else None,
        )
        db.add(campaign)
        await db.flush()
        db.add(
            CampaignMember(campaign_id=campaign.id, user_id=user.id, role=MemberRole.gm)
        )
        session = Session(
            campaign_id=campaign.id,
            title=title,
            scheduling_mode=SchedulingMode.direct,
            status=SessionStatus.completed,
            created_by=user.id,
            summary=summary,
        )
        db.add(session)
        await db.flush()
        db.add(
            SessionAttendance(
                session_id=session.id,
                user_id=user.id,
                attended=True,
            )
        )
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
        await db.commit()
        return session.id, campaign.id, user.id


async def _cleanup(session_id, campaign_id, user_id):
    from app.models.app_setting import AppSetting

    async with _pg_session() as db:
        await db.execute(sa_delete(Session).where(Session.id == session_id))
        await db.execute(sa_delete(Campaign).where(Campaign.id == campaign_id))
        await db.execute(sa_delete(User).where(User.id == user_id))
        await db.execute(
            sa_delete(AppSetting).where(AppSetting.key == settings_service.KEY_SMTP)
        )
        await db.commit()


async def _attempt_recap(session_id) -> list[str]:
    """Run the task and return whatever it actually sent (possibly nothing)."""
    _FakeSMTP.sent = []
    engine, factory = _nullpool_sessionmaker()
    try:
        with patch("smtplib.SMTP", _FakeSMTP), patch(
            "app.database.AsyncSessionLocal", factory
        ):
            await asyncio.to_thread(send_recap_email.run, str(session_id))
    finally:
        await engine.dispose()
    return list(_FakeSMTP.sent)


async def _run_recap(session_id) -> str:
    sent = await _attempt_recap(session_id)
    assert len(sent) == 1
    return sent[0]


def _html_body(raw: str) -> str:
    """Return the decoded text/html part (the footer's '·' forces base64)."""
    msg = message_from_string(raw)
    for part in msg.walk():
        if part.get_content_type() == "text/html":
            return part.get_payload(decode=True).decode("utf-8")
    raise AssertionError("no text/html part in recap email")


async def test_recap_email_escapes_gm_and_llm_controlled_html(engine):
    session_id, campaign_id, user_id = await _seed_recap(
        title="<script>alert(1)</script>",
        summary="Line one <b>bold</b>\nLine two",
        campaign_name="Camp & Co",
    )
    try:
        body = _html_body(await _run_recap(session_id))
    finally:
        await _cleanup(session_id, campaign_id, user_id)

    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in body
    assert "<script>" not in body
    assert "&lt;b&gt;bold&lt;/b&gt;" in body
    assert "<b>bold</b>" not in body
    assert "Camp &amp; Co" in body
    # Newlines in the summary still become <br> after escaping.
    assert "Line one &lt;b&gt;bold&lt;/b&gt;<br>Line two" in body


async def test_recap_email_subject_cannot_inject_headers(engine):
    session_id, campaign_id, user_id = await _seed_recap(
        title="Recap\r\nBcc: evil@attacker.example",
        summary="No summary.",
        campaign_name="Header Campaign",
    )
    try:
        raw = await _run_recap(session_id)
    finally:
        await _cleanup(session_id, campaign_id, user_id)

    msg = message_from_string(raw)
    assert msg.get("Bcc") is None
    subject = "".join(
        part.decode(charset or "utf-8") if isinstance(part, bytes) else part
        for part, charset in decode_header(msg["Subject"])
    )
    assert "\n" not in subject and "\r" not in subject
    assert "Bcc: evil@attacker.example" in subject  # neutralised into the subject text


# ── A campaign in the trash sends nothing (#1600) ────────────────────────────


@pytest.mark.parametrize("in_the_trash", [False, True])
async def test_no_recap_or_calendar_invite_from_a_campaign_in_the_trash(
    engine, in_the_trash
):
    """#1600: a deleted campaign stops emailing its table."""
    ids = await _seed_recap(
        title="Session 14",
        summary="They turned back.",
        campaign_name="Binned",
        in_the_trash=in_the_trash,
    )
    session_id, _, user_id = ids
    try:
        async with _pg_session() as db:
            (await db.get(User, user_id)).calendar_invite_opt_in = True
            (await db.get(Session, session_id)).confirmed_time = datetime.now(
                timezone.utc
            ) + timedelta(days=3)
            await db.commit()
        recaps = await _attempt_recap(session_id)
        with patch.object(email_backend, "send_calendar_invite") as invite:
            await asyncio.to_thread(_send_calendar_invites, str(session_id), "REQUEST")
    finally:
        await _cleanup(*ids)

    expected = 0 if in_the_trash else 1
    assert len(recaps) == expected
    assert invite.call_count == expected


# ── An archived campaign sends no recap (#479) ─────────────────────────────────


async def test_no_recap_email_is_sent_for_an_archived_campaign(engine):
    """The recap fires off the back of the audio pipeline, with nobody in the
    loop, so it is one of the five unprompted notifications archiving stops.

    The live seed first is the control: it is the same fixture with one boolean
    flipped, so a harness broken in any other way fails here rather than passing
    the archived assertion for the wrong reason.
    """
    live = await _seed_recap(
        title="Session 12",
        summary="They crossed the river.",
        campaign_name="Still Playing",
    )
    try:
        assert len(await _attempt_recap(live[0])) == 1
    finally:
        await _cleanup(*live)

    archived = await _seed_recap(
        title="Session 13",
        summary="They crossed the river again.",
        campaign_name="Finished",
        is_archived=True,
    )
    try:
        assert await _attempt_recap(archived[0]) == []
    finally:
        await _cleanup(*archived)


# ── The recap reads the notification grid now, and nobody's mail changed (#655)


async def _grid_row(user_id, category: str, channel: str, enabled: bool) -> None:
    from app.models.notification import NotificationSetting

    async with _pg_session() as db:
        db.add(
            NotificationSetting(
                user_id=user_id,
                category=category,
                channel=channel,
                enabled=enabled,
            )
        )
        await db.commit()


async def _mute(user_id, campaign_id) -> None:
    from app.models.notification import CampaignMute

    async with _pg_session() as db:
        db.add(CampaignMute(user_id=user_id, campaign_id=campaign_id))
        await db.commit()


async def test_the_recap_still_reaches_somebody_who_only_has_the_old_opt_in(engine):
    """The one that has to keep being true.

    ``send_recap_email`` no longer filters on ``users.recap_email_opt_in``; it
    asks ``notification_settings_service`` who wants session mail. This seeds
    exactly what an instance looked like before #655 — the column set, no grid
    row anywhere — and the email still goes out, because the column is that
    cell's default.
    """
    seeded = await _seed_recap(
        title="Session 14",
        summary="They found the door.",
        campaign_name="Unchanged",
    )
    try:
        assert len(await _attempt_recap(seeded[0])) == 1
    finally:
        await _cleanup(*seeded)


async def test_turning_recap_email_off_in_the_grid_stops_the_recap(engine):
    """And the grid is what actually decides, not the column it defaults from.

    The cell is ``(recaps, email)`` since D48 gave session recaps their own row
    (#727, migration ``b8c9d0e1f2a3``); it was ``(sessions, email)`` when the
    grid had nowhere else to put the carried-over opt-in.
    """
    session_id, campaign_id, user_id = await _seed_recap(
        title="Session 15",
        summary="They closed the door.",
        campaign_name="Quieter Now",
    )
    try:
        await _grid_row(user_id, "recaps", "email", False)
        assert await _attempt_recap(session_id) == []
    finally:
        await _cleanup(session_id, campaign_id, user_id)


async def test_session_email_is_not_what_gates_the_recap(engine):
    """The two rows are different news and are decided separately (D48).

    Somebody who has turned session mail off — times, votes, reminders — has
    not said anything about the write-up afterwards, and before the categories
    split they could not have: the one cell meant both.
    """
    session_id, campaign_id, user_id = await _seed_recap(
        title="Session 15b",
        summary="They oiled the hinges.",
        campaign_name="Still Wants The Recap",
    )
    try:
        await _grid_row(user_id, "sessions", "email", False)
        assert len(await _attempt_recap(session_id)) == 1
    finally:
        await _cleanup(session_id, campaign_id, user_id)


async def test_muting_the_campaign_silences_its_recap(engine):
    """Muting means nothing external, and the recap is external."""
    session_id, campaign_id, user_id = await _seed_recap(
        title="Session 16",
        summary="They went back through the door.",
        campaign_name="Muted",
    )
    try:
        await _mute(user_id, campaign_id)
        assert await _attempt_recap(session_id) == []
    finally:
        await _cleanup(session_id, campaign_id, user_id)


async def test_the_recap_goes_only_to_people_who_were_there(engine):
    """#1642: an opted-in member marked absent is not sent the recap."""
    seeded = await _seed_recap(
        title="Session 17",
        summary="One of them stayed home.",
        campaign_name="Partly There",
    )
    session_id, campaign_id, _ = seeded
    absent_email = f"absent-{uuid.uuid4().hex}@test.example"
    async with _pg_session() as db:
        absent = User(
            oidc_sub=absent_email,
            oidc_issuer="http://test-issuer",
            display_name="Absent Player",
            email=absent_email,
            recap_email_opt_in=True,
        )
        db.add(absent)
        await db.flush()
        absent_id = absent.id
        db.add(
            CampaignMember(
                campaign_id=campaign_id, user_id=absent_id, role=MemberRole.player
            )
        )
        db.add(
            SessionAttendance(session_id=session_id, user_id=absent_id, attended=False)
        )
        await db.commit()
    try:
        sent = await _attempt_recap(session_id)
    finally:
        await _cleanup(*seeded)
        async with _pg_session() as db:
            await db.execute(sa_delete(User).where(User.id == absent_id))
            await db.commit()

    assert len(sent) == 1
    assert message_from_string(sent[0])["To"] != absent_email


# ── The recap's status is written down (#380) ─────────────────────────────────


async def _recap_task_status(session_id) -> dict | None:
    async with _pg_session() as db:
        tasks = await db.scalar(
            select(Session.post_session_tasks).where(Session.id == session_id)
        )
    return (tasks or {}).get("recap_email")


async def test_a_sent_recap_records_itself_as_succeeded(engine):
    """Before this, the only trace a recap had ever been sent was in the
    recipients' inboxes."""
    seeded = await _seed_recap(
        title="Session 20",
        summary="They reached the coast.",
        campaign_name="Statused",
    )
    try:
        assert len(await _attempt_recap(seeded[0])) == 1
        status = await _recap_task_status(seeded[0])
    finally:
        await _cleanup(*seeded)

    assert status is not None
    assert status["status"] == "succeeded"
    # And to how many: the GM's checklist says "To one person" (SESS-4).
    assert status["sent"] == 1


async def test_an_archived_campaign_records_the_recap_as_skipped_not_failed(engine):
    """Deliberately not sending is not a failure, and a checklist that cannot
    tell the two apart is worse than no checklist."""
    seeded = await _seed_recap(
        title="Session 21",
        summary="They reached the coast again.",
        campaign_name="Archived And Statused",
        is_archived=True,
    )
    try:
        assert await _attempt_recap(seeded[0]) == []
        status = await _recap_task_status(seeded[0])
    finally:
        await _cleanup(*seeded)

    assert status is not None
    assert status["status"] == "skipped"
    assert "archived" in status["error"]


async def test_a_mail_server_that_refuses_everything_records_a_failure(engine):
    """The loop logs each refusal and moves on, which used to mean a party that
    silently never got its recap."""

    class _RefusingSMTP(_FakeSMTP):
        def sendmail(self, from_address, to_email, message):
            raise OSError("connection refused")

    seeded = await _seed_recap(
        title="Session 22",
        summary="Nobody heard about it.",
        campaign_name="Refused",
    )
    try:
        engine_, factory = _nullpool_sessionmaker()
        try:
            with patch("smtplib.SMTP", _RefusingSMTP), patch(
                "app.database.AsyncSessionLocal", factory
            ):
                await asyncio.to_thread(send_recap_email.run, str(seeded[0]))
        finally:
            await engine_.dispose()
        status = await _recap_task_status(seeded[0])
    finally:
        await _cleanup(*seeded)

    assert status is not None
    assert status["status"] == "failed"


# ── /ask error hygiene ─────────────────────────────────────────────────────────


async def test_ask_returns_generic_error_and_logs_the_exception(
    bot_client: AsyncClient,
    db,
    campaign: Campaign,
    gm_user: User,
    caplog: pytest.LogCaptureFixture,
):
    campaign.guild_id = "guild-123"
    session = Session(
        campaign_id=campaign.id,
        title="Completed Session",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        summary="Something happened.",
        # /ask answers from approved summaries only (D96).
        content_approved_at=datetime.now(timezone.utc),
    )
    db.add(session)
    await db.flush()

    secret = "http://internal-llm.lan:11434/v1/chat/completions"
    with patch(
        "app.services.settings_service.get_llm_config",
        # The real dataclass, not an ad-hoc stand-in: the previous `type("Cfg",
        # ...)` shim silently lacked `context_tokens`, so adding a field to
        # LLMConfig made this test fail on an AttributeError raised *before* the
        # code under test, which is not what it is asserting about.
        return_value=settings_service.LLMConfig(
            endpoint_url=secret, api_key="k", model="m"
        ),
    ), patch(
        "app.services.ask_service.answer_question",
        side_effect=RuntimeError(f"connection refused to {secret}"),
    ), caplog.at_level("ERROR"):
        resp = await bot_client.post(
            f"/api/bot/guilds/{campaign.guild_id}/sessions/ask",
            json={"question": "What happened?"},
        )

    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert detail == "Wayside Table's request to the LLM failed. Try again."
    assert secret not in detail
    assert "connection refused" not in detail
    assert "Bot /ask LLM request failed" in caplog.text
    assert "connection refused" in caplog.text
