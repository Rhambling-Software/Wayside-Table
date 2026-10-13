"""Repair sessions that end before they start (#1159).

v4.4.1's reschedule moved ``confirmed_time`` and left ``end_time`` where it was,
so a session moved forward could hold an end weeks before its start. The code
now carries the length across (4.5.0) and refuses such a pair (4.5.1); this
mends the rows already written.

For every session with a confirmed time and an end that is not after it: in a
series that records a length, the end becomes the start plus that length
(``default_duration_minutes``, the length each occurrence was made with);
otherwise the end is cleared, which readers treat as "no end" and answer with
their default length.

Data only: no schema change. **Downgrade** does nothing, on purpose: the old
ends were wrong, and the repair cannot be told apart from an end that was
right.
"""

from alembic import op

revision = "e1159a1b2c3d"
down_revision = "d1054a2b3c4e"
branch_labels = None
depends_on = None

# Series first, while the broken pair is still there to select on.
REPAIR_FROM_SERIES = """
    UPDATE sessions s
    SET end_time = s.confirmed_time
        + (ss.default_duration_minutes * INTERVAL '1 minute')
    FROM session_series ss
    WHERE s.series_id = ss.id
      AND s.confirmed_time IS NOT NULL
      AND s.end_time IS NOT NULL
      AND s.end_time <= s.confirmed_time
      AND ss.default_duration_minutes > 0
"""

REPAIR_THE_REST = """
    UPDATE sessions
    SET end_time = NULL
    WHERE confirmed_time IS NOT NULL
      AND end_time IS NOT NULL
      AND end_time <= confirmed_time
"""


def upgrade() -> None:
    op.execute(REPAIR_FROM_SERIES)
    op.execute(REPAIR_THE_REST)


def downgrade() -> None:
    # A data repair; the wrong ends it replaced cannot be restored.
    pass
