"""Application configuration.

Settings are loaded from environment variables (or a .env file in the
working directory).  pydantic-settings performs type coercion and
validation automatically.  The module exposes a single cached singleton
`settings` that should be imported everywhere.
"""

from functools import lru_cache

from pydantic import AnyHttpUrl, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All application settings, sourced from environment variables.

    See .env.example for required and optional variables.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ── Application ────────────────────────────────────────────────────────────
    app_url: str = "http://localhost:8000"
    secret_key: str
    invite_code: str = ""

    # ── Database ───────────────────────────────────────────────────────────────
    database_url: str  # postgresql+asyncpg://... (used by the app)
    database_migrate_url: str  # postgresql+asyncpg://... (used by Alembic)

    # ── Redis ──────────────────────────────────────────────────────────────────
    redis_url: str = "redis://redis:6379/0"

    # ── OIDC ───────────────────────────────────────────────────────────────────
    oidc_discovery_url: str
    oidc_client_id: str
    oidc_client_secret: str
    oidc_redirect_uri: str

    # ── Notifications ──────────────────────────────────────────────────────────
    default_discord_webhook_url: str = ""

    # ── Bot integration ────────────────────────────────────────────────────────
    # URL of the questboard-bot HTTP server. When set, campaigns with guild_id
    # configured will route notifications to the bot instead of the webhook.
    questboard_bot_url: str = ""
    # Shared secret sent as X-Bot-Key in outbound calls from Quest Board to the bot.
    # In a co-hosted deployment both sides read this from the same .env file.
    bot_api_key: str = ""
    # Self-hosted compatibility flag for admin-configured outbound bot/AI endpoints.
    # When false, private-network IPs remain blocked to reduce SSRF risk.
    allow_private_service_urls: bool = False
    # Additional trusted single-label hostnames for internal services, comma-separated.
    # Example: "qwen35,whisperbox,botlab"
    trusted_internal_service_hosts: str = ""

    # ── Celery ─────────────────────────────────────────────────────────────────
    celery_broker_url: str = "redis://redis:6379/1"
    celery_result_backend: str = "redis://redis:6379/2"

    # ── Audio pipeline ─────────────────────────────────────────────────────────
    # Shared volume path — must match the bot's AUDIO_TEMP_DIR mount.
    audio_temp_dir: str = "/tmp/questboard-audio"

    # ── Media storage ──────────────────────────────────────────────────────────
    # Filesystem root for uploaded images. Served at MEDIA_URL by the backend.
    media_root: str = "/app/media"
    # URL prefix at which /media/ files are publicly reachable.
    # Must end with a slash. In production this is proxied by nginx.
    media_url: str = "/media/"
    # Maximum upload size in bytes (default 8 MB).
    media_max_upload_bytes: int = 8 * 1024 * 1024

    # ── Session ────────────────────────────────────────────────────────────────
    session_ttl_seconds: int = 8 * 3600  # 8 hours
    metrics_token: str = ""


@lru_cache
def get_settings() -> Settings:
    """Return the cached Settings singleton.

    The @lru_cache ensures the .env file is only parsed once per process.
    Call get_settings.cache_clear() in tests to force re-reads.
    """
    return Settings()


# Module-level singleton — import this everywhere instead of calling get_settings().
settings = get_settings()
