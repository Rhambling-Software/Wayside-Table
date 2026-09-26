"""Discussions: telling people, and imported writers (lane 7 PR 2, #733)

* **``ck_notifications_kind``** gains the four discussion kinds —
  ``thread_started``, ``thread_reply``, ``rumour_decided`` and
  ``thread_widened`` — on top of ``7e5afe7a1b2c``'s list, which already holds
  ``safety_waiting``. The list is the union; a test holds it to
  ``app.models.notification.NOTIFICATION_KINDS``.
* **``ck_notifications_subject_type``** gains ``discussion_thread`` and
  ``discussion_post``.
* **``discussion_threads.imported_starter``** and
  **``discussion_posts.imported_author``**: the name an imported archive gave a
  writer who has no account in the new campaign.

**Downgrade** deletes the notifications the narrower CHECKs cannot hold (their
delivery rows go by the cascade), narrows the CHECKs back to exactly what
``7e5afe7a1b2c`` and ``f5a6b7c8d9eb`` wrote, and drops the two columns. Lost on
the way down: the discussion bell rows, and imported writers' names.

Revision ID: 7f2d0c1a3b4e
Revises: 7d15c0a1b2e3
Create Date: 2026-09-26

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "7f2d0c1a3b4e"
down_revision = "7d15c0a1b2e3"
branch_labels = None
depends_on = None

DISCUSSION_KINDS = (
    "thread_started",
    "thread_reply",
    "rumour_decided",
    "thread_widened",
)
DISCUSSION_SUBJECTS = ("discussion_thread", "discussion_post")

#: What ``7e5afe7a1b2c`` wrote, and what ``downgrade`` narrows back to.
KINDS_SQL_BEFORE = (
    "'session_scheduled', 'session_confirmed', 'session_cancelled', "
    "'vote_opened', 'rsvp_requested', 'transcript_ready', 'summary_ready', "
    "'wiki_suggestions', 'member_joined', 'ownership_offer', "
    "'ownership_answered', 'calendar_invite', 'transcript_failed', "
    "'safety_waiting'"
)
#: The kinds in force: the union.
KINDS_SQL = KINDS_SQL_BEFORE + ", " + ", ".join(f"'{k}'" for k in DISCUSSION_KINDS)

#: What ``f5a6b7c8d9eb`` wrote (nothing has widened it since).
SUBJECT_TYPES_SQL_BEFORE = (
    "'session', 'campaign', 'wiki_proposal_batch', 'ownership_offer', 'membership'"
)
SUBJECT_TYPES_SQL = (
    SUBJECT_TYPES_SQL_BEFORE + ", " + ", ".join(f"'{s}'" for s in DISCUSSION_SUBJECTS)
)


def _check(name: str, column: str, values_sql: str) -> None:
    op.execute(f"ALTER TABLE notifications DROP CONSTRAINT IF EXISTS {name}")
    op.execute(
        f"ALTER TABLE notifications ADD CONSTRAINT {name} "
        f"CHECK ({column} IN ({values_sql}))"
    )


def upgrade() -> None:
    _check("ck_notifications_kind", "kind", KINDS_SQL)
    _check("ck_notifications_subject_type", "subject_type", SUBJECT_TYPES_SQL)
    op.execute(
        "ALTER TABLE discussion_threads ADD COLUMN IF NOT EXISTS imported_starter TEXT"
    )
    op.execute(
        "ALTER TABLE discussion_posts ADD COLUMN IF NOT EXISTS imported_author TEXT"
    )


def downgrade() -> None:
    kinds = ", ".join(f"'{k}'" for k in DISCUSSION_KINDS)
    subjects = ", ".join(f"'{s}'" for s in DISCUSSION_SUBJECTS)
    op.execute(
        f"DELETE FROM notifications WHERE kind IN ({kinds}) "
        f"OR subject_type IN ({subjects})"
    )
    _check("ck_notifications_kind", "kind", KINDS_SQL_BEFORE)
    _check("ck_notifications_subject_type", "subject_type", SUBJECT_TYPES_SQL_BEFORE)
    op.execute("ALTER TABLE discussion_posts DROP COLUMN IF EXISTS imported_author")
    op.execute("ALTER TABLE discussion_threads DROP COLUMN IF EXISTS imported_starter")
