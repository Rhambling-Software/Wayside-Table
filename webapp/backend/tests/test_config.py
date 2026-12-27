"""Tests for startup validation of placeholder and weak secrets."""

import pytest
from pydantic import ValidationError

from app.config import Settings

VALID_SECRET = "0123456789abcdef0123456789abcdef"
VALID_DB_URL = "postgresql+asyncpg://questboard:s3cure-pass@db:5432/questboard"


def _settings(**overrides) -> Settings:
    kwargs = {
        "secret_key": VALID_SECRET,
        "database_url": VALID_DB_URL,
        "database_migrate_url": VALID_DB_URL,
        "oidc_discovery_url": "https://oidc.example.test/.well-known/openid-configuration",
        "oidc_client_id": "client-id",
        "oidc_client_secret": "client-secret",
        "oidc_redirect_uri": "http://localhost:8000/auth/callback",
    }
    kwargs.update(overrides)
    return Settings(**kwargs)


# ── SECRET_KEY ────────────────────────────────────────────────────────────────


def test_secret_key_accepts_a_strong_value():
    assert _settings().secret_key == VALID_SECRET


def test_secret_key_rejects_the_env_example_placeholder():
    with pytest.raises(ValidationError) as exc:
        _settings(secret_key="replace-with-openssl-rand-hex-32")
    assert "SECRET_KEY" in str(exc.value)
    assert "openssl rand -hex 32" in str(exc.value)


def test_secret_key_rejects_short_values():
    with pytest.raises(ValidationError) as exc:
        _settings(secret_key="too-short")
    assert "at least 32 characters" in str(exc.value)


# ── DATABASE_URL / DATABASE_MIGRATE_URL ───────────────────────────────────────


def test_database_url_accepts_a_real_password():
    assert _settings().database_url == VALID_DB_URL


def test_database_url_rejects_the_placeholder_password():
    with pytest.raises(ValidationError) as exc:
        _settings(
            database_url="postgresql+asyncpg://questboard:changeme@db:5432/questboard"
        )
    assert "DATABASE_URL" in str(exc.value)
    assert "changeme" in str(exc.value)


def test_database_migrate_url_rejects_the_placeholder_password():
    with pytest.raises(ValidationError) as exc:
        _settings(
            database_migrate_url=(
                "postgresql+asyncpg://questboard_migrate:changeme_migrate@db:5432/questboard"
            )
        )
    assert "DATABASE_MIGRATE_URL" in str(exc.value)


def test_database_url_password_check_parses_the_url():
    """A password-shaped substring elsewhere in the URL must not trip the check."""
    url = "postgresql+asyncpg://questboard:s3cure@db:5432/changeme"
    assert _settings(database_url=url).database_url == url


# ── BOT_API_KEY ───────────────────────────────────────────────────────────────


def test_bot_api_key_allows_empty_meaning_bot_not_configured():
    assert _settings(bot_api_key="").bot_api_key == ""


def test_bot_api_key_accepts_a_strong_value():
    key = "a" * 32
    assert _settings(bot_api_key=key).bot_api_key == key


def test_bot_api_key_rejects_placeholder():
    with pytest.raises(ValidationError) as exc:
        _settings(bot_api_key="replace-with-openssl-rand-hex-32")
    assert "BOT_API_KEY" in str(exc.value)


def test_bot_api_key_rejects_short_values_when_set():
    with pytest.raises(ValidationError) as exc:
        _settings(bot_api_key="short-key")
    assert "at least 16 characters" in str(exc.value)


async def test_bot_auth_is_fail_closed_when_no_key_is_configured(
    anon_client, monkeypatch
):
    """Empty BOT_API_KEY must reject bot requests, not bypass auth."""
    monkeypatch.delenv("BOT_API_KEY", raising=False)
    resp = await anon_client.get(
        "/api/bot/sessions/upcoming",
        headers={"X-Bot-Key": ""},
    )
    assert resp.status_code == 401


# ── SIGN_IN (#1148) ───────────────────────────────────────────────────────────

NO_PROVIDER = {
    "oidc_discovery_url": "",
    "oidc_client_id": "",
    "oidc_client_secret": "",
    "oidc_redirect_uri": "",
}


@pytest.mark.parametrize(
    "given, provider, email",
    [
        ({}, True, False),
        (NO_PROVIDER, False, True),
        ({"sign_in": "Both"}, True, True),
        ({"sign_in": "email"}, False, True),
        ({"sign_in": "email", **NO_PROVIDER}, False, True),
        ({"sign_in": " provider "}, True, False),
    ],
)
def test_sign_in_follows_what_is_set(given, provider, email):
    settings = _settings(**given)
    assert settings.signs_in_with_provider is provider
    assert settings.signs_in_with_email is email


@pytest.mark.parametrize("way", ["provider", "both", ""])
def test_a_half_set_provider_does_not_start(way):
    # Unset, a provider with one value missing is a mistake, not a choice of
    # codes: the server must not quietly open another way in.
    with pytest.raises(ValidationError, match="needs OIDC_CLIENT_SECRET"):
        _settings(sign_in=way, oidc_client_secret="")


def test_an_unknown_way_in_does_not_start():
    with pytest.raises(ValidationError, match="must be provider, email or both"):
        _settings(sign_in="passkey")
