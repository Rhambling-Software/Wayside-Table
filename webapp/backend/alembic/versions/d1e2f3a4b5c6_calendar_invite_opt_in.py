"""calendar invite opt-in

Revision ID: d1e2f3a4b5c6
Revises: c0d1e2f3a4b5
Create Date: 2026-07-17

Adds:
  - users.calendar_invite_opt_in (Boolean, NOT NULL, server_default=false) —
    opt-in for per-member iCalendar (iTIP) invite emails on session confirm /
    reschedule / cancel (issue #189). Mirrors recap_email_opt_in.
"""

from alembic import op
import sqlalchemy as sa

revision = "d1e2f3a4b5c6"
down_revision = "c0d1e2f3a4b5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "calendar_invite_opt_in",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "calendar_invite_opt_in")
