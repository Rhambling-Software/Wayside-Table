"""calendar feed token + session updated_at

Revision ID: c0d1e2f3a4b5
Revises: b9c0d1e2f3a4
Create Date: 2026-07-17

Adds:
  - users.calendar_feed_token (nullable, unique constraint — same pattern as
    campaigns.analytics_share_token) — per-user subscribable iCal feed token
    (issue #107 Phase A).
  - sessions.updated_at (NOT NULL, server_default=now(), onupdate=now()) — used
    to compute the iCal SEQUENCE / LAST-MODIFIED so calendar clients refresh
    on reschedule. Existing rows backfill to now() via the server default.
"""

from alembic import op
import sqlalchemy as sa

revision = "c0d1e2f3a4b5"
down_revision = "b9c0d1e2f3a4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("calendar_feed_token", sa.Text(), nullable=True),
    )
    op.create_unique_constraint(
        "uq_users_calendar_feed_token",
        "users",
        ["calendar_feed_token"],
    )

    op.add_column(
        "sessions",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("sessions", "updated_at")

    op.drop_constraint("uq_users_calendar_feed_token", "users", type_="unique")
    op.drop_column("users", "calendar_feed_token")
