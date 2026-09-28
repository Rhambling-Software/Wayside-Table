"""Handout take-back: every message a reveal was posted or DMed as (lane 8,
#896).

D157 says taking something back deletes the bot's own post; lane 10 PR 4b
already does that for a shelf card, which is always one channel post, so
``shelf_reveals.discord_message_id`` / ``discord_channel_id`` (added by
``10b2c3d4e5f6``) is enough. A handout is not always one post: shown to the
table or a party it is a single channel post too, and reuses those same two
columns — but shown to a ``chosen`` audience it is DMed to each named person,
one message per DM channel, and there is nowhere to put a second pair of
columns for that.

**``shelf_reveal_messages``**, new: ``reveal_id`` (FK ``shelf_reveals``,
``ON DELETE CASCADE``), ``channel_id``, ``message_id``, ``created_at``. One
row per DM a handout reveal made. Taking the reveal back walks both the
single-column pair and this table, so nothing is left behind whichever shape
the reveal took.

No notification CHECK touched: ``reveal_taken_back`` (the kind) and
``lore_entry`` (the subject type) both already widened the CHECKs on
``8a7b8c9d0e1f`` (lane 8 PR 5) and ``10b2c3d4e5f6`` (lane 10 PR 4b) — a
handout's take-back reuses that same kind, addressed at the page instead of
the session.

**Downgrade** drops the table — losing which DMs a still-live reveal was sent
as, which only matters to a "take back" that hasn't happened yet.

Revision ID: 8c9d0e1f2a3b
Revises: 8b8c9d0e1f2a
Create Date: 2026-09-28

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "8c9d0e1f2a3b"
down_revision = "8b8c9d0e1f2a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS shelf_reveal_messages (
            id           UUID PRIMARY KEY,
            reveal_id    UUID NOT NULL
                         REFERENCES shelf_reveals (id) ON DELETE CASCADE,
            channel_id   TEXT NOT NULL,
            message_id   TEXT NOT NULL,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_shelf_reveal_messages_reveal_id "
        "ON shelf_reveal_messages (reveal_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS shelf_reveal_messages")
