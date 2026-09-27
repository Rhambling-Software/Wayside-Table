"""Reactions and taking things back (O10, lane 10 PR 4b, #736)

* **``shelf_reveals.discord_message_id`` / ``discord_channel_id``**, both
  ``TEXT NULL``. Set by the bot (``POST /api/bot/reveals/{id}/message``,
  additive) right after it posts a ``shelf_reveal`` embed, so ``revoke_reveal``
  knows which message to delete when the GM takes the card back — the same
  pattern ``summary_discord_message_id`` already uses for the (now retired,
  D96) draft summary post. Left ``NULL`` for a reveal that was never sent to
  Discord (``targets=["players"]`` only): there is nothing there to take back.

* **``ck_notifications_kind``** gains ``reveal_taken_back`` (O10): a GM-only
  bell row telling the campaign's *other* GMs a reveal came back down, in case
  the one who reads a session later isn't the one who took it back. **The list
  is the union** of every kind before it — ``10a1b2c3d4e5``'s (lane 10 PR 2),
  the one in force at this branch's head — because each migration that widens
  this CHECK rewrites the whole of it.

``ck_notifications_subject_type`` is not touched: the new kind is about a
session, like most of what is already in that CHECK.

**Downgrade** deletes the rows the narrower CHECK cannot hold, narrows the
CHECK back to the union without ``reveal_taken_back``, and drops the two
columns — losing which Discord message a still-live reveal was posted as,
which only matters to a "take back" that hasn't happened yet.

Revision ID: 10b2c3d4e5f6
Revises: 10d4e5f6a7b8
Create Date: 2026-09-27

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "10b2c3d4e5f6"
down_revision = "10d4e5f6a7b8"
branch_labels = None
depends_on = None

#: The kind this migration adds.
NEW_KIND = "reveal_taken_back"

#: ``10a1b2c3d4e5``'s union — the list in force immediately before this one.
#: ``10c3d4e5f6a7`` and ``10d4e5f6a7b8`` sit between them and touch neither
#: CHECK (one adds a table, the other widens ``ck_notification_settings_category``).
KINDS_SQL_BEFORE = (
    "'session_scheduled', 'session_confirmed', 'session_cancelled', "
    "'vote_opened', 'rsvp_requested', 'transcript_ready', 'summary_ready', "
    "'wiki_suggestions', 'member_joined', 'ownership_offer', "
    "'ownership_answered', 'calendar_invite', 'transcript_failed', "
    "'safety_waiting', 'server_ownership_offer', 'campaign_handed_on', "
    "'thread_started', 'thread_reply', 'rumour_decided', 'thread_widened', "
    "'session_reminder', 'session_at_risk', 'audio_deletion_pending', "
    "'feedback_requested'"
)
#: The kinds in force after this migration: the union, plus the one it adds.
KINDS_SQL = KINDS_SQL_BEFORE + f", '{NEW_KIND}'"


def _kind_check(values_sql: str) -> None:
    op.execute(
        "ALTER TABLE notifications DROP CONSTRAINT IF EXISTS ck_notifications_kind"
    )
    op.execute(
        "ALTER TABLE notifications ADD CONSTRAINT ck_notifications_kind "
        f"CHECK (kind IN ({values_sql}))"
    )


def upgrade() -> None:
    op.execute(
        "ALTER TABLE shelf_reveals ADD COLUMN IF NOT EXISTS discord_message_id TEXT"
    )
    op.execute(
        "ALTER TABLE shelf_reveals ADD COLUMN IF NOT EXISTS discord_channel_id TEXT"
    )
    _kind_check(KINDS_SQL)


def downgrade() -> None:
    op.execute(f"DELETE FROM notifications WHERE kind = '{NEW_KIND}'")
    _kind_check(KINDS_SQL_BEFORE)
    op.execute("ALTER TABLE shelf_reveals DROP COLUMN IF EXISTS discord_channel_id")
    op.execute("ALTER TABLE shelf_reveals DROP COLUMN IF EXISTS discord_message_id")
