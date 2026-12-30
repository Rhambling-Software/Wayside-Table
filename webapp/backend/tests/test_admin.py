"""Tests for admin-only endpoints (users, settings, recordings)."""

import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.app_setting import AppSetting
from app.models.campaign import Campaign
from app.models.session import (
    AudioProcessingStatus,
    SchedulingMode,
    Session,
    SessionStatus,
)
from app.models.user import User
from app.services import settings_service
from tests.retention_defaults import set_audio_retention


# ── Auth enforcement ───────────────────────────────────────────────────────────


async def test_admin_users_requires_admin(gm_client: AsyncClient):
    resp = await gm_client.get("/api/admin/users")
    assert resp.status_code == 403


async def test_admin_users_requires_auth(anon_client: AsyncClient):
    resp = await anon_client.get("/api/admin/users")
    assert resp.status_code == 401


# ── User management ────────────────────────────────────────────────────────────


async def test_admin_list_users(admin_client: AsyncClient, gm_user: User):
    resp = await admin_client.get("/api/admin/users")
    assert resp.status_code == 200
    users = resp.json()
    assert any(u["id"] == str(gm_user.id) for u in users)


async def test_admin_set_admin_status(
    admin_client: AsyncClient, gm_user: User, admin_user: User
):
    resp = await admin_client.patch(
        f"/api/admin/users/{gm_user.id}/admin",
        params={"is_admin": True},
    )
    assert resp.status_code == 200
    assert resp.json()["is_admin"] is True


async def test_admin_set_admin_user_not_found(admin_client: AsyncClient):
    resp = await admin_client.patch(
        f"/api/admin/users/{uuid.uuid4()}/admin",
        params={"is_admin": True},
    )
    assert resp.status_code == 404


async def test_admin_get_user_detail(admin_client: AsyncClient, gm_user: User):
    resp = await admin_client.get(f"/api/admin/users/{gm_user.id}/details")
    assert resp.status_code == 200
    data = resp.json()
    assert data["user"]["id"] == str(gm_user.id)
    assert "campaigns" in data


async def test_admin_get_user_detail_not_found(admin_client: AsyncClient):
    resp = await admin_client.get(f"/api/admin/users/{uuid.uuid4()}/details")
    assert resp.status_code == 404


# ── Notification settings ──────────────────────────────────────────────────────


async def test_admin_get_notification_settings_defaults(admin_client: AsyncClient):
    resp = await admin_client.get("/api/admin/settings/notifications")
    assert resp.status_code == 200
    data = resp.json()
    assert "smtp" in data
    assert data["smtp"]["configured"] is False


async def test_admin_set_notification_settings(admin_client: AsyncClient):
    resp = await admin_client.put(
        "/api/admin/settings/notifications",
        json={
            "smtp": {
                "host": "smtp.example.com",
                "port": 587,
                "username": "user@example.com",
                "password": "secret",
                "from_address": "noreply@example.com",
                "use_tls": True,
            }
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["smtp"]["host"] == "smtp.example.com"
    assert data["smtp"]["configured"] is True


async def test_saving_smtp_with_no_password_keeps_the_stored_one(
    admin_client: AsyncClient, db: AsyncSession
):
    from app.services import settings_service

    smtp = {
        "host": "smtp.example.com",
        "port": 587,
        "username": "user@example.com",
        "from_address": "noreply@example.com",
        "use_tls": True,
    }
    for change in ({"password": "secret"}, {"password": "", "port": 2525}):
        resp = await admin_client.put(
            "/api/admin/settings/notifications", json={"smtp": {**smtp, **change}}
        )
        assert resp.status_code == 200
        assert "secret" not in resp.text

    kept = await settings_service.get_smtp_config(db)
    assert kept.port == 2525
    assert kept.password == "secret"


async def test_admin_notification_settings_non_admin_forbidden(gm_client: AsyncClient):
    resp = await gm_client.get("/api/admin/settings/notifications")
    assert resp.status_code == 403


# ── Bot settings ───────────────────────────────────────────────────────────────


async def test_admin_get_bot_settings(admin_client: AsyncClient):
    resp = await admin_client.get("/api/admin/settings/bot")
    assert resp.status_code == 200
    data = resp.json()
    assert "bot_token_configured" not in data  # D139/A2: there is no token any more
    assert "api_key_configured" in data


async def test_admin_set_bot_url(admin_client: AsyncClient):
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={"bot_url": "http://bot:8080"},
    )
    assert resp.status_code == 200
    assert resp.json()["bot_url"] == "http://bot:8080"


async def test_admin_set_bot_url_rejects_localhost(admin_client: AsyncClient):
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={"bot_url": "http://localhost:8080"},
    )
    assert resp.status_code == 400
    assert "not allowed" in resp.json()["detail"]


async def test_admin_set_whisper_url_rejects_private_ip(admin_client: AsyncClient):
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={"whisper_endpoint_url": "http://10.0.0.5:9000"},
    )
    assert resp.status_code == 400
    assert "not allowed" in resp.json()["detail"]


async def test_admin_set_whisper_url_allows_private_ip_when_enabled(
    admin_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(settings, "allow_private_service_urls", True)
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={"whisper_endpoint_url": "http://10.0.0.5:9000"},
    )
    assert resp.status_code == 200
    assert resp.json()["whisper_endpoint_url"] == "http://10.0.0.5:9000"


async def test_admin_set_llm_url_allows_internal_service_hostname(
    admin_client: AsyncClient,
):
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={"llm_endpoint_url": "http://ollama:11434", "llm_model": "llama3"},
    )
    assert resp.status_code == 200
    assert resp.json()["llm_endpoint_url"] == "http://ollama:11434"


async def test_admin_set_llm_url_allows_configured_trusted_internal_hostname(
    admin_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(settings, "trusted_internal_service_hosts", "qwen35")
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={"llm_endpoint_url": "http://qwen35:8000", "llm_model": "qwen3.5"},
    )
    assert resp.status_code == 200
    assert resp.json()["llm_endpoint_url"] == "http://qwen35:8000"


async def test_admin_regenerate_bot_api_key(
    admin_client: AsyncClient, db: AsyncSession
):
    resp = await admin_client.post("/api/admin/settings/bot/regenerate-key")
    assert resp.status_code == 200
    data = resp.json()
    assert "api_key" in data
    assert len(data["api_key"]) == 64  # secrets.token_hex(32) = 64 hex chars


async def test_admin_bot_ping_no_url_configured(admin_client: AsyncClient):
    resp = await admin_client.get("/api/admin/settings/bot/ping")
    assert resp.status_code == 200
    assert resp.json()["reachable"] is False


async def test_admin_bot_ping_with_url(admin_client: AsyncClient, db: AsyncSession):
    db.add(
        AppSetting(key=settings_service.KEY_BOT_URL, value={"url": "http://bot:8080"})
    )
    await db.flush()

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_instance = MagicMock()
    mock_instance.__aenter__ = AsyncMock(return_value=mock_instance)
    mock_instance.__aexit__ = AsyncMock(return_value=None)
    mock_instance.get = AsyncMock(return_value=mock_response)

    with patch("httpx.AsyncClient", return_value=mock_instance):
        resp = await admin_client.get("/api/admin/settings/bot/ping")

    assert resp.status_code == 200
    data = resp.json()
    assert data["reachable"] is True


async def test_admin_bot_ping_connect_error(
    admin_client: AsyncClient, db: AsyncSession
):
    import httpx

    db.add(
        AppSetting(key=settings_service.KEY_BOT_URL, value={"url": "http://bot:8080"})
    )
    await db.flush()

    mock_instance = MagicMock()
    mock_instance.__aenter__ = AsyncMock(return_value=mock_instance)
    mock_instance.__aexit__ = AsyncMock(return_value=None)
    mock_instance.get = AsyncMock(side_effect=httpx.ConnectError("refused"))

    with patch("httpx.AsyncClient", return_value=mock_instance):
        resp = await admin_client.get("/api/admin/settings/bot/ping")

    assert resp.status_code == 200
    assert resp.json()["reachable"] is False
    assert "Connection refused" in resp.json()["error"]


# ── Bot identity (IS-394) ─────────────────────────────────────────────────────
#
# "Connected" from /ping only proves the bot's unauthenticated /health
# answers (headline 3). /identity calls through to the bot's own
# authenticated route and can tell "wrong key" and "an older bot" apart from
# "actually signed in to Discord" — mocked the way the ping tests mock it.


async def test_admin_bot_identity_no_url_configured(admin_client: AsyncClient):
    resp = await admin_client.get("/api/admin/settings/bot/identity")
    assert resp.status_code == 200
    data = resp.json()
    assert data["reachable"] is False
    assert data["key_ok"] is None


async def test_admin_bot_identity_ready(admin_client: AsyncClient, db: AsyncSession):
    db.add(
        AppSetting(key=settings_service.KEY_BOT_URL, value={"url": "http://bot:8080"})
    )
    await db.flush()

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "discord": "ready",
        "user": "QuestBoard Dev#0420",
        "user_id": "123456",
        "guild_count": 2,
    }
    mock_instance = MagicMock()
    mock_instance.__aenter__ = AsyncMock(return_value=mock_instance)
    mock_instance.__aexit__ = AsyncMock(return_value=None)
    mock_instance.get = AsyncMock(return_value=mock_response)

    with patch("httpx.AsyncClient", return_value=mock_instance):
        resp = await admin_client.get("/api/admin/settings/bot/identity")

    assert resp.status_code == 200
    data = resp.json()
    assert data == {
        "reachable": True,
        "key_ok": True,
        "discord": "ready",
        "user": "QuestBoard Dev#0420",
        "guild_count": 2,
        "detail": None,
        "reason": None,
    }


