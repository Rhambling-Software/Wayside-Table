"""Notifications out: DMs, the GM's warnings, email that reaches people (lane 10 PR 2, #736)

* **``ck_notifications_kind``** gains lane 10's four kinds:
  ``session_reminder`` (D153), ``session_at_risk`` and
  ``audio_deletion_pending`` (D151), and ``feedback_requested`` (D161).

  **The list is the union** of every kind before it — main's, lane 9 A's
  ``server_ownership_offer`` and ``campaign_handed_on`` (``f1a3c5e7b9d2``)
  and lane 7's four discussion kinds (``7f2d0c1a3b4e``) — because each
  migration that widens this CHECK rewrites the whole of it. It was written
  on top of main's ``c4e6a8b0d2f1`` while those two lanes were still in the
  merge train, and is re-chained on top of them at merge; carrying their kinds
  now is what stops an upgrade through this revision from dropping them from
  the CHECK. On a database that never had those lanes the extra values are
  merely allowed and never written.
* **``notifications.in_bell``**, ``NOT NULL DEFAULT true``: a row that exists
  only to be delivered (the earlier reminders, D153; the star-and-wish ask,
  D161) stays out of the bell and its badge. Every existing row is a bell row,
  which is what the default says.
* **``platform_links.dm_failed_at`` / ``dm_failed_reason``**: the last time
  Discord refused a DM to this account and why, reported by the bot and
  cleared by the next DM that lands.
* **``campaigns.voice_channel_id``** (D159): the campaign's Discord voice
  channel, a snowflake like ``notification_channel_id``.

``ck_notifications_subject_type`` is not touched: all four kinds are about a
session.

**Downgrade** deletes the rows the narrower CHECK cannot hold (their delivery
rows go by the cascade), narrows the CHECK back to the union without lane 10's
kinds, and drops the four columns. Lost on the way down: the lane 10 bell
rows, the DM failure records and the voice channel setting.

Revision ID: 10a1b2c3d4e5
Revises: c4e6a8b0d2f1
Create Date: 2026-09-26

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "10a1b2c3d4e5"
down_revision = "c4e6a8b0d2f1"
branch_labels = None
depends_on = None

#: The kinds this migration adds.
LANE_10_KINDS = (
    "session_reminder",
    "session_at_risk",
    "audio_deletion_pending",
    "feedback_requested",
)

#: Kinds widened into the CHECK by migrations in the merge train when this was
#: written — lane 9 A's (``f1a3c5e7b9d2``) and lane 7's (``7f2d0c1a3b4e``).
#: Carried here so this revision keeps the union whichever order they land in.
CARRIED_KINDS = (
    "server_ownership_offer",
    "campaign_handed_on",
    "thread_started",
    "thread_reply",
    "rumour_decided",
    "thread_widened",
)

#: Main's kinds at ``c4e6a8b0d2f1`` (``7e5afe7a1b2c``'s list), then the carried
#: ones: exactly ``7f2d0c1a3b4e``'s list, in its order. What ``downgrade``
#: narrows back to.
KINDS_SQL_BEFORE = (
    "'session_scheduled', 'session_confirmed', 'session_cancelled', "
    "'vote_opened', 'rsvp_requested', 'transcript_ready', 'summary_ready', "
    "'wiki_suggestions', 'member_joined', 'ownership_offer', "
    "'ownership_answered', 'calendar_invite', 'transcript_failed', "
    "'safety_waiting', " + ", ".join(f"'{k}'" for k in CARRIED_KINDS)
)
#: The kinds in force: the union.
KINDS_SQL = KINDS_SQL_BEFORE + ", " + ", ".join(f"'{k}'" for k in LANE_10_KINDS)


def _kind_check(values_sql: str) -> None:
    op.execute(
        "ALTER TABLE notifications DROP CONSTRAINT IF EXISTS ck_notifications_kind"
    )
    op.execute(
        "ALTER TABLE notifications ADD CONSTRAINT ck_notifications_kind "
        f"CHECK (kind IN ({values_sql}))"
    )


def upgrade() -> None:
    _kind_check(KINDS_SQL)
    op.execute(
        "ALTER TABLE notifications "
        "ADD COLUMN IF NOT EXISTS in_bell BOOLEAN NOT NULL DEFAULT true"
    )
    op.execute(
        "ALTER TABLE platform_links "
        "ADD COLUMN IF NOT EXISTS dm_failed_at TIMESTAMPTZ"
    )
    op.execute(
        "ALTER TABLE platform_links ADD COLUMN IF NOT EXISTS dm_failed_reason TEXT"
    )
    op.execute("ALTER TABLE campaigns ADD COLUMN IF NOT EXISTS voice_channel_id TEXT")


def downgrade() -> None:
    kinds = ", ".join(f"'{k}'" for k in LANE_10_KINDS)
    op.execute(f"DELETE FROM notifications WHERE kind IN ({kinds})")
    _kind_check(KINDS_SQL_BEFORE)
    op.execute("ALTER TABLE notifications DROP COLUMN IF EXISTS in_bell")
    op.execute("ALTER TABLE platform_links DROP COLUMN IF EXISTS dm_failed_reason")
    op.execute("ALTER TABLE platform_links DROP COLUMN IF EXISTS dm_failed_at")
    op.execute("ALTER TABLE campaigns DROP COLUMN IF EXISTS voice_channel_id")
