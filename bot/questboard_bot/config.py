"""Pydantic Settings for the Wayside Table Bot.

All configuration is read from environment variables or a .env file.
Whisper/LLM configuration is managed entirely by the backend (Admin → AI models);
the bot only owns Discord I/O and audio capture.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # ── Discord ───────────────────────────────────────────────────────────
    # Required Gateway Intents. All but one come with Intents.default() and
    # need no action in the Developer Portal:
    #   GUILDS, GUILD_MESSAGES, GUILD_MESSAGE_REACTIONS, GUILD_VOICE_STATES
    # The one that must be toggled on (Developer Portal → Bot → Privileged
    # Gateway Intents):
    #   SERVER MEMBERS — voice-recv resolves an SSRC to a user through the
    #   member cache, so recordings cannot be attributed without it.
    # MESSAGE CONTENT is NOT required: every command is a slash command and
    # nothing here reads message text (#394).
    discord_bot_token: str = ""

    # ── Wayside Table API ───────────────────────────────────────────────────
    # Public HTTPS URL of your Wayside Table instance (no trailing slash).
    # Nginx proxies /api to the backend — use the root URL, not /api directly.
    questboard_api_url: str = "https://questboard.example.com"
    # Copy from Wayside Table Admin → Discord → Bot key.
    bot_api_key: str

    # ── HTTP server ───────────────────────────────────────────────────────
    # Incoming calls from Wayside Table (POST /notify etc.)
    # Loopback by default (secure-by-default for bare-metal installs); Docker
    # Compose overrides this to 0.0.0.0 via HTTP_HOST so the backend container
    # can reach it over the compose network.
    http_host: str = "127.0.0.1"
    http_port: int = 8080

    # ── Linking ───────────────────────────────────────────────────────────
    # Used to construct the /auth/link?token=... URL sent to users in DMs
    questboard_public_url: str = "https://questboard.example.com"

    # ── Audio ─────────────────────────────────────────────────────────────
    audio_temp_dir: str = "/tmp/questboard-audio"
    max_recording_hours: int = 6
    # How many recordings may run at the same time, over all Discord servers.
    # A test of the bot counts as one. 0 is no limit. One process captures all
    # of them, so a service sets this to what its server was measured to carry.
    max_recordings_at_once: int = 0

    # ── Redis (optional) ──────────────────────────────────────────────────
    # Used for message→session mapping (voting) and linking token storage.
    # Falls back to in-memory dict if not set.
    redis_url: str = ""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )
