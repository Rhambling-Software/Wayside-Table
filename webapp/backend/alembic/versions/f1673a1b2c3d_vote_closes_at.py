"""When a vote closes by itself, on the session (#1673).

``sessions.vote_closes_at`` replaces ``sessions.vote_close_task_id``. Closing a
vote used to be a message held in the broker until it came due, and the column
held that message's id. A lost broker lost the message, and the vote never
closed. ``poll_votes`` now closes a vote once this time has passed.

Votes that were due to close keep their time: it is counted from when the vote
opened, as the message's was. A time that has already passed is closed at the
first poll.

**Downgrade** puts the old column back, empty. A vote that is open then does not
close by itself: the GM picks its time.

Revision ID: f1673a1b2c3d
Revises: f1597a1b2c3d
Create Date: 2026-12-24

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "f1673a1b2c3d"
down_revision = "f1597a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE sessions ADD COLUMN vote_closes_at TIMESTAMPTZ")
    op.execute(
        """
        UPDATE sessions
        SET vote_closes_at = COALESCE(sessions.voting_opened_at, sessions.created_at)
            + make_interval(hours => campaigns.vote_auto_close_hours)
        FROM campaigns
        WHERE campaigns.id = sessions.campaign_id
          AND campaigns.vote_auto_close_hours IS NOT NULL
          AND sessions.vote_close_task_id IS NOT NULL
          AND sessions.status = 'proposed'
        """
    )
    op.execute("ALTER TABLE sessions DROP COLUMN vote_close_task_id")


def downgrade() -> None:
    op.execute("ALTER TABLE sessions ADD COLUMN vote_close_task_id TEXT")
    op.execute("ALTER TABLE sessions DROP COLUMN vote_closes_at")
