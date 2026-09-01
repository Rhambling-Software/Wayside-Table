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


async def test_admin_notification_settings_non_admin_forbidden(gm_client: AsyncClient):
    resp = await gm_client.get("/api/admin/settings/notifications")
    assert resp.status_code == 403


# ── Bot settings ───────────────────────────────────────────────────────────────


async def test_admin_get_bot_settings(admin_client: AsyncClient):
    resp = await admin_client.get("/api/admin/settings/bot")
    assert resp.status_code == 200
    data = resp.json()
    assert "bot_token_configured" in data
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


# ── Test notify ────────────────────────────────────────────────────────────────


async def test_admin_test_notify_publishes_redis_event(admin_client: AsyncClient):
    with patch(
        "app.services.bot_pubsub.publish_bot_event_async", new_callable=AsyncMock
    ) as mock_publish:
        resp = await admin_client.post(
            "/api/admin/settings/bot/test-notify",
            json={"guild_id": "g1", "channel_id": "c1"},
        )

    assert resp.status_code == 200
    assert resp.json()["ok"] is True
    mock_publish.assert_awaited_once()
    assert mock_publish.await_args.args[0]["event_type"] == "test"


async def test_admin_test_notify_non_admin_forbidden(gm_client: AsyncClient):
    resp = await gm_client.post(
        "/api/admin/settings/bot/test-notify",
        json={"guild_id": "g1", "channel_id": "c1"},
    )
    assert resp.status_code == 403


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


@patch("app.tasks.reminder_tasks.send_test_email")
async def test_admin_send_test_email_success(
    mock_task, admin_client: AsyncClient, db: AsyncSession
):
    mock_task.delay = lambda *a, **kw: None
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
    assert resp.status_code == 202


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


async def test_admin_restore_audio(
    admin_client: AsyncClient,
    campaign: Campaign,
    db: AsyncSession,
    gm_user: User,
):
    s = Session(
        campaign_id=campaign.id,
        title="Trashed",
        scheduling_mode=SchedulingMode.direct,
        status=SessionStatus.completed,
        created_by=gm_user.id,
        audio_file_path="/tmp/questboard-audio-test/t.mp3",
        audio_processing_status=AudioProcessingStatus.trashed,
    )
    db.add(s)
    await db.flush()

    resp = await admin_client.post(f"/api/admin/sessions/{s.id}/audio/restore")
    assert resp.status_code == 200


async def test_admin_restore_audio_wrong_status(
    admin_client: AsyncClient,
    campaign: Campaign,
    ready_audio_session: Session,
):
    resp = await admin_client.post(
        f"/api/admin/sessions/{ready_audio_session.id}/audio/restore"
    )
    assert resp.status_code == 409


@patch("app.tasks.reminder_tasks.process_audio")
async def test_admin_retry_audio(
    mock_task,
    admin_client: AsyncClient,
    campaign: Campaign,
    failed_audio_session: Session,
    db: AsyncSession,
):
    mock_task.delay = lambda *a, **kw: None
    audio_dir = Path(settings.audio_temp_dir) / str(failed_audio_session.id)
    audio_dir.mkdir(parents=True, exist_ok=True)
    failed_audio_session.audio_file_path = str(audio_dir)
    await db.flush()
    resp = await admin_client.post(
        f"/api/admin/sessions/{failed_audio_session.id}/audio/retry"
    )
    assert resp.status_code == 202


@patch("app.tasks.reminder_tasks.process_audio")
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
    assert "Stored audio path is invalid" in resp.json()["detail"]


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
    assert data["whisper_provider_choices"] == ["local_whisper"]


async def test_an_unknown_asr_provider_is_rejected_too(admin_client: AsyncClient):
    resp = await admin_client.put(
        "/api/admin/settings/bot",
        json={
            "whisper_endpoint_url": "https://whisper.example/v1",
            "whisper_provider": "assemblyai",
        },
    )
    assert resp.status_code == 400
    assert "assemblyai" in resp.json()["detail"]
