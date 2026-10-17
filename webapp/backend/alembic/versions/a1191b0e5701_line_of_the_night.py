"""The line of the night: one highlight per session, picked by the GM or voted (#1191).

All additive:

* ``sessions.best_highlight_id``: the session's line of the night, FK to
  ``session_highlights`` with ON DELETE SET NULL. One column, so one per
  session by construction.
* ``sessions.line_vote_closed_at``: when voting ended early or was finished.
* ``campaigns.line_of_the_night_mode``: ``gm`` (default) or ``vote``, with a
  CHECK.
* ``line_of_the_night_votes``: one row per (session, voter).

**Downgrade** drops the votes table and the three columns; nothing else
refers to them.

Revision ID: a1191b0e5701
Revises: f1187a1b2c3d
Create Date: 2026-10-17

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a1191b0e5701"
down_revision = "f1187a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE campaigns ADD COLUMN line_of_the_night_mode TEXT "
        "NOT NULL DEFAULT 'gm'"
    )
    op.execute(
        "ALTER TABLE campaigns ADD CONSTRAINT ck_campaigns_line_of_the_night_mode "
        "CHECK (line_of_the_night_mode IN ('gm', 'vote'))"
    )
    op.execute("ALTER TABLE sessions ADD COLUMN best_highlight_id UUID")
    op.execute(
        "ALTER TABLE sessions ADD CONSTRAINT fk_sessions_best_highlight_id "
        "FOREIGN KEY (best_highlight_id) REFERENCES session_highlights (id) "
        "ON DELETE SET NULL"
    )
    op.execute(
        "ALTER TABLE sessions ADD COLUMN line_vote_closed_at TIMESTAMP WITH TIME ZONE"
    )
    op.execute(
        """
        CREATE TABLE line_of_the_night_votes (
            id UUID PRIMARY KEY,
            session_id UUID NOT NULL REFERENCES sessions (id) ON DELETE CASCADE,
            highlight_id UUID NOT NULL
                REFERENCES session_highlights (id) ON DELETE CASCADE,
            voter_id UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
            CONSTRAINT uq_line_of_the_night_votes_session_voter
                UNIQUE (session_id, voter_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_line_of_the_night_votes_session_id "
        "ON line_of_the_night_votes (session_id)"
    )
    op.execute(
        "CREATE INDEX ix_line_of_the_night_votes_highlight_id "
        "ON line_of_the_night_votes (highlight_id)"
    )
    op.execute(
        "CREATE INDEX ix_line_of_the_night_votes_voter_id "
        "ON line_of_the_night_votes (voter_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS line_of_the_night_votes")
    op.execute("ALTER TABLE sessions DROP COLUMN IF EXISTS line_vote_closed_at")
    op.execute(
        "ALTER TABLE sessions DROP CONSTRAINT IF EXISTS fk_sessions_best_highlight_id"
    )
    op.execute("ALTER TABLE sessions DROP COLUMN IF EXISTS best_highlight_id")
    op.execute(
        "ALTER TABLE campaigns DROP CONSTRAINT IF EXISTS "
        "ck_campaigns_line_of_the_night_mode"
    )
    op.execute("ALTER TABLE campaigns DROP COLUMN IF EXISTS line_of_the_night_mode")