async def test_admin_bot_identity_disabled_passes_through_the_bots_reason(
    admin_client: AsyncClient, db: AsyncSession
):
    """#879 item 1: the bot's own "no token"/"token refused" survives the
    admin identity call, so AdminDiscord can tell them apart instead of
    showing one generic "not signed in" message."""
    db.add(
        AppSetting(key=settings_service.KEY_BOT_URL, value={"url": "http://bot:8080"})
    )
    await db.flush()

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "discord": "disabled",
        "reason": "token refused",
    }
    mock_instance = MagicMock()
    mock_instance.__aenter__ = AsyncMock(return_value=mock_instance)
    mock_instance.__aexit__ = AsyncMock(return_value=None)
    mock_instance.get = AsyncMock(return_value=mock_response)

    with patch("httpx.AsyncClient", return_value=mock_instance):
        resp = await admin_client.get("/api/admin/settings/bot/identity")

    assert resp.status_code == 200
    data = resp.json()
    assert data["discord"] == "disabled"
    assert data["reason"] == "token refused"


async def test_admin_bot_identity_older_bot_has_no_reason(
    admin_client: AsyncClient, db: AsyncSession
):
    """An older bot's /identity has no "reason" key at all — .get() leaves it
    None rather than raising, same as the "starting" state."""
    db.add(
        AppSetting(key=settings_service.KEY_BOT_URL, value={"url": "http://bot:8080"})
    )
    await db.flush()

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"discord": "disabled"}
    mock_instance = MagicMock()
    mock_instance.__aenter__ = AsyncMock(return_value=mock_instance)
    mock_instance.__aexit__ = AsyncMock(return_value=None)
    mock_instance.get = AsyncMock(return_value=mock_response)

    with patch("httpx.AsyncClient", return_value=mock_instance):
        resp = await admin_client.get("/api/admin/settings/bot/identity")

    assert resp.status_code == 200
    assert resp.json()["reason"] is None


async def test_admin_bot_identity_wrong_key(
    admin_client: AsyncClient, db: AsyncSession
):
    db.add(
        AppSetting(key=settings_service.KEY_BOT_URL, value={"url": "http://bot:8080"})
    )
    await db.flush()

    mock_response = MagicMock()
    mock_response.status_code = 401
    mock_instance = MagicMock()
    mock_instance.__aenter__ = AsyncMock(return_value=mock_instance)
    mock_instance.__aexit__ = AsyncMock(return_value=None)
    mock_instance.get = AsyncMock(return_value=mock_response)

    with patch("httpx.AsyncClient", return_value=mock_instance):
        resp = await admin_client.get("/api/admin/settings/bot/identity")

    assert resp.status_code == 200
    data = resp.json()
    assert data["reachable"] is True
    assert data["key_ok"] is False
    assert "does not have this server's key" in data["detail"]


async def test_admin_bot_identity_older_bot(
    admin_client: AsyncClient, db: AsyncSession
):
    db.add(
        AppSetting(key=settings_service.KEY_BOT_URL, value={"url": "http://bot:8080"})
    )
    await db.flush()

    mock_response = MagicMock()
    mock_response.status_code = 404
    mock_instance = MagicMock()
    mock_instance.__aenter__ = AsyncMock(return_value=mock_instance)
    mock_instance.__aexit__ = AsyncMock(return_value=None)
    mock_instance.get = AsyncMock(return_value=mock_response)

    with patch("httpx.AsyncClient", return_value=mock_instance):
        resp = await admin_client.get("/api/admin/settings/bot/identity")

    assert resp.status_code == 200
    data = resp.json()
    assert data["reachable"] is True
    assert data["key_ok"] is None
    assert "older than the server" in data["detail"]


async def test_admin_bot_identity_connect_error(
    admin_client: AsyncClient, db: AsyncSession
):
    import httpx

    db.add(
        AppSetting(key=settings_service.KEY_BOT_URL, value={"url": "http://bot:8080"})
    )
    await db.flush()

    mock_instance = MagicMock()
    mock_instance.__aenter__ = AsyncMock(return_value=mock_instance)
    mock_instance.__aexit__ = AsyncMock(return_value=None)
    mock_instance.get = AsyncMock(side_effect=httpx.ConnectError("refused"))

    with patch("httpx.AsyncClient", return_value=mock_instance):
        resp = await admin_client.get("/api/admin/settings/bot/identity")

    assert resp.status_code == 200
    data = resp.json()
    assert data["reachable"] is False
    assert "didn't answer" in data["detail"]


async def test_admin_bot_identity_non_admin_forbidden(gm_client: AsyncClient):
    resp = await gm_client.get("/api/admin/settings/bot/identity")
    assert resp.status_code == 403


# ── Secrets health (#428/#430, #879 item 2) ────────────────────────────────────


async def test_secrets_health_reports_campaign_key_counts(
    admin_client: AsyncClient, campaign: Campaign, db: AsyncSession
):
    from app.crypto import encrypt_secret
    from app.models.campaign_ai_settings import CampaignAiSettings

    db.add(
        CampaignAiSettings(
            campaign_id=campaign.id, llm_api_key=encrypt_secret("sk-llm-secret")
        )
    )
    await db.flush()

    resp = await admin_client.get("/api/admin/settings/secrets-health")

    assert resp.status_code == 200
    data = resp.json()
    assert data["campaign_keys_total"] == 1
    assert data["campaign_keys_undecryptable"] == 0


# ── Test email ─────────────────────────────────────────────────────────────────


async def test_admin_send_test_email_no_smtp(admin_client: AsyncClient):
    resp = await admin_client.post("/api/admin/settings/notifications/test-email")
    assert resp.status_code == 400


async def test_admin_send_test_email_no_email_address(
    admin_client: AsyncClient, db: AsyncSession, admin_user: User
):
    admin_user.email = None
    await db.flush()

    db.add(
        AppSetting(
            key=settings_service.KEY_SMTP,
            value={
                "host": "smtp.example.com",
                "port": 587,
                "username": "",
                "password": "",
                "from_address": "",
                "use_tls": True,
            },
        )
    )
    await db.flush()

    resp = await admin_client.post("/api/admin/settings/notifications/test-email")
    assert resp.status_code == 400


async def test_admin_send_test_email_success(
    admin_client: AsyncClient, db: AsyncSession
):
    db.add(
        AppSetting(
            key=settings_service.KEY_SMTP,
            value={
                "host": "smtp.example.com",
                "port": 587,
                "username": "",
                "password": "",
                "from_address": "sender@example.com",
                "use_tls": False,
            },
        )
    )
    await db.flush()

    mock_smtp = MagicMock()
    mock_smtp.__enter__ = MagicMock(return_value=mock_smtp)
    mock_smtp.__exit__ = MagicMock(return_value=None)

    with patch("smtplib.SMTP", return_value=mock_smtp):
        resp = await admin_client.post("/api/admin/settings/notifications/test-email")
    assert resp.status_code == 200
    assert resp.json() == {"sent": True, "error": None}
    mock_smtp.sendmail.assert_called_once()


async def test_admin_send_test_email_reports_the_smtp_error(
    admin_client: AsyncClient, db: AsyncSession
):
    """#380's failure mode, on the button that exists to catch it (A10)."""
    import smtplib

    db.add(
        AppSetting(
            key=settings_service.KEY_SMTP,
            value={
                "host": "smtp.example.com",
                "port": 587,
                "username": "someone",
                "password": "wrong",
                "from_address": "sender@example.com",
                "use_tls": False,
            },
        )
    )
    await db.flush()

    mock_smtp = MagicMock()
    mock_smtp.__enter__ = MagicMock(return_value=mock_smtp)
    mock_smtp.__exit__ = MagicMock(return_value=None)
    mock_smtp.login.side_effect = smtplib.SMTPAuthenticationError(
        535, b"authentication failed"
    )

    with patch("smtplib.SMTP", return_value=mock_smtp):
        resp = await admin_client.post("/api/admin/settings/notifications/test-email")
    assert resp.status_code == 200
    body = resp.json()
    assert body["sent"] is False
    assert "535" in body["error"]


async def test_admin_send_test_email_on_what_is_typed_not_saved(
    admin_client: AsyncClient, db: AsyncSession
):
    """A10/D147: a body tests the typed form, saved or not."""
    db.add(
        AppSetting(
            key=settings_service.KEY_SMTP,
            value={
                "host": "old.example.com",
                "port": 587,
                "username": "",
                "password": "stored-secret",
                "from_address": "sender@example.com",
                "use_tls": False,
            },
        )
    )
    await db.flush()

    mock_smtp = MagicMock()
    mock_smtp.__enter__ = MagicMock(return_value=mock_smtp)
    mock_smtp.__exit__ = MagicMock(return_value=None)

    with patch("smtplib.SMTP", return_value=mock_smtp) as smtp_cls:
        resp = await admin_client.post(
            "/api/admin/settings/notifications/test-email",
            json={
                "host": "new.example.com",
                "port": 2525,
                "username": "",
                "password": "typed-secret",
                "from_address": "sender@example.com",
                "use_tls": False,
            },
        )
    assert resp.status_code == 200
    assert resp.json() == {"sent": True, "error": None}
    smtp_cls.assert_called_once_with("new.example.com", 2525, timeout=8)


