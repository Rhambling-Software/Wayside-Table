"""Application settings business logic.

Provides a generic key/value store (backed by the app_settings table) and
typed helpers for specific settings like SMTP config and the global Discord
webhook fallback URL.

Sensitive keys (those containing passwords or API keys) are stored encrypted
via app.crypto.  The encryption is transparent to callers — get_setting /
set_setting handle it automatically for keys in _ENCRYPTED_KEYS.
"""

import os
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.services.backup_path_service import normalize_backup_destination
from app.services.url_policy_service import normalize_service_url
from app.crypto import decrypt_setting, encrypt_setting
from app.models.app_setting import AppSetting

# ── Setting keys ───────────────────────────────────────────────────────────────

KEY_SMTP = "smtp_config"
KEY_DISCORD_WEBHOOK = "default_discord_webhook"
KEY_BOT_TOKEN = "discord_bot_token"
KEY_WHISPER = "whisper_config"
KEY_LLM = "llm_config"
KEY_BOT_API_KEY = "bot_api_key"
KEY_BOT_URL = "bot_url"
KEY_AUDIO_TRASH_RETENTION_DAYS = "audio_trash_retention_days"
KEY_BACKUP_CONFIG = "backup_config"
KEY_LORE_PIPELINE_MODE = "lore_pipeline_mode"
KEY_VAD = "vad_config"
KEY_AUDIT_LOG_RETENTION_YEARS = "audit_log_retention_years"

LORE_PIPELINE_MULTI_PASS = "multi_pass"
LORE_PIPELINE_SINGLE_PASS = "single_pass"

# Keys whose values contain secrets and must be stored encrypted at rest.
_ENCRYPTED_KEYS = {
    KEY_SMTP,  # contains smtp password
    KEY_WHISPER,  # contains api_key
    KEY_LLM,  # contains api_key
    KEY_BOT_API_KEY,  # the bot authentication key
    KEY_BOT_TOKEN,  # discord bot token
}

_DEFAULT_AUDIO_TRASH_RETENTION_DAYS = 7
_DEFAULT_BACKUP_DESTINATION = "/app/backups"
_DEFAULT_BACKUP_RETENTION_COUNT = 5
_DEFAULT_AUDIT_LOG_RETENTION_YEARS = 2

# VAD (voice-activity-detection) silence trimming defaults.  Disabled by default
# so the transcribe path is byte-identical to the untrimmed behaviour until an
# admin opts in.
VAD_DEFAULT_ENABLED = False
VAD_DEFAULT_MIN_SILENCE_MS = 2000
VAD_DEFAULT_NOISE_FLOOR_DB = -30
_ALLOWED_BOT_INTERNAL_HOSTS = {"bot"}
_ALLOWED_AI_INTERNAL_HOSTS = {"whisper", "ollama", "llamacpp"}


def _configured_trusted_internal_hosts() -> set[str]:
    return {
        host.strip().lower()
        for host in settings.trusted_internal_service_hosts.split(",")
        if host.strip()
    }


def allowed_bot_internal_hosts() -> set[str]:
    return _ALLOWED_BOT_INTERNAL_HOSTS | _configured_trusted_internal_hosts()


def allowed_ai_internal_hosts() -> set[str]:
    return _ALLOWED_AI_INTERNAL_HOSTS | _configured_trusted_internal_hosts()


# ── Generic get/set ────────────────────────────────────────────────────────────


async def get_setting(db: AsyncSession, key: str) -> dict | None:
    """Return the decrypted JSON value for a key, or None if not set.

    Sensitive keys (in _ENCRYPTED_KEYS) are decrypted transparently.
    Plaintext rows written before encryption was introduced are returned as-is.
    """
    result = await db.execute(select(AppSetting).where(AppSetting.key == key))
    row = result.scalar_one_or_none()
    if row is None:
        return None
    value = row.value
    if key in _ENCRYPTED_KEYS:
        value = decrypt_setting(value)
    return value


