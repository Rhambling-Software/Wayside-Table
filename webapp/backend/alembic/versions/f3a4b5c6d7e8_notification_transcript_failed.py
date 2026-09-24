"""A failed transcription tells the GM, in Quest Board (D96, #730)

Until D96, a recording that failed to transcribe (or never got a turn on the
transcriber) was announced in the campaign's Discord channel, to the whole
table. D96 moves that to the GMs: the channel hears about a session's summary
only once a GM has approved it, and a failure is the GM's to act on, not the
party's to read.

The GMs have no other way to hear about it — Discord DMs are not deliverable
yet (lane 10, #736) — so it becomes a notification kind of its own,
``transcript_failed``, GM-only and in the ``gm_tasks`` row of the grid beside
``transcript_ready``.

No table is created and no column is added. The only DDL is the kind CHECK,
widened to admit the new value — TEXT + CHECK rather than a PG enum, per the
house rule, which is what makes this an ``ALTER … DROP CONSTRAINT`` and an
``ADD CONSTRAINT`` rather than an enum rewrite.

Revision ID: f3a4b5c6d7e8
Revises: e1f2a3b4c5d6
Create Date: 2026-09-24

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "f3a4b5c6d7e8"
down_revision = "e1f2a3b4c5d6"
branch_labels = None
depends_on = None


#: The widened list, kept as one string so ``app.models.notification``'s tuple
#: can be compared against it by a test — the CHECK is what actually constrains
#: the column, so a model tuple that disagrees means one of the two is wrong.
KINDS_SQL = (
    "'session_scheduled', 'session_confirmed', 'session_cancelled', "
    "'vote_opened', 'rsvp_requested', 'transcript_ready', 'summary_ready', "
    "'wiki_suggestions', 'member_joined', 'ownership_offer', "
    "'ownership_answered', 'calendar_invite', 'transcript_failed'"
)

#: What ``f5a6b7c8d9eb`` wrote, and what ``downgrade`` has to narrow back to.
KINDS_SQL_BEFORE = (
    "'session_scheduled', 'session_confirmed', 'session_cancelled', "
    "'vote_opened', 'rsvp_requested', 'transcript_ready', 'summary_ready', "
    "'wiki_suggestions', 'member_joined', 'ownership_offer', "
    "'ownership_answered', 'calendar_invite'"
)


def upgrade() -> None:
    op.execute(
        "ALTER TABLE notifications DROP CONSTRAINT IF EXISTS ck_notifications_kind"
    )
    op.execute(
        f"""
        ALTER TABLE notifications
        ADD CONSTRAINT ck_notifications_kind
        CHECK (kind IN ({KINDS_SQL}))
        """
    )


def downgrade() -> None:
    # The narrower CHECK cannot hold these rows, and the older schema has no
    # sentence for them either. They are a record of a failure the session
    # itself still carries (``audio_processing_error``), so nothing is lost
    # that the session page does not still say. Their delivery rows go with
    # them by the foreign key's cascade.
    op.execute("DELETE FROM notifications WHERE kind = 'transcript_failed'")
    op.execute(
        "ALTER TABLE notifications DROP CONSTRAINT IF EXISTS ck_notifications_kind"
    )
    op.execute(
        f"""
        ALTER TABLE notifications
        ADD CONSTRAINT ck_notifications_kind
        CHECK (kind IN ({KINDS_SQL_BEFORE}))
        """
    )