async def test_admin_send_test_email_reuses_the_saved_password_for_the_saved_host(
    admin_client: AsyncClient, db: AsyncSession
):
    """A10: the same address plus a blank password reuses the stored one."""
    db.add(
        AppSetting(
            key=settings_service.KEY_SMTP,
            value={
                "host": "old.example.com",
                "port": 587,
                "username": "someone",
                "password": "stored-secret",
                "from_address": "sender@example.com",
                "use_tls": False,
            },
        )
    )
    await db.flush()

    mock_smtp = MagicMock()
    mock_smtp.__enter__ = MagicMock(return_value=mock_smtp)
    mock_smtp.__exit__ = MagicMock(return_value=None)

    with patch("smtplib.SMTP", return_value=mock_smtp):
        resp = await admin_client.post(
            "/api/admin/settings/notifications/test-email",
            json={
                "host": "old.example.com",
                "port": 587,
                "username": "someone",
                "password": "",
                "from_address": "sender@example.com",
                "use_tls": False,
            },
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["sent"] is True
    assert "detail" not in body
    mock_smtp.login.assert_called_once_with("someone", "stored-secret")


async def test_admin_send_test_email_probes_keyless_when_a_different_host_withholds_the_saved_password(
    admin_client: AsyncClient, db: AsyncSession
):
    """A10: a different typed address never borrows the stored password — a
    self-hosted relay with no auth in front of it is an ordinary setup, so
    the probe still has to run, with none at all. The note is informational
    and rides alongside whatever the probe actually reports."""
    db.add(
        AppSetting(
            key=settings_service.KEY_SMTP,
            value={
                "host": "old.example.com",
                "port": 587,
                "username": "someone",
                "password": "stored-secret-must-not-leak",
                "from_address": "sender@example.com",
                "use_tls": False,
            },
        )
    )
    await db.flush()

    mock_smtp = MagicMock()
    mock_smtp.__enter__ = MagicMock(return_value=mock_smtp)
    mock_smtp.__exit__ = MagicMock(return_value=None)

    with patch("smtplib.SMTP", return_value=mock_smtp) as smtp_cls:
        resp = await admin_client.post(
            "/api/admin/settings/notifications/test-email",
            json={
                "host": "new.example.com",
                "port": 587,
                "username": "someone",
                "password": "",
                "from_address": "sender@example.com",
                "use_tls": False,
            },
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["sent"] is True
    assert body["detail"] == "No key was sent — type it to test this address."
    smtp_cls.assert_called_once_with("new.example.com", 587, timeout=8)
    # The stored password never reached the login call.
    mock_smtp.login.assert_called_once_with("someone", "")


async def test_admin_send_test_email_probes_keyless_with_no_stored_password_and_carries_no_note(
    admin_client: AsyncClient, db: AsyncSession
):
    db.add(
        AppSetting(
            key=settings_service.KEY_SMTP,
            value={
                "host": "old.example.com",
                "port": 587,
                "username": "",
                "password": "",
                "from_address": "sender@example.com",
                "use_tls": False,
            },
        )
    )
    await db.flush()

    mock_smtp = MagicMock()
    mock_smtp.__enter__ = MagicMock(return_value=mock_smtp)
    mock_smtp.__exit__ = MagicMock(return_value=None)

    with patch("smtplib.SMTP", return_value=mock_smtp):
        resp = await admin_client.post(
            "/api/admin/settings/notifications/test-email",
            json={
                "host": "new.example.com",
                "port": 587,
                "username": "",
                "password": "",
                "from_address": "sender@example.com",
                "use_tls": False,
            },
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["sent"] is True
    assert "detail" not in body


# ── Recordings ─────────────────────────────────────────────────────────────────


async def test_admin_list_recordings_empty(admin_client: AsyncClient):
    resp = await admin_client.get("/api/admin/recordings")
    assert resp.status_code == 200
    assert resp.json() == []


async def test_admin_list_recordings(
    admin_client: AsyncClient,
    campaign: Campaign,
    ready_audio_session: Session,
):
    resp = await admin_client.get("/api/admin/recordings")
    assert resp.status_code == 200
    recordings = resp.json()
    assert any(r["session_id"] == str(ready_audio_session.id) for r in recordings)


# ── "Kept until" on the recordings list (#872, ADMIN-6) ────────────────────────
#
# The date shown must be the date the sweep acts on, so every expectation here
# is taken from ``retention.audio_expires_at`` fed the policy
# ``get_effective_retention`` resolves, and the sweep's own
# ``audio_window_catches`` is asked either side of it.


async def _recording(
    db: AsyncSession,
    campaign: Campaign,
    gm_user: User,
    *,
    status: AudioProcessingStatus = AudioProcessingStatus.ready,
    approved: bool = False,
    audio: bool = True,
) -> Session:
    from datetime import datetime, timedelta, timezone

    processed = datetime.now(timezone.utc) - timedelta(days=10)
    s = Session(
        campaign_id=campaign.id,
        title="Kept",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        audio_file_path="/tmp/questboard-audio-test/k" if audio else None,
        audio_processing_status=status,
        audio_processed_at=processed,
        transcript_updated_at=processed,
        transcript="[00:00:01] Dana: Hello.",
        audio_trashed_at=processed if status == AudioProcessingStatus.trashed else None,
        content_approved_at=processed if approved else None,
    )
    db.add(s)
    await db.flush()
    return s


async def _row(admin_client: AsyncClient, session: Session) -> dict:
    resp = await admin_client.get("/api/admin/recordings")
    assert resp.status_code == 200
    return next(r for r in resp.json() if r["session_id"] == str(session.id))


async def _assert_sweep_date(
    db: AsyncSession, campaign: Campaign, session: Session, row: dict
) -> None:
    """The row's date is the sweep's: caught just after it, not just before."""
    from datetime import datetime, timedelta

    from app import retention

    policy = await settings_service.get_effective_retention(db, campaign)
    expected = retention.audio_expires_at(session, policy)
    assert expected is not None
    assert datetime.fromisoformat(row["audio_expires_at"]) == expected
    assert retention.audio_window_catches(
        session, policy, expected + timedelta(seconds=1)
    )
    assert not retention.audio_window_catches(
        session, policy, expected - timedelta(seconds=1)
    )


async def test_recordings_expiry_campaigns_own_days(
    admin_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    campaign.audio_retention_mode = "retain_days"
    campaign.audio_retention_days = 90
    s = await _recording(db, campaign, gm_user)
    row = await _row(admin_client, s)
    assert row["audio_retention_mode"] == "retain_days"
    assert row["audio_retention_days"] == 90
    assert row["audio_retention_source"] == "campaign"
    await _assert_sweep_date(db, campaign, s, row)


async def test_recordings_expiry_the_instances_days(
    admin_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    await set_audio_retention(db, "retain_days", 30)
    campaign.audio_retention_mode = None
    campaign.audio_retention_days = None
    s = await _recording(db, campaign, gm_user)
    row = await _row(admin_client, s)
    assert row["audio_retention_days"] == 30
    assert row["audio_retention_source"] == "instance"
    await _assert_sweep_date(db, campaign, s, row)


async def test_recordings_expiry_is_capped_by_the_instance(
    admin_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    await set_audio_retention(db, "retain_days", 30, "retain_days", 60)
    campaign.audio_retention_mode = "retain_days"
    campaign.audio_retention_days = 365  # written before the cap existed
    s = await _recording(db, campaign, gm_user)
    row = await _row(admin_client, s)
    assert row["audio_retention_days"] == 60
    assert row["audio_retention_source"] == "cap"
    await _assert_sweep_date(db, campaign, s, row)


async def test_recordings_expiry_none_when_kept_for_good(
    admin_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    campaign.audio_retention_mode = "retain_indefinitely"
    s = await _recording(db, campaign, gm_user)
    row = await _row(admin_client, s)
    assert row["audio_expires_at"] is None
    assert row["audio_retention_mode"] == "retain_indefinitely"


async def test_recordings_expiry_bin_once_approved_before_and_after(
    admin_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    campaign.audio_retention_mode = "trash_after_approval"
    waiting = await _recording(db, campaign, gm_user)
    row = await _row(admin_client, waiting)
    assert row["audio_expires_at"] is None
    assert row["content_approved"] is False

    approved = await _recording(db, campaign, gm_user, approved=True)
    row = await _row(admin_client, approved)
    assert row["content_approved"] is True
    from app import retention

    policy = await settings_service.get_effective_retention(db, campaign)
    assert retention.audio_window_catches(approved, policy, retention.retention_now())
    assert datetime_eq(row["audio_expires_at"], approved.content_approved_at)


async def test_recordings_expiry_is_the_limit_when_nobody_approves(
    admin_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    """The instance's limit reaches a recording waiting for approval (D414)."""
    from datetime import timedelta

    await set_audio_retention(db, "trash_after_approval", 7, "retain_days", 60)
    campaign.audio_retention_mode = "trash_after_approval"
    waiting = await _recording(db, campaign, gm_user)

    row = await _row(admin_client, waiting)

    assert row["content_approved"] is False
    assert datetime_eq(
        row["audio_expires_at"], waiting.audio_processed_at + timedelta(days=60)
    )


def datetime_eq(iso: str, expected) -> bool:
    from datetime import datetime

    return datetime.fromisoformat(iso) == expected


async def test_recordings_expiry_none_when_already_binned(
    admin_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    campaign.audio_retention_mode = "retain_days"
    campaign.audio_retention_days = 90
    s = await _recording(db, campaign, gm_user, status=AudioProcessingStatus.trashed)
    row = await _row(admin_client, s)
    assert row["audio_expires_at"] is None
    assert row["permanent_deletion_at"] is not None


async def test_recordings_expiry_none_without_audio(
    admin_client: AsyncClient, campaign: Campaign, db: AsyncSession, gm_user: User
):
    campaign.audio_retention_mode = "retain_days"
    campaign.audio_retention_days = 90
    s = await _recording(db, campaign, gm_user, status=AudioProcessingStatus.failed)
    s.audio_file_path = None
    await db.flush()
    row = await _row(admin_client, s)
    assert row["audio_expires_at"] is None


async def test_admin_restore_audio(
    admin_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    from pathlib import Path

    from app.config import settings

    # Its audio has to be there to come back (#1591).
    audio = Path(settings.audio_temp_dir) / str(uuid.uuid4())
    audio.mkdir(parents=True)
    (audio / "1.wav").write_bytes(b"RIFF")
    s = Session(
        campaign_id=campaign.id,
        title="Trashed",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        audio_file_path=str(audio),
        audio_processing_status=AudioProcessingStatus.trashed,
    )
    db.add(s)
    await db.flush()

    resp = await admin_client.post(f"/api/admin/sessions/{s.id}/audio/restore")
    assert resp.status_code == 200


@pytest.mark.parametrize(
    "method, path",
    [
        ("GET", "/api/admin/recordings"),
        ("POST", "/api/admin/sessions/{session_id}/audio/restore"),
    ],
)
async def test_recordings_and_audio_restore_are_admin_only(
    gm_client: AsyncClient, ready_audio_session: Session, method, path
):
    """#1600: they reach every campaign's recordings, so a GM is refused."""
    url = path.format(session_id=ready_audio_session.id)
    resp = await gm_client.request(method, url)
    assert resp.status_code == 403, resp.text


async def test_admin_restore_audio_wrong_status(
    admin_client: AsyncClient,
    campaign: Campaign,
    ready_audio_session: Session,
):
    resp = await admin_client.post(
        f"/api/admin/sessions/{ready_audio_session.id}/audio/restore"
    )
    assert resp.status_code == 409


@patch("app.tasks.recording_tasks.process_audio")
async def test_admin_retry_audio(
    mock_task,
    admin_client: AsyncClient,
    campaign: Campaign,
    failed_audio_session: Session,
    db: AsyncSession,
):
    from datetime import datetime, timedelta, timezone

    mock_task.delay = lambda *a, **kw: None
    audio_dir = Path(settings.audio_temp_dir) / str(failed_audio_session.id)
    audio_dir.mkdir(parents=True, exist_ok=True)
    failed_audio_session.audio_file_path = str(audio_dir)
    # Same as the GM retry: a new run restarts the elapsed timer (#534).
    stale = datetime.now(timezone.utc) - timedelta(days=1)
    failed_audio_session.audio_processing_started_at = stale
    await db.flush()
    resp = await admin_client.post(
        f"/api/admin/sessions/{failed_audio_session.id}/audio/retry"
    )
    assert resp.status_code == 202

    await db.refresh(failed_audio_session)
    assert failed_audio_session.audio_processing_started_at > stale + timedelta(
        hours=23
    )


@patch("app.tasks.recording_tasks.process_audio")
async def test_admin_retry_audio_rejects_invalid_stored_path(
    mock_task,
    admin_client: AsyncClient,
    failed_audio_session: Session,
    db: AsyncSession,
):
    mock_task.delay = lambda *a, **kw: None
    failed_audio_session.audio_file_path = "/tmp/questboard-audio-test-evil/session-dir"
    await db.flush()

    resp = await admin_client.post(
        f"/api/admin/sessions/{failed_audio_session.id}/audio/retry"
    )
    assert resp.status_code == 409
    assert "stored audio path isn't valid" in resp.json()["detail"]


# ── Audio retention setting ────────────────────────────────────────────────────


async def test_admin_get_audio_retention_default(admin_client: AsyncClient):
    resp = await admin_client.get("/api/admin/settings/audio-retention")
    assert resp.status_code == 200
    assert resp.json()["days"] == 7  # default


async def test_admin_set_audio_retention(admin_client: AsyncClient):
    resp = await admin_client.put(
        "/api/admin/settings/audio-retention",
        json={"days": 14},
    )
    assert resp.status_code == 200
    assert resp.json()["days"] == 14


async def test_the_bins_shortest_wait_is_what_is_stored_and_answered(
    admin_client: AsyncClient, db: AsyncSession
):
    """The clean-up never waits less than seven days, so no smaller number is
    kept or shown as if it did."""
    from app.services import settings_service

    resp = await admin_client.put(
        "/api/admin/settings/audio-retention", json={"days": 1}
    )
    assert resp.json()["days"] == 7
    stored = await settings_service.get_setting(
        db, settings_service.KEY_AUDIO_TRASH_RETENTION_DAYS
    )
    assert stored == {"days": 7}


async def test_admin_set_audio_retention_non_admin_forbidden(gm_client: AsyncClient):
    resp = await gm_client.put(
        "/api/admin/settings/audio-retention",
        json={"days": 14},
    )
    assert resp.status_code == 403


# ── Backup config ─────────────────────────────────────────────────────────────


async def test_admin_get_backup_config_default(admin_client: AsyncClient):
    """Backups are ON out of the box (#414).

    This asserted ``False`` until #414. That default is why production ran for
    months with an empty ``backup_logs`` and not one scheduled dump — the only
    backups that existed had been taken by hand, mid-incident, by someone who
    already knew the feature was there.
    """
    resp = await admin_client.get("/api/admin/backup/config")
    assert resp.status_code == 200
    assert resp.json()["enabled"] is True
    assert resp.json()["destination_path"] == "."
    assert resp.json()["backup_root"] == "/app/backups"


async def test_admin_get_backup_config_default_reports_no_credentials(
    admin_client: AsyncClient,
):
    resp = await admin_client.get("/api/admin/backup/config")
    assert resp.status_code == 200
    assert resp.json()["remote"] == ""
    assert resp.json()["credentials_set"] is False


# ── #795 (1): the remote's credentials are write-only ──────────────────────────


async def test_admin_get_backup_config_redacts_inline_credentials(
    admin_client: AsyncClient,
):
    await admin_client.put(
        "/api/admin/backup/config",
        json={
            "enabled": True,
            "destination_path": ".",
            "retention_count": 3,
            "remote": ":s3,secret_access_key=LEAKYVALUE:bucket/path",
        },
    )

    resp = await admin_client.get("/api/admin/backup/config")
    assert resp.status_code == 200
    data = resp.json()
    assert "LEAKYVALUE" not in resp.text
    assert data["remote"] == ":s3,<redacted>:bucket/path"
    assert data["credentials_set"] is True


async def test_admin_get_backup_config_with_no_credentials_reports_so(
    admin_client: AsyncClient,
):
    """A named remote with no inline parameters carries nothing to redact."""
    await admin_client.put(
        "/api/admin/backup/config",
        json={
            "enabled": True,
            "destination_path": ".",
            "retention_count": 3,
            "remote": "s3-backups:my-bucket/questboard",
        },
    )

    resp = await admin_client.get("/api/admin/backup/config")
    data = resp.json()
    assert data["remote"] == "s3-backups:my-bucket/questboard"
    assert data["credentials_set"] is False


async def test_admin_save_without_touching_the_redacted_remote_keeps_it(
    admin_client: AsyncClient, db: AsyncSession
):
    """The form round-trip: a save that never touched the field must not
    clobber the stored credentials with their own redacted shadow."""
    await admin_client.put(
        "/api/admin/backup/config",
        json={
            "enabled": True,
            "destination_path": ".",
            "retention_count": 3,
            "remote": ":s3,secret_access_key=LEAKYVALUE:bucket/path",
        },
    )
    redacted = (await admin_client.get("/api/admin/backup/config")).json()["remote"]
    assert redacted == ":s3,<redacted>:bucket/path"

    # The client sends back exactly what it was shown, having changed nothing
    # else about the remote field.
    resp = await admin_client.put(
        "/api/admin/backup/config",
        json={
            "enabled": True,
            "destination_path": ".",
            "retention_count": 5,
            "remote": redacted,
        },
    )
    assert resp.status_code == 200
    assert resp.json()["remote"] == redacted
    assert resp.json()["credentials_set"] is True

    # The real value survived underneath — proven via the settings service,
    # since the API itself never gives it back.
    from app.services.settings_service import get_backup_config

    stored = await get_backup_config(db)
    assert stored.remote == ":s3,secret_access_key=LEAKYVALUE:bucket/path"
    assert stored.retention_count == 5


async def _save_remote(client: AsyncClient, remote: str):
    return await client.put(
        "/api/admin/backup/config",
        json={
            "enabled": True,
            "destination_path": ".",
            "retention_count": 3,
            "remote": remote,
        },
    )


async def test_admin_changing_only_the_folder_keeps_the_credentials(
    admin_client: AsyncClient, db: AsyncSession
):
    """#1604: the redacted form with another folder keeps the stored keys."""
    from app.services.settings_service import get_backup_config

    await _save_remote(admin_client, ":s3,secret_access_key=LEAKYVALUE:bucket/path")

    resp = await _save_remote(admin_client, ":s3,<redacted>:bucket/new")
    assert resp.status_code == 200, resp.text
    assert resp.json()["remote"] == ":s3,<redacted>:bucket/new"
    assert resp.json()["credentials_set"] is True
    stored = await get_backup_config(db)
    assert stored.remote == ":s3,secret_access_key=LEAKYVALUE:bucket/new"


async def test_admin_changing_the_storage_kind_asks_for_the_keys_again(
    admin_client: AsyncClient, db: AsyncSession
):
    """#1604: the stored keys never go to another destination, and the
    placeholder is never saved."""
    from app.services.settings_service import get_backup_config

    original = ":s3,secret_access_key=LEAKYVALUE:bucket/path"
    await _save_remote(admin_client, original)

    resp = await _save_remote(admin_client, ":sftp,<redacted>:bucket/path")
    assert resp.status_code == 400
    assert "Type the whole destination again" in resp.json()["detail"]
    assert "LEAKYVALUE" not in resp.text
    assert (await get_backup_config(db)).remote == original


async def test_admin_clearing_the_remote_field_removes_it(admin_client: AsyncClient):
    await admin_client.put(
        "/api/admin/backup/config",
        json={
            "enabled": True,
            "destination_path": ".",
            "retention_count": 3,
            "remote": ":s3,secret_access_key=LEAKYVALUE:bucket/path",
        },
    )

    resp = await admin_client.put(
        "/api/admin/backup/config",
        json={
            "enabled": True,
            "destination_path": ".",
            "retention_count": 3,
            "remote": "",
        },
    )
    assert resp.status_code == 200
    assert resp.json()["remote"] == ""
    assert resp.json()["credentials_set"] is False


async def test_admin_typing_a_new_remote_replaces_the_old_one(
    admin_client: AsyncClient, db: AsyncSession
):
    await admin_client.put(
        "/api/admin/backup/config",
        json={
            "enabled": True,
            "destination_path": ".",
            "retention_count": 3,
            "remote": ":s3,secret_access_key=OLDVALUE:bucket/path",
        },
    )

    resp = await admin_client.put(
        "/api/admin/backup/config",
        json={
            "enabled": True,
            "destination_path": ".",
            "retention_count": 3,
            "remote": ":s3,secret_access_key=NEWVALUE:other-bucket",
        },
    )
    assert resp.status_code == 200
    assert resp.json()["remote"] == ":s3,<redacted>:other-bucket"

    from app.services.settings_service import get_backup_config

    stored = await get_backup_config(db)
    assert stored.remote == ":s3,secret_access_key=NEWVALUE:other-bucket"


async def test_admin_backup_config_audit_never_carries_the_remote_s_value(
    admin_client: AsyncClient, db: AsyncSession
):
    from sqlalchemy import select

    from app.models.audit_log import AuditLog

    resp = await admin_client.put(
        "/api/admin/backup/config",
        json={
            "enabled": True,
            "destination_path": ".",
            "retention_count": 3,
            "remote": ":s3,secret_access_key=LEAKYVALUE:bucket/path",
        },
    )
    assert resp.status_code == 200

    rows = (
        (
            await db.execute(
                select(AuditLog).where(
                    AuditLog.event == "admin.settings.backup.updated"
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    context = rows[0].context
    assert "LEAKYVALUE" not in str(context)
    assert "remote" not in context  # never even the redacted shape (#795)
    assert context["remote_changed"] is True
    assert context["remote_cleared"] is False


async def test_admin_set_backup_config_normalizes_relative_path(
    admin_client: AsyncClient,
):
    resp = await admin_client.put(
        "/api/admin/backup/config",
        json={
            "enabled": True,
            "destination_path": "daily\\campaign-a",
            "retention_count": 3,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["enabled"] is True
    assert data["destination_path"] == "daily/campaign-a"
    assert data["retention_count"] == 3
    assert data["backup_root"] == "/app/backups"


async def test_admin_set_backup_config_rejects_absolute_path(admin_client: AsyncClient):
    resp = await admin_client.put(
        "/api/admin/backup/config",
        json={"enabled": True, "destination_path": "/etc", "retention_count": 3},
    )
    assert resp.status_code == 400
    assert (
        "within /app/backups" in resp.json()["detail"]
        or "relative to /app/backups" in resp.json()["detail"]
    )


async def test_admin_set_backup_config_rejects_traversal(admin_client: AsyncClient):
    resp = await admin_client.put(
        "/api/admin/backup/config",
        json={"enabled": True, "destination_path": "../secrets", "retention_count": 3},
    )
    assert resp.status_code == 400
    assert "traversal" in resp.json()["detail"]


# ── Backup read-back (#728, IS-252): pg_restore --list, never a restore ───────


async def _make_backup_log(
    db: AsyncSession,
    *,
    destination: str | None,
    remote_destination: str | None = None,
    audio_archive_path: str | None = None,
    media_archive_path: str | None = None,
    status=None,
    size_bytes: int = 123,
):
    from app.models.backup_log import BackupLog, BackupStatus

    log = BackupLog(
        status=status or BackupStatus.success,
        destination=destination,
        remote_destination=remote_destination,
        audio_archive_path=audio_archive_path,
        media_archive_path=media_archive_path,
        size_bytes=size_bytes,
    )
    db.add(log)
    await db.flush()
    await db.refresh(log)
    return log


async def test_admin_backup_verify_requires_admin(gm_client: AsyncClient):
    resp = await gm_client.post("/api/admin/backup/verify")
    assert resp.status_code == 403


async def test_admin_backup_verify_requires_auth(anon_client: AsyncClient):
    resp = await anon_client.post("/api/admin/backup/verify")
    assert resp.status_code == 401


async def test_admin_backup_verify_no_backups_recorded(admin_client: AsyncClient):
    resp = await admin_client.post("/api/admin/backup/verify")
    assert resp.status_code == 200
    data = resp.json()
    assert data["verified"] is False
    assert data["path"] is None
    assert "No successful backup" in data["detail"]


async def test_admin_backup_verify_missing_file(
    admin_client: AsyncClient, db: AsyncSession
):
    """The row exists but the archive it points to does not — reported, not raised."""
    from app.services.backup_path_service import get_backup_root

    missing_path = get_backup_root() / "unit-tests-verify" / "does-not-exist.dump"
    await _make_backup_log(db, destination=str(missing_path))

    resp = await admin_client.post("/api/admin/backup/verify")
    assert resp.status_code == 200
    data = resp.json()
    assert data["verified"] is False
    assert data["path"] is None
    assert "No local copy" in data["detail"]


async def test_admin_backup_verify_a_shipped_row_from_before_753_is_reported(
    admin_client: AsyncClient, db: AsyncSession
):
    """A shipped backup recorded before #753 has only its remote — the local
    path was written over, and the migration moved the remote into its own
    column. Reported as having no local copy recorded, not raised, not guessed."""
    await _make_backup_log(
        db, destination=None, remote_destination="s3-backups:my-bucket/questboard"
    )

    resp = await admin_client.post("/api/admin/backup/verify")
    assert resp.status_code == 200
    data = resp.json()
    assert data["verified"] is False
    assert data["path"] is None
    assert "No local copy of this backup was recorded" in data["detail"]
    assert "off-host copy was not checked" in data["detail"]
    # The remote is not a path and never reaches the reply as one.
    assert "s3-backups" not in data["detail"]


async def test_admin_backup_verify_a_remote_spec_left_in_destination_is_not_opened(
    admin_client: AsyncClient, db: AsyncSession
):
    """Belt and braces: a row still carrying a remote spec in ``destination``
    (a database restored from before the migration and read before it runs)
    is refused by the containment check rather than treated as a file."""
    await _make_backup_log(db, destination="s3-backups:my-bucket/questboard")

    with patch("subprocess.run") as run:
        resp = await admin_client.post("/api/admin/backup/verify")

    assert resp.status_code == 200
    data = resp.json()
    assert data["verified"] is False
    assert data["path"] is None
    assert "No local copy" in data["detail"]
    run.assert_not_called()


async def test_admin_backup_verify_reads_a_shipped_backup_from_its_local_path(
    admin_client: AsyncClient, db: AsyncSession
):
    """The case #753 is about: shipped off-host, and still read back locally."""
    from app.services.backup_path_service import get_backup_root

    real_dir = get_backup_root() / "unit-tests-verify"
    real_dir.mkdir(parents=True, exist_ok=True)
    real_path = real_dir / "shipped.dump"
    real_path.write_bytes(b"shipped-and-kept")
    await _make_backup_log(
        db,
        destination=str(real_path),
        remote_destination="s3-backups:my-bucket/questboard",
    )

    class Result:
        returncode = 0
        stdout = b"111; 1259 24576 TABLE public campaigns postgres\n"
        stderr = b""

    with (
        patch("shutil.which", return_value="/usr/bin/pg_restore"),
        patch("subprocess.run", return_value=Result()) as run,
    ):
        resp = await admin_client.post("/api/admin/backup/verify")

    data = resp.json()
    assert data["verified"] is True
    assert data["path"] == str(real_path)
    assert run.call_args_list[0].args[0] == ["pg_restore", "--list", str(real_path)]


async def test_admin_backup_logs_carry_both_the_local_path_and_the_remote(
    admin_client: AsyncClient, db: AsyncSession
):
    await _make_backup_log(
        db,
        destination="/app/backups/questboard_20260923T030000Z.dump",
        remote_destination="s3-backups:my-bucket/questboard",
    )
    await _make_backup_log(
        db, destination=None, remote_destination="s3-backups:my-bucket/questboard"
    )

    resp = await admin_client.get("/api/admin/backup/logs")
    assert resp.status_code == 200
    pairs = {(r["destination"], r["remote_destination"]) for r in resp.json()}
    assert (
        "/app/backups/questboard_20260923T030000Z.dump",
        "s3-backups:my-bucket/questboard",
    ) in pairs
    assert (None, "s3-backups:my-bucket/questboard") in pairs


async def test_admin_backup_logs_carry_the_audio_archive_s_path(
    admin_client: AsyncClient, db: AsyncSession
):
    await _make_backup_log(
        db,
        destination="/app/backups/questboard_20260923T030000Z.dump",
        audio_archive_path="/app/backups/questboard_audio_20260923T030000Z.tar.gz",
    )
    await _make_backup_log(db, destination="/app/backups/no-audio.dump")

    resp = await admin_client.get("/api/admin/backup/logs")
    assert resp.status_code == 200
    paths = {r["destination"]: r["audio_archive_path"] for r in resp.json()}
    assert (
        paths["/app/backups/questboard_20260923T030000Z.dump"]
        == "/app/backups/questboard_audio_20260923T030000Z.tar.gz"
    )
    assert paths["/app/backups/no-audio.dump"] is None


async def test_admin_backup_verify_pg_restore_not_installed(
    admin_client: AsyncClient, db: AsyncSession
):
    from app.services.backup_path_service import get_backup_root

    real_dir = get_backup_root() / "unit-tests-verify"
    real_dir.mkdir(parents=True, exist_ok=True)
    real_path = real_dir / "present.dump"
    real_path.write_bytes(b"not-a-real-archive")
    await _make_backup_log(db, destination=str(real_path))

    with patch("shutil.which", return_value=None):
        resp = await admin_client.post("/api/admin/backup/verify")

    assert resp.status_code == 200
    data = resp.json()
    assert data["verified"] is False
    assert data["path"] is None
    assert data["size_bytes"] == len(b"not-a-real-archive")
    assert "not installed" in data["detail"]


async def test_admin_backup_verify_reports_truncated_archive(
    admin_client: AsyncClient, db: AsyncSession
):
    from app.services.backup_path_service import get_backup_root

    real_dir = get_backup_root() / "unit-tests-verify"
    real_dir.mkdir(parents=True, exist_ok=True)
    real_path = real_dir / "truncated.dump"
    real_path.write_bytes(b"truncated-archive-bytes")
    await _make_backup_log(db, destination=str(real_path))

    class Result:
        returncode = 1
        stdout = b""
        stderr = b"pg_restore: error: unexpected end of file"

    with (
        patch("shutil.which", return_value="/usr/bin/pg_restore"),
        patch("subprocess.run", return_value=Result()),
    ):
        resp = await admin_client.post("/api/admin/backup/verify")

    assert resp.status_code == 200
    data = resp.json()
    assert data["verified"] is False
    assert data["path"] is None
    assert "truncated" in data["detail"] or "corrupted" in data["detail"]
    # Never the raw stderr, and never the real path, in the response.
    assert "unexpected end of file" not in data["detail"]
    assert str(real_path) not in (data["detail"] or "")


async def test_admin_backup_verify_reports_unsupported_version(
    admin_client: AsyncClient, db: AsyncSession
):
    from app.services.backup_path_service import get_backup_root

    real_dir = get_backup_root() / "unit-tests-verify"
    real_dir.mkdir(parents=True, exist_ok=True)
    real_path = real_dir / "future-version.dump"
    real_path.write_bytes(b"archive-from-a-newer-pg-dump")
    await _make_backup_log(db, destination=str(real_path))

    class Result:
        returncode = 1
        stdout = b""
        stderr = b"pg_restore: error: unsupported version (1.16) in file header"

    with (
        patch("shutil.which", return_value="/usr/bin/pg_restore"),
        patch("subprocess.run", return_value=Result()),
    ):
        resp = await admin_client.post("/api/admin/backup/verify")

    data = resp.json()
    assert data["verified"] is False
    assert "newer pg_dump" in data["detail"]


async def test_admin_backup_verify_success(admin_client: AsyncClient, db: AsyncSession):
    from app.services.backup_path_service import get_backup_root

    real_dir = get_backup_root() / "unit-tests-verify"
    real_dir.mkdir(parents=True, exist_ok=True)
    real_path = real_dir / "good.dump"
    real_path.write_bytes(b"a-perfectly-good-archive")
    log = await _make_backup_log(db, destination=str(real_path))

    class Result:
        returncode = 0
        stdout = (
            b";\n"
            b"; Archive created at 2026-09-22 14:02:11 UTC\n"
            b";     dbname: questboard\n"
            b";\n"
            b"111; 1259 24576 TABLE public campaigns postgres\n"
            b"112; 1259 24577 TABLE public sessions postgres\n"
        )
        stderr = b""

    with (
        patch("shutil.which", return_value="/usr/bin/pg_restore"),
        patch("subprocess.run", return_value=Result()) as mock_run,
    ):
        resp = await admin_client.post("/api/admin/backup/verify")

        # Explicit log_id also resolves to the same row (still patched: this
        # only checks the lookup, not a second real pg_restore call).
        resp2 = await admin_client.post(
            "/api/admin/backup/verify", json={"log_id": str(log.id)}
        )

    assert resp.status_code == 200
    data = resp.json()
    assert data["verified"] is True
    assert data["path"] == str(real_path)
    assert data["size_bytes"] == len(b"a-perfectly-good-archive")
    assert data["entries"] == 2
    assert data["detail"] is None

    # No shell, and pg_restore --list against the exact archive path.
    # Then the whole of it unpacked to nowhere: the list alone sits at the front.
    listed, unpacked = mock_run.call_args_list[:2]
    assert listed.args[0] == ["pg_restore", "--list", str(real_path)]
    assert unpacked.args[0] == ["pg_restore", "--file=/dev/null", str(real_path)]
    assert listed.kwargs.get("timeout") and unpacked.kwargs.get("timeout")

    assert resp2.json()["verified"] is True


# ── #795 (3): the audio archive is read back beside the dump ──────────────────


def _write_tar(path, *, member="session-1/1.wav", content=b"wav"):
    import io
    import tarfile

    with tarfile.open(path, "w:gz") as tar:
        info = tarfile.TarInfo(member)
        info.size = len(content)
        tar.addfile(info, io.BytesIO(content))


def _ok_pg_restore_result():
    class Result:
        returncode = 0
        stdout = b";\n111; 1259 24576 TABLE public campaigns postgres\n"
        stderr = b""

    return Result()


async def test_admin_backup_verify_reads_back_the_recorded_audio_archive(
    admin_client: AsyncClient, db: AsyncSession
):
    """A restore helper should not have to derive this name (#795)."""
    from app.services.backup_path_service import get_backup_root

    real_dir = get_backup_root() / "unit-tests-verify-audio"
    real_dir.mkdir(parents=True, exist_ok=True)
    dump_path = real_dir / "good.dump"
    dump_path.write_bytes(b"a-perfectly-good-archive")
    audio_path = real_dir / "good_audio.tar.gz"
    _write_tar(audio_path)

    await _make_backup_log(
        db, destination=str(dump_path), audio_archive_path=str(audio_path)
    )

    with (
        patch("shutil.which", return_value="/usr/bin/pg_restore"),
        patch("subprocess.run", return_value=_ok_pg_restore_result()),
    ):
        resp = await admin_client.post("/api/admin/backup/verify")

    assert resp.status_code == 200
    data = resp.json()
    assert data["verified"] is True
    assert data["audio_archive_path"] == str(audio_path)
    assert data["audio_archive_size_bytes"] == audio_path.stat().st_size
    assert data["audio_archive_files"] == 1
    assert data["audio_archive_detail"] is None


async def test_admin_backup_verify_reads_back_the_recorded_media_archive(
    admin_client: AsyncClient, db: AsyncSession
):
    """§3.2: read back the same way as the audio archive, but never derived —
    there is no naming scheme predating this column."""
    from app.services.backup_path_service import get_backup_root

    real_dir = get_backup_root() / "unit-tests-verify-media"
    real_dir.mkdir(parents=True, exist_ok=True)
    dump_path = real_dir / "good.dump"
    dump_path.write_bytes(b"a-perfectly-good-archive")
    media_path = real_dir / "good_media.tar.gz"
    _write_tar(media_path)

    await _make_backup_log(
        db, destination=str(dump_path), media_archive_path=str(media_path)
    )

    with (
        patch("shutil.which", return_value="/usr/bin/pg_restore"),
        patch("subprocess.run", return_value=_ok_pg_restore_result()),
    ):
        resp = await admin_client.post("/api/admin/backup/verify")

    assert resp.status_code == 200
    data = resp.json()
    assert data["verified"] is True
    assert data["media_archive_path"] == str(media_path)
    assert data["media_archive_size_bytes"] == media_path.stat().st_size
    assert data["media_archive_files"] == 1
    assert data["media_archive_detail"] is None
    # Independent of the audio side, which this row never had.
    assert data["audio_archive_path"] is None
    assert data["audio_archive_detail"] is None


@pytest.mark.parametrize("harm", ["cut short", "damaged", "not gzip data", "one byte"])
async def test_admin_backup_verify_reports_a_broken_side_archive(
    admin_client: AsyncClient, db: AsyncSession, harm: str
):
    """gzip raises EOFError and zlib.error for these, not a TarError: they were
    a 500 rather than an answer."""
    import os

    from app.services.backup_path_service import get_backup_root

    real_dir = get_backup_root() / "unit-tests-verify-broken-side"
    real_dir.mkdir(parents=True, exist_ok=True)
    dump_path = real_dir / "good.dump"
    dump_path.write_bytes(b"dump")
    media_path = real_dir / "broken_media.tar.gz"
    # Letters, so that gzip packs them: random bytes are stored as they are.
    _write_tar(media_path, content=os.urandom(200_000).hex().encode())
    whole = bytearray(media_path.read_bytes())
    half = len(whole) // 2
    if harm == "cut short":
        del whole[half:]
    elif harm == "damaged":
        whole[20:2020] = b"\xff" * 2000
    elif harm == "not gzip data":
        whole[half : half + 2000] = b"\xff" * 2000
    else:
        whole[half] ^= 1
    media_path.write_bytes(whole)
    await _make_backup_log(
        db, destination=str(dump_path), media_archive_path=str(media_path)
    )

    with (
        patch("shutil.which", return_value="/usr/bin/pg_restore"),
        patch("subprocess.run", return_value=_ok_pg_restore_result()),
    ):
        resp = await admin_client.post("/api/admin/backup/verify")

    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["verified"] is True
    assert data["media_archive_path"] is None
    assert data["media_archive_detail"]


async def test_admin_backup_verify_counts_from_the_list_and_stops_when_it_fails(
    admin_client: AsyncClient, db: AsyncSession
):
    from types import SimpleNamespace

    from app.services.backup_path_service import get_backup_root

    real_dir = get_backup_root() / "unit-tests-verify-two-steps"
    real_dir.mkdir(parents=True, exist_ok=True)
    dump_path = real_dir / "good.dump"
    dump_path.write_bytes(b"dump")
    await _make_backup_log(db, destination=str(dump_path))
    listed = SimpleNamespace(returncode=0, stdout=b"111; TABLE a\n", stderr=b"")
    unpacked = SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
    unreadable = SimpleNamespace(returncode=1, stdout=b"", stderr=b"corrupt")

    with (
        patch("shutil.which", return_value="/usr/bin/pg_restore"),
        patch("subprocess.run", side_effect=[listed, unpacked, unreadable]) as run,
    ):
        good = await admin_client.post("/api/admin/backup/verify")
        bad = await admin_client.post("/api/admin/backup/verify")

    assert (good.json()["verified"], good.json()["entries"]) == (True, 1)
    assert bad.json()["verified"] is False
    # What can't be listed isn't unpacked too.
    assert run.call_count == 3


async def test_admin_backup_verify_finds_a_dump_cut_short_after_its_list(
    admin_client: AsyncClient, db: AsyncSession
):
    from types import SimpleNamespace

    from app.services.backup_path_service import get_backup_root

    real_dir = get_backup_root() / "unit-tests-verify-cut"
    real_dir.mkdir(parents=True, exist_ok=True)
    dump_path = real_dir / "cut.dump"
    dump_path.write_bytes(b"dump")
    await _make_backup_log(db, destination=str(dump_path))

    def pg_restore(cmd, **_kwargs):
        if "--list" in cmd:
            return _ok_pg_restore_result()
        return SimpleNamespace(
            returncode=1, stdout=b"", stderr=b"could not read from input file"
        )

    with (
        patch("shutil.which", return_value="/usr/bin/pg_restore"),
        patch("subprocess.run", side_effect=pg_restore),
    ):
        resp = await admin_client.post("/api/admin/backup/verify")

    data = resp.json()
    assert data["verified"] is False
    assert data["detail"]
    assert "input file" not in data["detail"]


async def test_admin_backup_verify_reports_a_missing_recorded_media_archive(
    admin_client: AsyncClient, db: AsyncSession
):
    from app.services.backup_path_service import get_backup_root

    real_dir = get_backup_root() / "unit-tests-verify-media-missing"
    real_dir.mkdir(parents=True, exist_ok=True)
    dump_path = real_dir / "good.dump"
    dump_path.write_bytes(b"dump")
    missing_media = real_dir / "gone_media.tar.gz"

    await _make_backup_log(
        db, destination=str(dump_path), media_archive_path=str(missing_media)
    )

    with (
        patch("shutil.which", return_value="/usr/bin/pg_restore"),
        patch("subprocess.run", return_value=_ok_pg_restore_result()),
    ):
        resp = await admin_client.post("/api/admin/backup/verify")

    data = resp.json()
    assert data["verified"] is True
    assert data["media_archive_path"] is None
    assert "not found" in data["media_archive_detail"]


async def test_admin_backup_verify_never_derives_a_media_archive_for_an_old_row(
    admin_client: AsyncClient, db: AsyncSession
):
    """Unlike audio, a media snapshot did not exist before this column did —
    there is no older naming scheme to reverse-engineer, so a row with no
    recorded path is silent, not "missing"."""
    from app.services.backup_path_service import get_backup_root

    real_dir = get_backup_root() / "unit-tests-verify-media-old-row"
    real_dir.mkdir(parents=True, exist_ok=True)
    dump_path = real_dir / "questboard_20260101T030000Z.dump"
    dump_path.write_bytes(b"dump")
    # A media archive that *would* exist at the audio scheme's derived name,
    # proving it is genuinely never looked for rather than merely missing.
    _write_tar(real_dir / "questboard_media_20260101T030000Z.tar.gz")

    await _make_backup_log(db, destination=str(dump_path))

    with (
        patch("shutil.which", return_value="/usr/bin/pg_restore"),
        patch("subprocess.run", return_value=_ok_pg_restore_result()),
    ):
        resp = await admin_client.post("/api/admin/backup/verify")

    data = resp.json()
    assert data["verified"] is True
    assert data["media_archive_path"] is None
    assert data["media_archive_detail"] is None


async def test_admin_backup_verify_reports_a_missing_recorded_audio_archive(
    admin_client: AsyncClient, db: AsyncSession
):
    """The row says there should be one — a real gap, not "never made"."""
    from app.services.backup_path_service import get_backup_root

    real_dir = get_backup_root() / "unit-tests-verify-audio-missing"
    real_dir.mkdir(parents=True, exist_ok=True)
    dump_path = real_dir / "good.dump"
    dump_path.write_bytes(b"dump")
    missing_audio = real_dir / "gone_audio.tar.gz"

    await _make_backup_log(
        db, destination=str(dump_path), audio_archive_path=str(missing_audio)
    )

    with (
        patch("shutil.which", return_value="/usr/bin/pg_restore"),
        patch("subprocess.run", return_value=_ok_pg_restore_result()),
    ):
        resp = await admin_client.post("/api/admin/backup/verify")

    data = resp.json()
    assert data["verified"] is True  # the dump itself is fine
    assert data["audio_archive_path"] is None
    assert "not found" in data["audio_archive_detail"]


async def test_admin_backup_verify_derives_the_audio_archive_for_an_old_row(
    admin_client: AsyncClient, db: AsyncSession
):
    """A row from before this column existed falls back to the derived name."""
    from app.services.backup_path_service import get_backup_root

    real_dir = get_backup_root() / "unit-tests-verify-audio-derived"
    real_dir.mkdir(parents=True, exist_ok=True)
    dump_path = real_dir / "questboard_20260101T030000Z.dump"
    dump_path.write_bytes(b"dump")
    audio_path = real_dir / "questboard_audio_20260101T030000Z.tar.gz"
    _write_tar(audio_path)

    await _make_backup_log(db, destination=str(dump_path), audio_archive_path=None)

    with (
        patch("shutil.which", return_value="/usr/bin/pg_restore"),
        patch("subprocess.run", return_value=_ok_pg_restore_result()),
    ):
        resp = await admin_client.post("/api/admin/backup/verify")

    data = resp.json()
    assert data["audio_archive_path"] == str(audio_path)
    assert data["audio_archive_files"] == 1
    assert data["audio_archive_detail"] is None


async def test_admin_backup_verify_is_silent_when_no_audio_archive_was_ever_made(
    admin_client: AsyncClient, db: AsyncSession
):
    """The common case: `include_audio` defaults to off (#414). No archive
    was ever made, so there is nothing to report — not an error."""
    from app.services.backup_path_service import get_backup_root

    real_dir = get_backup_root() / "unit-tests-verify-audio-none"
    real_dir.mkdir(parents=True, exist_ok=True)
    dump_path = real_dir / "questboard_20260102T030000Z.dump"
    dump_path.write_bytes(b"dump")

    await _make_backup_log(db, destination=str(dump_path))

    with (
        patch("shutil.which", return_value="/usr/bin/pg_restore"),
        patch("subprocess.run", return_value=_ok_pg_restore_result()),
    ):
        resp = await admin_client.post("/api/admin/backup/verify")

    data = resp.json()
    assert data["audio_archive_path"] is None
    assert data["audio_archive_detail"] is None


async def test_admin_backup_verify_reports_a_corrupt_audio_archive(
    admin_client: AsyncClient, db: AsyncSession
):
    from app.services.backup_path_service import get_backup_root

    real_dir = get_backup_root() / "unit-tests-verify-audio-corrupt"
    real_dir.mkdir(parents=True, exist_ok=True)
    dump_path = real_dir / "good.dump"
    dump_path.write_bytes(b"dump")
    audio_path = real_dir / "bad_audio.tar.gz"
    audio_path.write_bytes(b"not a tar file")

    await _make_backup_log(
        db, destination=str(dump_path), audio_archive_path=str(audio_path)
    )

    with (
        patch("shutil.which", return_value="/usr/bin/pg_restore"),
        patch("subprocess.run", return_value=_ok_pg_restore_result()),
    ):
        resp = await admin_client.post("/api/admin/backup/verify")

    data = resp.json()
    assert data["audio_archive_path"] is None
    assert data["audio_archive_size_bytes"] == len(b"not a tar file")
    assert "could not be read as a tar file" in data["audio_archive_detail"]


async def test_admin_backup_verify_refuses_a_recorded_audio_path_outside_the_backup_root(
    admin_client: AsyncClient, db: AsyncSession, tmp_path
):
    """The same containment guard the dump's own path gets — this value is
    opened as a file too."""
    from app.services.backup_path_service import get_backup_root

    real_dir = get_backup_root() / "unit-tests-verify-audio-outside"
    real_dir.mkdir(parents=True, exist_ok=True)
    dump_path = real_dir / "good.dump"
    dump_path.write_bytes(b"dump")
    outside = tmp_path / "outside_audio.tar.gz"
    outside.write_bytes(b"tar")

    await _make_backup_log(
        db, destination=str(dump_path), audio_archive_path=str(outside)
    )

    with (
        patch("shutil.which", return_value="/usr/bin/pg_restore"),
        patch("subprocess.run", return_value=_ok_pg_restore_result()),
    ):
        resp = await admin_client.post("/api/admin/backup/verify")

    data = resp.json()
    assert data["audio_archive_path"] is None
    assert "not found" in data["audio_archive_detail"]


async def test_admin_backup_verify_unknown_log_id(admin_client: AsyncClient):
    resp = await admin_client.post(
        "/api/admin/backup/verify", json={"log_id": str(uuid.uuid4())}
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["verified"] is False
    assert "that id" in data["detail"]


# ── Summarisation mode: the one-release rollback lever (#334) ────────────────


async def test_summarisation_mode_defaults_to_the_verified_path(admin_client):
    """An operator must have to choose the unchecked path deliberately."""
    resp = await admin_client.get("/api/admin/settings/summarisation")

    assert resp.status_code == 200
    assert resp.json()["mode"] == "beats"


async def test_summarisation_mode_says_what_choosing_prose_costs(admin_client):
    """A setting that silently disables chronology and attribution checking, with
    no explanation, is a trap rather than a lever."""
    body = (await admin_client.get("/api/admin/settings/summarisation")).json()

    assert "verified rather than" in body["description"]
    assert "neither is checked" in body["description"]


async def test_summarisation_mode_round_trips(admin_client):
    assert (
        await admin_client.put(
            "/api/admin/settings/summarisation", json={"mode": "prose"}
        )
    ).status_code == 200

    assert (await admin_client.get("/api/admin/settings/summarisation")).json()[
        "mode"
    ] == "prose"


async def test_an_unknown_summarisation_mode_is_rejected(admin_client):
    resp = await admin_client.put(
        "/api/admin/settings/summarisation", json={"mode": "whatever"}
    )

    assert resp.status_code == 400


# ── Explicit provider selection (#351) ────────────────────────────────────────
#
# Provider used to be guessed from the endpoint URL, which is right for the
# three obvious hosted URLs and wrong for a self-hoster running a gateway on
# their own domain. These cover the field that lets them say so.


async def test_provider_defaults_to_unset_and_reports_the_guess(
    admin_client: AsyncClient,
):
    """An admin who has configured nothing should still see what will be used."""
    await admin_client.put(
        "/api/admin/settings/bot",
        json={"llm_endpoint_url": "https://api.anthropic.com/v1/messages"},
    )
    data = (await admin_client.get("/api/admin/settings/bot")).json()

    assert data["llm_provider"] == ""
    assert data["llm_provider_resolved"] == "anthropic"


async def test_an_explicit_provider_is_stored_and_reported(admin_client: AsyncClient):
    """The case the field exists for: a gateway on a custom domain, which the
    URL guess reads as llama.cpp no matter what is behind it."""
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "llm_endpoint_url": "https://ai.mycompany.example/v1",
            "llm_provider": "anthropic",
        },
    )
    assert resp.status_code == 200
    assert resp.json()["llm_provider"] == "anthropic"
    assert resp.json()["llm_provider_resolved"] == "anthropic"


async def test_a_blank_provider_preserves_the_stored_one(admin_client: AsyncClient):
    """Blank means "preserve" everywhere on this endpoint, and must here too —
    otherwise saving any other field silently clears the provider."""
    await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "llm_endpoint_url": "https://ai.mycompany.example/v1",
            "llm_provider": "openai",
        },
    )
    await admin_client.put("/api/admin/settings/bot", json={"llm_model": "gpt-4o-mini"})

    data = (await admin_client.get("/api/admin/settings/bot")).json()
    assert data["llm_provider"] == "openai"
    assert data["llm_model"] == "gpt-4o-mini"


async def test_auto_clears_the_selection_back_to_guessing(admin_client: AsyncClient):
    """Without a sentinel a selection could be set but never undone, because
    blank already means preserve."""
    await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "llm_endpoint_url": "https://api.openai.com/v1/chat/completions",
            "llm_provider": "anthropic",
        },
    )
    await admin_client.put("/api/admin/settings/bot", json={"llm_provider": "auto"})

    data = (await admin_client.get("/api/admin/settings/bot")).json()
    assert data["llm_provider"] == ""
    # Back to the URL guess, which for this endpoint is openai — not the
    # anthropic that was previously pinned.
    assert data["llm_provider_resolved"] == "openai"


async def test_an_unknown_provider_is_rejected_at_the_form(admin_client: AsyncClient):
    """Rejected here rather than stored: resolve_llm_provider raises on an
    unknown name at generation time, so a typo would otherwise surface hours
    later as every summary failing, with no obvious cause."""
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "llm_endpoint_url": "https://api.openai.com/v1/chat/completions",
            "llm_provider": "anthropc",
        },
    )
    assert resp.status_code == 400
    assert "anthropc" in resp.json()["detail"]
    # The message has to name the way out, not just the mistake.
    assert "auto" in resp.json()["detail"]


async def test_provider_choices_come_from_the_registry(admin_client: AsyncClient):
    """The front end must not hardcode a provider list — adding an adapter
    should not require a matching change in the UI."""
    data = (await admin_client.get("/api/admin/settings/bot")).json()

    assert data["llm_provider_choices"] == [
        "anthropic",
        "llamacpp",
        "ollama",
        "openai",
    ]
    # The bundled server, AssemblyAI (#1150), and the OpenAI wire shape that
    # OpenAI, Groq and any compatible server all select (#128).
    assert data["asr_provider_choices"] == ["assemblyai", "local_whisper", "openai"]


async def test_an_unknown_asr_provider_is_rejected_too(admin_client: AsyncClient):
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "whisper_endpoint_url": "https://whisper.example/v1",
            "asr_provider": "nobody-has-heard-of",
        },
    )
    assert resp.status_code == 400
    assert "nobody-has-heard-of" in resp.json()["detail"]


# ── ASR provider and model (#128) ────────────────────────────────────────────


async def test_the_asr_provider_and_model_round_trip(admin_client: AsyncClient):
    """Both stored in the existing ``whisper_config`` JSON — no migration.

    An existing row has neither key and reads back as blank, which is what an
    upgrade produces and what the sniff then interprets.
    """
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "whisper_endpoint_url": "https://api.groq.com/openai/v1",
            "asr_provider": "openai",
            "asr_model": "whisper-large-v3",
        },
    )
    assert resp.status_code == 200

    data = (await admin_client.get("/api/admin/settings/bot")).json()
    assert data["asr_provider"] == "openai"
    assert data["asr_provider_resolved"] == "openai"
    assert data["asr_model"] == "whisper-large-v3"


async def test_a_blank_asr_model_preserves_the_stored_one(admin_client: AsyncClient):
    """Blank means preserve everywhere on this endpoint, and the model is no
    exception — saving an unrelated field must not silently clear it."""
    await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "whisper_endpoint_url": "https://api.groq.com/openai/v1",
            "asr_model": "whisper-large-v3",
        },
    )
    await admin_client.put("/api/admin/settings/bot", json={"bot_url": ""})

    data = (await admin_client.get("/api/admin/settings/bot")).json()
    assert data["asr_model"] == "whisper-large-v3"


async def test_auto_clears_the_asr_selection_back_to_the_host_sniff(
    admin_client: AsyncClient,
):
    await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "whisper_endpoint_url": "https://api.openai.com/v1",
            "asr_provider": "local_whisper",
        },
    )
    await admin_client.put("/api/admin/settings/bot", json={"asr_provider": "auto"})

    data = (await admin_client.get("/api/admin/settings/bot")).json()
    assert data["asr_provider"] == ""
    assert data["asr_provider_resolved"] == "openai"


async def test_an_unset_provider_on_a_self_hosted_url_still_reads_as_bundled(
    admin_client: AsyncClient,
):
    """The upgrade case: every existing deployment has a URL and no provider,
    and must keep resolving to the server it has been using all along."""
    await admin_client.put(
        "/api/admin/settings/bot",
        json={"whisper_endpoint_url": "http://whisper.lan:9000"},
    )

    data = (await admin_client.get("/api/admin/settings/bot")).json()
    assert data["asr_provider"] == ""
    assert data["asr_provider_resolved"] == "local_whisper"


async def test_an_openai_endpoint_with_no_model_and_no_default_is_rejected(
    admin_client: AsyncClient,
):
    """Caught while the operator is looking at the field, not hours later in a
    Celery worker with the recording already made."""
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "whisper_endpoint_url": "https://asr.example.test/v1",
            "asr_provider": "openai",
        },
    )

    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert "transcription model" in detail
    assert "Admin → AI models" in detail


