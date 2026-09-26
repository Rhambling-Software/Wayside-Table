"""Drop the stored instance-wide Discord webhook fallback (D67, lane 9 B1)

Revision ID: c4e6a8b0d2f1
Revises: a2c4e6f8b0d1
Create Date: 2026-09-26 00:00:00.000000

Data-only. The owner decided D67: instance-wide Discord never posts. A
campaign without its own delivery gets no instance post any more — the
stored fallback (``app_settings.key = 'default_discord_webhook'``, written by
the now-removed ``discord_webhook_url`` field of
``PUT /api/admin/settings/notifications``) is nothing to restore into, so this
deletes it outright rather than leaving it unread.

Idempotent: a server that has already had this row removed, or one that
never had it, sees no error either way.
"""

from collections.abc import Sequence

from sqlalchemy import text

from alembic import op

revision: str = "c4e6a8b0d2f1"
down_revision: str | None = "a2c4e6f8b0d1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: The literal key ``settings_service.KEY_DISCORD_WEBHOOK`` used before D67
#: removed the constant along with the code path that read it. Spelled out
#: here rather than imported — migrations do not import app code (see any
#: other migration in this directory).
_SETTING_KEY = "default_discord_webhook"


def upgrade() -> None:
    op.execute(
        text("DELETE FROM app_settings WHERE key = :key").bindparams(key=_SETTING_KEY)
    )


def downgrade() -> None:
    # Nothing to restore: the row's own value (a webhook URL) is gone, and a
    # downgrade that recreated the key with an empty value would not give an
    # operator back what they had configured.
    pass
