"""Add session_reminders_sent table for polling-based reminder delivery

Revision ID: m3n4o5p6q7r8
Revises: l2m3n4o5p6q7
Create Date: 2026-04-21

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = "m3n4o5p6q7r8"
down_revision = "l2m3n4o5p6q7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "session_reminders_sent",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "session_id",
            UUID(as_uuid=True),
            sa.ForeignKey("sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("offset_minutes", sa.Integer(), nullable=False),
        sa.Column(
            "sent_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "session_id", "offset_minutes", name="uq_reminder_sent_session_offset"
        ),
    )
    op.create_index(
        "ix_session_reminders_sent_session_id", "session_reminders_sent", ["session_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_session_reminders_sent_session_id", "session_reminders_sent")
    op.drop_table("session_reminders_sent")
