"""Session recaps become their own notification category (#727, #655, D48)

The notification grid (HOME-6) draws a row per kind of news, and the drawing
has six of them — Sessions, **Session recaps**, Discussions, Wiki, GM tasks and
Calendar invites. The model had four, with the post-session recap living inside
``sessions``: it was the one thing the older ``users.recap_email_opt_in``
column carried, and ``f5a6b7c8d9eb`` parked it in ``(sessions, email)`` because
that was where the carry-over fitted without inventing a category for one cell.

The grid is that invention. ``recaps`` is now a category of its own, holding
``summary_ready``, and this migration moves the carried-over rows into it:

    UPDATE notification_settings SET category = 'recaps'
    WHERE category = 'sessions' AND channel = 'email'

Every such row **is** the carry-over. Nobody has been able to set
``(sessions, email)`` by hand: the only writers were the migration's backfill
and ``PATCH /api/me {recap_email_opt_in}``, which is the old Profile page's
recap toggle under its old name — the grid UI lands in this same PR series and
has never shipped. So the ``WHERE`` is not a heuristic; it selects exactly the
rows whose meaning was "recap emails, yes", and after it those rows still mean
that, now under the name the grid gives them. Nobody's mail changes.

``(sessions, discord_dm)`` is deliberately left alone: no row can exist, since
Discord DMs have never been deliverable, and if one did it would mean
"session news by DM", which is what ``sessions`` still means.

No table is created and no column is added. The only DDL is the category CHECK,
widened to admit the new value — TEXT + CHECK rather than a PG enum, per the
house rule, which is exactly why widening it is an ``ALTER … DROP CONSTRAINT``
and an ``ADD CONSTRAINT`` instead of an enum rewrite.

Revision ID: b8c9d0e1f2a3
Revises: a6b7c8d9ebfc
Create Date: 2026-09-22

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "b8c9d0e1f2a3"
down_revision = "a6b7c8d9ebfc"
branch_labels = None
depends_on = None


#: The widened list, kept as one string so ``app.models.notification``'s tuple
#: can be compared against it by a test — the CHECK is what actually constrains
#: the column, so a model tuple that disagrees means one of the two is wrong.
CATEGORIES_SQL = "'sessions', 'recaps', 'discussions', 'wiki', 'gm_tasks'"

#: What ``f5a6b7c8d9eb`` wrote, and what ``downgrade`` has to narrow back to.
CATEGORIES_SQL_BEFORE = "'sessions', 'discussions', 'wiki', 'gm_tasks'"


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
    # The move. No ON CONFLICT is needed and none would be right: 'recaps' did
    # not exist a moment ago, so no row can be in the way.
    op.execute(
        """
        UPDATE notification_settings
        SET category = 'recaps'
        WHERE category = 'sessions' AND channel = 'email'
        """
    )


def downgrade() -> None:
    # Back where they came from, but never over the top of a row somebody has
    # since made about session mail: the primary key would refuse it, and the
    # newer, deliberate choice is the one to keep.
    op.execute(
        """
        UPDATE notification_settings AS moved
        SET category = 'sessions'
        WHERE moved.category = 'recaps'
          AND moved.channel = 'email'
          AND NOT EXISTS (
              SELECT 1 FROM notification_settings AS existing
              WHERE existing.user_id = moved.user_id
                AND existing.category = 'sessions'
                AND existing.channel = 'email'
          )
        """
    )
    # Anything still calling itself 'recaps' has a (sessions, email) row that
    # says the same thing, or is a channel the older schema has no room for.
    op.execute("DELETE FROM notification_settings WHERE category = 'recaps'")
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
