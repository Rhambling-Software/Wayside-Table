"""Tests for bot Settings defaults."""

from questboard_bot.config import Settings


def test_http_host_defaults_to_loopback(monkeypatch):
    """Secure-by-default: bind to 127.0.0.1 unless HTTP_HOST overrides it
    (docker-compose.yml sets HTTP_HOST=0.0.0.0 for the containerized bot)."""
    monkeypatch.delenv("HTTP_HOST", raising=False)
    settings = Settings(_env_file=None, bot_api_key="test-key")
    assert settings.http_host == "127.0.0.1"


def test_http_host_can_be_overridden_by_env(monkeypatch):
    monkeypatch.setenv("HTTP_HOST", "0.0.0.0")
    settings = Settings(_env_file=None, bot_api_key="test-key")
    assert settings.http_host == "0.0.0.0"
