"""Application configuration.

Settings are loaded from environment variables (or a .env file in the
working directory).  pydantic-settings performs type coercion and
validation automatically.  The module exposes a single cached singleton
`settings` that should be imported everywhere.
"""

from functools import lru_cache

from pydantic import ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Values shipped in .env.example.  A deployment that copies the template and
# misses one of these must fail to boot rather than run on guessable secrets.
_SECRET_KEY_PLACEHOLDER = "replace-with-openssl-rand-hex-32"
_PLACEHOLDER_DB_PASSWORDS = {"changeme", "changeme_migrate"}
_PLACEHOLDER_BOT_API_KEYS = {"replace-with-openssl-rand-hex-32", "changeme"}

_SECRET_KEY_MIN_LENGTH = 32
_BOT_API_KEY_MIN_LENGTH = 16

_GENERATE_HINT = "Generate one with: openssl rand -hex 32"


def _database_password(url: str) -> str | None:
    """Return the password component of a SQLAlchemy database URL, if any."""
    from sqlalchemy.engine import make_url

    try:
        return make_url(url).password
    except Exception:
        return None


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

    # ── Off-host backups ───────────────────────────────────────────────────────
    # Path to an rclone config file, if the operator mounts one (#414). The
    # remote itself is an admin setting; the *credentials* stay here, in
    # rclone's own file, so Quest Board never becomes another place a storage
    # key can leak from. Blank uses rclone's own defaults, which includes its
    # RCLONE_CONFIG_* environment variables — the natural choice for Compose.
    rclone_config_path: str = ""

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

    # ── Bot event stream ──────────────────────────────────────────────────────
    # How many events the durable bot stream retains (#415). A bot that is down
    # long enough for its unread events to be trimmed loses them outright —
    # there is no catch-up once they are gone.
    #
    # 10,000 was chosen for a single self-hosted group and never revisited for
    # multi-tenant volume, where every tenant's events share this one stream.
    # Sizing it is a deployment question, not a code constant, so it is settable
    # here; `bot_events_trimmed_unread_total` reports whether the value in use
    # is actually big enough rather than leaving it to guesswork.
    bot_events_maxlen: int = 10000

    # ── Provider concurrency caps (#356) ──────────────────────────────────────
    # How many requests Quest Board will have in flight against the configured
    # LLM / ASR endpoint at once. Unset (the default) uses the figure the
    # provider adapter declares — Ollama 1, llama.cpp 2, the bundled WhisperX
    # server 1, and no cap at all for Anthropic/OpenAI, which police themselves
    # with a published rate limit.
    #
    # These are ops config, deliberately env vars rather than admin settings:
    # the right number is a fact about how the operator started their inference
    # server (`--parallel N`, `OLLAMA_NUM_PARALLEL`, how many ASR replicas sit
    # behind the URL), and it must be knowable before the app can talk to
    # anything. Same reasoning as RESTART_POLICY.
    #
    # 0 or a negative value is treated as unset rather than as "no concurrency
    # at all", which would wedge the pipeline outright; see
    # app.services.provider_slots.resolve_limit.
    qb_llm_concurrency_limit: int | None = None
    qb_asr_concurrency_limit: int | None = None

    # ── Error reporting (optional) ────────────────────────────────────────────
    # When set, app/main.py initializes sentry-sdk (with its Celery + FastAPI
    # integrations) at startup. Left empty by default — the app boots and runs
    # identically with no Sentry involvement at all when unset.
    sentry_dsn: str = ""

    # ── Secret strength ────────────────────────────────────────────────────────

    @field_validator("secret_key")
    @classmethod
    def validate_secret_key(cls, v: str) -> str:
        # SECRET_KEY signs sessions AND derives the AES-GCM key that encrypts
        # every credential in the settings table (app/crypto.py).
        if v.strip() == _SECRET_KEY_PLACEHOLDER:
            raise ValueError(
                f"SECRET_KEY is still the .env.example placeholder. {_GENERATE_HINT}"
            )
        if len(v) < _SECRET_KEY_MIN_LENGTH:
            raise ValueError(
                f"SECRET_KEY must be at least {_SECRET_KEY_MIN_LENGTH} characters. "
                f"{_GENERATE_HINT}"
            )
        return v

    @field_validator("database_url", "database_migrate_url")
    @classmethod
    def validate_database_url(cls, v: str, info: ValidationInfo) -> str:
        password = _database_password(v)
        if password in _PLACEHOLDER_DB_PASSWORDS:
            env_var = (info.field_name or "database_url").upper()
            raise ValueError(
                f"{env_var} still uses the .env.example placeholder password "
                f"'{password}'. Set a strong POSTGRES_PASSWORD / "
                f"POSTGRES_MIGRATE_PASSWORD and update {env_var} to match."
            )
        return v

    @field_validator("bot_api_key")
    @classmethod
    def validate_bot_api_key(cls, v: str) -> str:
        # Empty means "bot not configured": require_bot_auth rejects every
        # request when no key is stored, so this stays fail-closed.
        if not v:
            return v
        if v.strip() in _PLACEHOLDER_BOT_API_KEYS:
            raise ValueError(
                f"BOT_API_KEY is a known placeholder value. {_GENERATE_HINT}"
            )
        if len(v) < _BOT_API_KEY_MIN_LENGTH:
            raise ValueError(
                f"BOT_API_KEY must be at least {_BOT_API_KEY_MIN_LENGTH} characters "
                f"when set. {_GENERATE_HINT}"
            )
        return v


@lru_cache
def get_settings() -> Settings:
    """Return the cached Settings singleton.

    The @lru_cache ensures the .env file is only parsed once per process.
    Call get_settings.cache_clear() in tests to force re-reads.
    """
    return Settings()


# Module-level singleton — import this everywhere instead of calling get_settings().
settings = get_settings()
