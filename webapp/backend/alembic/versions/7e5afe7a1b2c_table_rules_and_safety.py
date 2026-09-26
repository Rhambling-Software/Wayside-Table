"""Table rules & safety: lines, veils and anonymous submissions (#121, lane 7)

* **``safety_entries``** — a campaign's lines ("not in this game at all") and
  veils ("can happen, off-screen"): ``id``, ``campaign_id`` (CASCADE),
  ``kind`` (``line`` | ``veil``), ``text``, ``sort``, ``created_by`` (the GM
  who wrote it, SET NULL), ``created_at``, ``updated_at``, and ``removed_at``
  for Remove with an undo (D12). No provenance column: an entry that began as
  a suggestion does not say so.
* **``safety_submissions``** — the one anonymous queue: ``id``,
  ``campaign_id`` (CASCADE), ``kind`` (``line`` | ``veil`` | ``unsure`` |
  ``concern``), ``text``, ``session_id`` (what a concern is about, SET NULL)
  and ``submitted_on``, a **DATE**. There is no column naming a user and no
  timestamp, on purpose (T3; see ``app.models.safety``).
* **``ck_notifications_kind``** gains ``safety_waiting``, the GM's bell row.

No data moves: both tables start empty.

**Downgrade** drops both tables, which loses the table's lines and veils and
anything still waiting — the older schema has nowhere to keep either — and
deletes the ``safety_waiting`` notifications the narrower CHECK cannot hold.

Revision ID: 7e5afe7a1b2c
Revises: d4e6f8a0b2c3
Create Date: 2026-09-26

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "7e5afe7a1b2c"
down_revision = "d4e6f8a0b2c3"
branch_labels = None
depends_on = None


#: ``app.models.safety.SAFETY_ENTRY_KINDS`` (a test holds them equal).
ENTRY_KINDS_SQL = "'line', 'veil'"
#: ``app.models.safety.SAFETY_SUBMISSION_KINDS``.
SUBMISSION_KINDS_SQL = "'line', 'veil', 'unsure', 'concern'"

#: The widened notification kinds, compared by a test against
#: ``app.models.notification.NOTIFICATION_KINDS``: the CHECK is what constrains
#: the column, so the two lists must be one list.
KINDS_SQL = (
    "'session_scheduled', 'session_confirmed', 'session_cancelled', "
    "'vote_opened', 'rsvp_requested', 'transcript_ready', 'summary_ready', "
    "'wiki_suggestions', 'member_joined', 'ownership_offer', "
    "'ownership_answered', 'calendar_invite', 'transcript_failed', "
    "'safety_waiting'"
)

#: What ``d6e7f8a9b1c2`` wrote, and what ``downgrade`` narrows back to.
KINDS_SQL_BEFORE = (
    "'session_scheduled', 'session_confirmed', 'session_cancelled', "
    "'vote_opened', 'rsvp_requested', 'transcript_ready', 'summary_ready', "
    "'wiki_suggestions', 'member_joined', 'ownership_offer', "
    "'ownership_answered', 'calendar_invite', 'transcript_failed'"
)


def _kind_check(kinds_sql: str) -> None:
    op.execute(
        "ALTER TABLE notifications DROP CONSTRAINT IF EXISTS ck_notifications_kind"
    )
    op.execute(
        f"""
        ALTER TABLE notifications
        ADD CONSTRAINT ck_notifications_kind
        CHECK (kind IN ({kinds_sql}))
        """
    )


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS safety_entries (
            id           UUID PRIMARY KEY,
            campaign_id  UUID NOT NULL
                         REFERENCES campaigns (id) ON DELETE CASCADE,
            kind         TEXT NOT NULL,
            text         TEXT NOT NULL,
            sort         INTEGER NOT NULL DEFAULT 0,
            created_by   UUID REFERENCES users (id) ON DELETE SET NULL,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
            removed_at   TIMESTAMPTZ,
            CONSTRAINT ck_safety_entries_kind CHECK (kind IN ({ENTRY_KINDS_SQL}))
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_safety_entries_campaign_id "
        "ON safety_entries (campaign_id)"
    )
    # Anonymous by its shape: no user column, no timestamp (#121, T3).
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS safety_submissions (
            id            UUID PRIMARY KEY,
            campaign_id   UUID NOT NULL
                          REFERENCES campaigns (id) ON DELETE CASCADE,
            kind          TEXT NOT NULL,
            text          TEXT NOT NULL,
            session_id    UUID REFERENCES sessions (id) ON DELETE SET NULL,
            submitted_on  DATE NOT NULL,
            CONSTRAINT ck_safety_submissions_kind
                CHECK (kind IN ({SUBMISSION_KINDS_SQL}))
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_safety_submissions_campaign_id "
        "ON safety_submissions (campaign_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_safety_submissions_session_id "
        "ON safety_submissions (session_id)"
    )
    _kind_check(KINDS_SQL)


def downgrade() -> None:
    # The narrower CHECK cannot hold these, and the older schema has no page
    # for them to point at. Their delivery rows go by the cascade.
    op.execute("DELETE FROM notifications WHERE kind = 'safety_waiting'")
    _kind_check(KINDS_SQL_BEFORE)
    op.execute("DROP TABLE IF EXISTS safety_submissions")
    op.execute("DROP TABLE IF EXISTS safety_entries")