async def set_setting(db: AsyncSession, key: str, value: dict | None) -> AppSetting:
    """Upsert a key/value setting, encrypting sensitive keys at rest."""
    from datetime import datetime, timezone

    stored_value = (
        encrypt_setting(value)
        if (key in _ENCRYPTED_KEYS and value is not None)
        else value
    )

    result = await db.execute(select(AppSetting).where(AppSetting.key == key))
    setting = result.scalar_one_or_none()
    if setting is None:
        setting = AppSetting(key=key, value=stored_value)
        db.add(setting)
    else:
        setting.value = stored_value
        setting.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(setting)
    return setting


# ── Typed helpers ──────────────────────────────────────────────────────────────


@dataclass
class SmtpConfig:
    host: str
    port: int
    username: str
    password: str
    from_address: str
    use_tls: bool = True


async def get_smtp_config(db: AsyncSession) -> SmtpConfig | None:
    """Return SMTP config from the database, or None if not configured."""
    value = await get_setting(db, KEY_SMTP)
    if not value or not value.get("host"):
        return None
    return SmtpConfig(
        host=value["host"],
        port=int(value.get("port", 587)),
        username=value.get("username", ""),
        password=value.get("password", ""),
        from_address=value.get("from_address", ""),
        use_tls=bool(value.get("use_tls", True)),
    )


@dataclass
class WhisperConfig:
    endpoint_url: str
    api_key: str


@dataclass
class LLMConfig:
    endpoint_url: str
    api_key: str
    model: str


async def get_bot_token(db: AsyncSession) -> str | None:
    """Return the Discord bot token, or None if not set."""
    value = await get_setting(db, KEY_BOT_TOKEN)
    if not value or not value.get("token"):
        return None
    return value["token"]


async def get_whisper_config(db: AsyncSession) -> WhisperConfig | None:
    """Return Whisper config, or None if endpoint_url is not set."""
    value = await get_setting(db, KEY_WHISPER)
    if not value or not value.get("endpoint_url"):
        return None
    try:
        endpoint_url = normalize_service_url(
            value["endpoint_url"],
            allowed_internal_hosts=allowed_ai_internal_hosts(),
            allow_private_ip_targets=settings.allow_private_service_urls,
        )
    except ValueError:
        return None
    if not endpoint_url:
        return None
    return WhisperConfig(
        endpoint_url=endpoint_url,
        api_key=value.get("api_key", ""),
    )


async def get_llm_config(db: AsyncSession) -> LLMConfig | None:
    """Return LLM config, or None if endpoint_url is not set."""
    value = await get_setting(db, KEY_LLM)
    if not value or not value.get("endpoint_url"):
        return None
    try:
        endpoint_url = normalize_service_url(
            value["endpoint_url"],
            allowed_internal_hosts=allowed_ai_internal_hosts(),
            allow_private_ip_targets=settings.allow_private_service_urls,
        )
    except ValueError:
        return None
    if not endpoint_url:
        return None
    return LLMConfig(
        endpoint_url=endpoint_url,
        api_key=value.get("api_key", ""),
        model=value.get("model", ""),
    )


async def get_bot_api_key(db: AsyncSession) -> str | None:
    """Return the bot API key.

    Checks the database first (set via Admin → Bot Settings).
    Falls back to the BOT_API_KEY environment variable so a co-hosted
    deployment only needs the key set once in .env.
    """
    value = await get_setting(db, KEY_BOT_API_KEY)
    if value and value.get("key"):
        return value["key"]
    return os.environ.get("BOT_API_KEY") or None


async def get_bot_url(db: AsyncSession) -> str:
    """Return the Questboard-bot HTTP URL.

    Checks the database first; falls back to the QUESTBOARD_BOT_URL
    environment variable so existing deployments keep working.
    """
    value = await get_setting(db, KEY_BOT_URL)
    if value and value.get("url"):
        try:
            return normalize_service_url(
                value["url"],
                allowed_internal_hosts=allowed_bot_internal_hosts(),
                allow_private_ip_targets=settings.allow_private_service_urls,
            )
        except ValueError:
            return ""
    try:
        return normalize_service_url(
            os.environ.get("QUESTBOARD_BOT_URL", ""),
            allowed_internal_hosts=allowed_bot_internal_hosts(),
            allow_private_ip_targets=settings.allow_private_service_urls,
        )
    except ValueError:
        return ""


