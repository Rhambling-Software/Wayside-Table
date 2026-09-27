"""One star, one wish gets its own row under Sessions (D232, O29, lane 10 PR 3, #736)

The notification grid's ``sessions`` row covered "there is a session coming
up" news and the post-session star-and-wish ask together. The owner asked for
the ask to be a sub-row of its own (O29): somebody who wants times/votes/
reminders but not the "how was it?" ping — or the other way round — could not
say so while the two shared one cell.

* **``ck_notification_settings_category``** gains ``session_feedback``. The
  list is the union of every category before it, per the house rule for this
  CHECK (see ``b8c9d0e1f2a3``).
* **The carry-over.** Whatever a person had explicitly set for
  ``(sessions, channel)`` becomes that same value for
  ``(session_feedback, channel)`` — a **copy**, not a move: ``sessions`` keeps
  meaning what it always did, and the new row starts wherever the old,
  combined one was left. A person with no explicit ``sessions`` row keeps
  reading the plain default (off) for the new row too, same as ``sessions``
  itself.
* ``app.services.notification_settings_service.CATEGORY_FOR_KIND`` moves
  ``feedback_requested`` from ``sessions`` to ``session_feedback`` in the same
  commit, so the model and the CHECK never disagree about where the kind
  lives.

Revision ID: 10d4e5f6a7b8
Revises: 10c3d4e5f6a7
Create Date: 2026-09-27

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "10d4e5f6a7b8"
down_revision = "10c3d4e5f6a7"
branch_labels = None
depends_on = None

#: What ``10a1b2c3d4e5`` and every migration before it left the CHECK as —
#: unchanged by anything between there and here.
CATEGORIES_SQL_BEFORE = "'sessions', 'recaps', 'discussions', 'wiki', 'gm_tasks'"

#: The widened list, kept as one string so ``app.models.notification``'s tuple
#: can be compared against it by a test, as ``b8c9d0e1f2a3``'s is.
CATEGORIES_SQL = (
    "'sessions', 'session_feedback', 'recaps', 'discussions', 'wiki', 'gm_tasks'"
)


def upgrade() -> None:
    op.execute(
        "ALTER TABLE notification_settings "
        "DROP CONSTRAINT IF EXISTS ck_notification_settings_category"
    )
    op.execute(
        f"""
        ALTER TABLE notification_settings
        ADD CONSTRAINT ck_notification_settings_category
        CHECK (category IN ({CATEGORIES_SQL}))
        """
    )
    # The carry-over: a copy, so ``sessions`` itself is untouched. ON CONFLICT
    # DO NOTHING is belt-and-braces — ``session_feedback`` cannot already hold
    # a row, since the CHECK above is what first admits it — but it is what
    # makes a second run of this migration (a redeploy replaying it against a
    # database that never rolled back the DDL) a no-op instead of an error.
    op.execute(
        """
        INSERT INTO notification_settings (user_id, category, channel, enabled)
        SELECT user_id, 'session_feedback', channel, enabled
        FROM notification_settings
        WHERE category = 'sessions'
        ON CONFLICT (user_id, category, channel) DO NOTHING
        """
    )


def downgrade() -> None:
    op.execute("DELETE FROM notification_settings WHERE category = 'session_feedback'")
    op.execute(
        "ALTER TABLE notification_settings "
        "DROP CONSTRAINT IF EXISTS ck_notification_settings_category"
    )
    op.execute(
        f"""
        ALTER TABLE notification_settings
        ADD CONSTRAINT ck_notification_settings_category
        CHECK (category IN ({CATEGORIES_SQL_BEFORE}))
        """
    )
