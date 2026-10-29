"""trail stops: ordered by session, reorderable, and a jump with no line (#1269, #1275, #1273)

Revision ID: a1269b0c1d2e
Revises: f1263a0b1c2d
Create Date: 2026-10-29

`trail_stops.after_session_number`, nullable INTEGER: the number of the session
a stop comes after. The trail was ordered by `created_at`, and the map takes
the last stop as "The party is here", so a GM who filled in earlier sessions
after recording the latest one moved the party back to wherever they entered
last.

Backfilled. A stop for a session takes that session's number. One made
"between sessions" takes the number of the last session its campaign had
played (completed or in progress) by the time it was entered, as near as
`confirmed_time` can say. NULL, where there is none, is before every session.

Two more columns for the same trail, in the same release (4.6.2):

* `position`, nullable INTEGER: where a GM moved a stop among its session's
  (#1275). NULL until a group is first reordered. Not backfilled.
* `jumped`, BOOLEAN NOT NULL DEFAULT false: no line leads to this stop, the
  party went by portal or magic (#1273). False is true of every existing stop.
"""

import sqlalchemy as sa
from alembic import op

revision = "a1269b0c1d2e"
down_revision = "f1263a0b1c2d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "trail_stops", sa.Column("after_session_number", sa.Integer(), nullable=True)
    )
    op.add_column("trail_stops", sa.Column("position", sa.Integer(), nullable=True))
    op.add_column(
        "trail_stops",
        sa.Column(
            "jumped", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
    )
    op.execute(
        """
        UPDATE trail_stops AS t
        SET after_session_number = s.number
        FROM sessions AS s
        WHERE t.session_id = s.id
        """
    )
    op.execute(
        """
        UPDATE trail_stops AS t
        SET after_session_number = (
            SELECT max(s.number)
            FROM sessions AS s
            JOIN parties AS p ON p.campaign_id = s.campaign_id
            WHERE p.id = t.party_id
              AND s.status IN ('completed', 'in_progress')
              AND s.confirmed_time <= t.created_at
        )
        WHERE t.session_id IS NULL
        """
    )


def downgrade() -> None:
    op.drop_column("trail_stops", "jumped")
    op.drop_column("trail_stops", "position")
    op.drop_column("trail_stops", "after_session_number")