async def test_a_known_host_needs_no_model_because_it_has_a_default(
    admin_client: AsyncClient,
):
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "whisper_endpoint_url": "https://api.openai.com/v1",
            "asr_provider": "openai",
        },
    )

    assert resp.status_code == 200
    assert resp.json()["asr_model"] == ""


async def test_the_test_button_speaks_the_configured_provider_s_dialect(
    admin_client: AsyncClient, db: AsyncSession
):
    """It used to build the bundled server's request by hand.

    That tested a wire format rather than a configuration: on an
    OpenAI-compatible endpoint ``POST /transcribe`` 404s, so the button would
    have reported "unreachable" for a service that works. Same mistake #488
    fixed on the LLM side — a Test button is worth having only if it makes the
    call the product makes.
    """
    from tests.conformance.stubs import OpenAiTranscriptionFake, install_transport

    await settings_service.set_setting(
        db,
        settings_service.KEY_WHISPER,
        {
            "endpoint_url": "https://api.groq.com/openai/v1",
            "api_key": "gsk-test",
            "provider": "openai",
            "model": "",
        },
    )

    fake = OpenAiTranscriptionFake()
    with pytest.MonkeyPatch.context() as monkeypatch:
        install_transport(monkeypatch, fake.handler)
        resp = await admin_client.post("/api/admin/settings/whisper/test")

    body = resp.json()
    assert body["ok"] is True
    assert body["provider"] == "openai"
    # No gaps: this adapter measures word spans and takes vocabulary hints, so
    # the panel has nothing to warn about (#358).
    assert body["gaps"] == []
    assert fake.last_request.url.endswith("/openai/v1/audio/transcriptions")
    # A second of real silence, through the adapter's own submit path.
    assert fake.last_request.files["file"]["size"] > 0
    assert fake.last_request.fields["model"] == "whisper-large-v3-turbo"


async def test_admin_bot_identity_reply_that_is_not_json(
    admin_client: AsyncClient, db: AsyncSession
):
    db.add(
        AppSetting(key=settings_service.KEY_BOT_URL, value={"url": "http://bot:8080"})
    )
    await db.flush()

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.side_effect = ValueError("not json")
    mock_instance = MagicMock()
    mock_instance.__aenter__ = AsyncMock(return_value=mock_instance)
    mock_instance.__aexit__ = AsyncMock(return_value=None)
    mock_instance.get = AsyncMock(return_value=mock_response)

    with patch("httpx.AsyncClient", return_value=mock_instance):
        resp = await admin_client.get("/api/admin/settings/bot/identity")

    assert resp.status_code == 200
    assert resp.json()["reachable"] is False


async def test_the_system_user_cannot_be_made_an_administrator(
    admin_client: AsyncClient, db: AsyncSession
):
    system = User(
        oidc_sub=f"sys-{uuid.uuid4()}",
        oidc_issuer="system",
        display_name="Deleted user",
        email="",
        is_system=True,
    )
    db.add(system)
    await db.flush()

    resp = await admin_client.patch(f"/api/admin/users/{system.id}/admin?is_admin=true")
    assert resp.status_code == 400
