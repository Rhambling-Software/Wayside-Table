"""composite index on sessions (status, confirmed_time)

Adds a composite index supporting the hot scheduling paths that filter on both
columns: the poll_session_reminders minute-loop and the bot upcoming-session
endpoint. Only campaign_id was indexed before.

Revision ID: e5f6g7h8i9j0
Revises: d4e5f6g7h8i9
Create Date: 2026-07-15

"""

from alembic import op


revision = "e5f6g7h8i9j0"
down_revision = "d4e5f6g7h8i9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_sessions_status_confirmed_time",
        "sessions",
        ["status", "confirmed_time"],
    )


def downgrade() -> None:
    op.drop_index("ix_sessions_status_confirmed_time", table_name="sessions")