async def get_audio_trash_retention_days(db: AsyncSession) -> int:
    """Return the grace period (days) before trashed audio is permanently deleted.

    Falls back to _DEFAULT_AUDIO_TRASH_RETENTION_DAYS (7) if not configured.
    """
    value = await get_setting(db, KEY_AUDIO_TRASH_RETENTION_DAYS)
    if value and isinstance(value.get("days"), int):
        return max(1, value["days"])
    return _DEFAULT_AUDIO_TRASH_RETENTION_DAYS


async def get_audit_log_retention_years(db: AsyncSession) -> int:
    """Return how many years of audit_logs rows to keep before pruning.

    Falls back to _DEFAULT_AUDIT_LOG_RETENTION_YEARS (2) if not configured.
    Clamped to [1, 2] regardless of what is stored, so an out-of-range value
    written by an older/newer version can never widen or shrink the window
    unexpectedly.
    """
    value = await get_setting(db, KEY_AUDIT_LOG_RETENTION_YEARS)
    if value and isinstance(value.get("years"), int):
        return min(max(1, value["years"]), 2)
    return _DEFAULT_AUDIT_LOG_RETENTION_YEARS


@dataclass
class BackupConfig:
    enabled: bool
    destination_path: str
    retention_count: int


async def get_backup_config(db: AsyncSession) -> BackupConfig:
    """Return the database backup configuration, with defaults if not set."""
    value = await get_setting(db, KEY_BACKUP_CONFIG)
    if not value:
        return BackupConfig(
            enabled=False,
            destination_path=".",
            retention_count=_DEFAULT_BACKUP_RETENTION_COUNT,
        )
    return BackupConfig(
        enabled=bool(value.get("enabled", False)),
        destination_path=normalize_backup_destination(
            value.get("destination_path", _DEFAULT_BACKUP_DESTINATION)
        ),
        retention_count=int(
            value.get("retention_count", _DEFAULT_BACKUP_RETENTION_COUNT)
        ),
    )


async def get_lore_pipeline_mode(db: AsyncSession) -> str:
    """Return 'multi_pass' (default) or 'single_pass' based on admin setting."""
    value = await get_setting(db, KEY_LORE_PIPELINE_MODE)
    if value and value.get("mode") == LORE_PIPELINE_SINGLE_PASS:
        return LORE_PIPELINE_SINGLE_PASS
    return LORE_PIPELINE_MULTI_PASS


@dataclass
class VADConfig:
    enabled: bool
    min_silence_ms: int
    noise_floor_db: int


async def get_vad_config(db: AsyncSession) -> VADConfig:
    """Return the VAD silence-trim configuration, with defaults if not set.

    ``enabled`` defaults to False so the transcribe path stays byte-identical to
    the untrimmed behaviour until an admin opts in.
    """
    value = await get_setting(db, KEY_VAD) or {}
    enabled = bool(value.get("enabled", VAD_DEFAULT_ENABLED))

    raw_silence = value.get("min_silence_ms", VAD_DEFAULT_MIN_SILENCE_MS)
    try:
        min_silence_ms = max(1, int(raw_silence))
    except (TypeError, ValueError):
        min_silence_ms = VAD_DEFAULT_MIN_SILENCE_MS

    raw_floor = value.get("noise_floor_db", VAD_DEFAULT_NOISE_FLOOR_DB)
    try:
        noise_floor_db = int(raw_floor)
    except (TypeError, ValueError):
        noise_floor_db = VAD_DEFAULT_NOISE_FLOOR_DB

    return VADConfig(
        enabled=enabled,
        min_silence_ms=min_silence_ms,
        noise_floor_db=noise_floor_db,
    )


async def get_discord_webhook_fallback(db: AsyncSession) -> str | None:
    """Return the global Discord webhook URL.

    Checks the database first; falls back to the DEFAULT_DISCORD_WEBHOOK_URL
    environment variable so existing deployments keep working.
    """
    value = await get_setting(db, KEY_DISCORD_WEBHOOK)
    if value and value.get("url"):
        return value["url"]
    return os.environ.get("DEFAULT_DISCORD_WEBHOOK_URL")
