"""Tell a decided attendance record from an RSVP on its own (#1634).

``session_attendance.attended_set_at``: when the GM or a recording last said
whether somebody turned up. NULL means nobody has, so the row is only that
person's RSVP and ``attended`` on it says nothing.

Existing rows cannot say which they were, so they are read like this:

* a row with no RSVP was made by the GM or a recording: decided;
* every row of a completed session keeps what it says: decided;
* otherwise an unattended row with an RSVP is only the RSVP, and so is an
  attended one for a session still to come, which can only have been a Discord
  reaction. That one's ``attended`` goes back to false.

Revision ID: f1634a1b2c3d
Revises: f1602a1b2c3d
Create Date: 2026-12-23

**Downgrade** puts a "yes" nobody has decided on back to ``attended = true``,
as a Discord reaction used to leave it, and drops the column.
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "f1634a1b2c3d"
down_revision = "f1602a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE session_attendance ADD COLUMN attended_set_at TIMESTAMPTZ")
    op.execute(
        """
        UPDATE session_attendance AS a
        SET attended_set_at = a.noted_at
        FROM sessions AS s
        WHERE s.id = a.session_id
          AND (
            a.rsvp_status IS NULL
            OR s.status = 'completed'
            OR (a.attended AND (s.confirmed_time IS NULL OR s.confirmed_time <= now()))
          )
        """
    )
    op.execute(
        """
        UPDATE session_attendance
        SET attended = false
        WHERE attended AND attended_set_at IS NULL
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE session_attendance
        SET attended = true
        WHERE attended_set_at IS NULL AND rsvp_status = 'yes'
        """
    )
    op.execute("ALTER TABLE session_attendance DROP COLUMN attended_set_at")
