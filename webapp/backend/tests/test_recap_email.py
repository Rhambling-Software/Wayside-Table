"""Tests for recap email escaping and /ask error hygiene."""

import asyncio
import uuid
from contextlib import asynccontextmanager
from email import message_from_string
from email.header import decode_header
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy import delete as sa_delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import settings
from app.models.campaign import Campaign
from app.models.session import SchedulingMode, Session, SessionStatus
from app.models.session_attendance import SessionAttendance
from app.models.user import User
from app.services import settings_service
from app.tasks.reminder_tasks import send_recap_email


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


async def _seed_recap(title: str, summary: str, campaign_name: str):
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
        campaign = Campaign(name=campaign_name, recap_email_enabled=True)
        db.add(campaign)
        await db.flush()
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
    async with _pg_session() as db:
        await db.execute(sa_delete(Session).where(Session.id == session_id))
        await db.execute(sa_delete(Campaign).where(Campaign.id == campaign_id))
        await db.execute(sa_delete(User).where(User.id == user_id))
        await settings_service.set_setting(db, settings_service.KEY_SMTP, None)
        await db.commit()


async def _run_recap(session_id) -> str:
    _FakeSMTP.sent = []
    engine, factory = _nullpool_sessionmaker()
    try:
        with patch("smtplib.SMTP", _FakeSMTP), patch(
            "app.database.AsyncSessionLocal", factory
        ):
            await asyncio.to_thread(send_recap_email.run, str(session_id))
    finally:
        await engine.dispose()
    assert len(_FakeSMTP.sent) == 1
    return _FakeSMTP.sent[0]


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
        "app.services.audio_service.answer_question",
        side_effect=RuntimeError(f"connection refused to {secret}"),
    ), caplog.at_level("ERROR"):
        resp = await bot_client.post(
            f"/api/bot/guilds/{campaign.guild_id}/sessions/ask",
            json={"question": "What happened?"},
        )

    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert detail == "LLM request failed"
    assert secret not in detail
    assert "connection refused" not in detail
    assert "Bot /ask LLM request failed" in caplog.text
    assert "connection refused" in caplog.text
