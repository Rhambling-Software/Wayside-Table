"""a member-facing RSVP on session_attendance (#370)

RSVP is a named step of the session lifecycle, and until now the only place it
could be given was a ✅/❌ reaction on the Discord ``session_confirmed`` embed.
That reaction called ``PUT /api/bot/sessions/{id}/attendance/{discord_id}``,
which wrote ``session_attendance.attended`` — a NOT NULL boolean defaulting to
false. So "said no" and "has not answered" were the same value, and a group
that does not live in Discord had no way to answer at all.

``rsvp_status`` is nullable on purpose: NULL is "no answer yet", which is the
state the roster has to be able to show and the one the dashboard's "Needs you"
list (#368) keys on. ``attended`` is left exactly as it is — it records who
turned up, which is a different claim from who said they would, and the GM's
completed-session attendance tools keep owning it.

Additive and nullable, so existing rows read back as "never RSVPed", which is
true of every one of them.

Revision ID: fa0b1c2d3e4f
Revises: f0ab1c2d3e4f
Create Date: 2026-09-05

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "fa0b1c2d3e4f"
down_revision = "f0ab1c2d3e4f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE TYPE rsvpstatus AS ENUM ('yes', 'maybe', 'no')")
    op.add_column(
        "session_attendance",
        sa.Column(
            "rsvp_status",
            sa.Enum("yes", "maybe", "no", name="rsvpstatus", create_type=False),
            nullable=True,
        ),
    )
    op.add_column(
        "session_attendance",
        sa.Column("rsvp_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("session_attendance", "rsvp_at")
    op.drop_column("session_attendance", "rsvp_status")
    op.execute("DROP TYPE rsvpstatus")
