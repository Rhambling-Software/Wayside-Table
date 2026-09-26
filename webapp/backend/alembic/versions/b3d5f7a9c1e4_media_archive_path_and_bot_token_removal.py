"""The media snapshot's own path on the backup row, and the stored Discord bot
token goes (#795, IS-396, D139, A2, lane 9 B2)

Two independent changes, kept in one migration because both landed in the
same PR and both touch settings a self-hoster might otherwise wonder about
separately:

1. **``backup_logs.media_archive_path`` TEXT** — the uploaded-media snapshot
   written alongside the dump when ``include_media`` is on (additive,
   defaulting to true — see ``BackupConfigRequest``) gets a column of its own,
   the same shape as ``audio_archive_path`` from ``a2c4e6f8b0d1``. A row from
   before this migration keeps NULL; nothing derives a media archive's name
   the way ``derive_audio_archive_path`` does for audio, because a media
   snapshot did not exist before ``include_media`` did — there is no older
   naming scheme to reverse-engineer.

2. **The stored instance-wide Discord bot token goes (D139, A2).** The owner
   decided the token field itself was the wrong idea, not just unused: the bot
   signs in with its own environment's ``DISCORD_BOT_TOKEN`` and never fetched
   anything from Quest Board (headline 2, lane 9 survey), so a token typed
   into Admin only ever sat there encrypted, settling the setup "Discord" step
   and colouring an invite preview's "records sessions" — both of which now
   read the bot's own identity check instead. The stored row
   (``app_settings.key = 'discord_bot_token'``) has nothing to restore into,
   so this deletes it outright, the same way ``c4e6a8b0d2f1`` retired the
   stored Discord webhook fallback. Idempotent: a server that has already had
   this row removed, or one that never had it, sees no error either way.

Revision ID: b3d5f7a9c1e4
Revises: f1a3c5e7b9d2
Create Date: 2026-09-26

"""

from collections.abc import Sequence

from sqlalchemy import text

from alembic import op

revision: str = "b3d5f7a9c1e4"
down_revision: str | None = "f1a3c5e7b9d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: The literal key ``settings_service.KEY_BOT_TOKEN`` used before D139 removed
#: the constant along with the code path that wrote it. Spelled out here
#: rather than imported — migrations do not import app code (see
#: ``c4e6a8b0d2f1`` and any other migration in this directory).
_BOT_TOKEN_SETTING_KEY = "discord_bot_token"


def upgrade() -> None:
    op.execute(
        "ALTER TABLE backup_logs ADD COLUMN IF NOT EXISTS media_archive_path TEXT"
    )
    op.execute(
        text("DELETE FROM app_settings WHERE key = :key").bindparams(
            key=_BOT_TOKEN_SETTING_KEY
        )
    )


def downgrade() -> None:
    op.execute("ALTER TABLE backup_logs DROP COLUMN IF EXISTS media_archive_path")
    # Nothing to restore for the token row: the value itself (a Discord bot
    # token) is what's gone, and recreating the key empty would not give an
    # operator back what they had configured.
