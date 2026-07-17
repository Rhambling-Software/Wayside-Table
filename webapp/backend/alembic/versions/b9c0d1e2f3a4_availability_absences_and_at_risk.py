"""standing availability, absences, and session-at-risk

Revision ID: b9c0d1e2f3a4
Revises: a8b9c0d1e2f3
Create Date: 2026-07-17

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision = "b9c0d1e2f3a4"
down_revision = "a8b9c0d1e2f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "campaigns",
        sa.Column("quorum_min_players", sa.Integer(), nullable=True),
    )

    op.create_table(
        "user_weekly_availability",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("weekday", sa.Integer(), nullable=False),
        sa.Column("start_time", sa.Time(), nullable=False),
        sa.Column("end_time", sa.Time(), nullable=False),
    )
    op.create_index(
        "ix_user_weekly_availability_user_id",
        "user_weekly_availability",
        ["user_id"],
    )

    op.create_table(
        "user_absences",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
    )
    op.create_index(
        "ix_user_absences_user_id",
        "user_absences",
        ["user_id"],
    )

    op.create_table(
        "session_at_risk_notified",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "session_id",
            UUID(as_uuid=True),
            sa.ForeignKey("sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("confirmed_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "notified_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "session_id",
            "confirmed_time",
            name="uq_at_risk_session_confirmed_time",
        ),
    )
    op.create_index(
        "ix_session_at_risk_notified_session_id",
        "session_at_risk_notified",
        ["session_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_session_at_risk_notified_session_id", "session_at_risk_notified")
    op.drop_table("session_at_risk_notified")
    op.drop_index("ix_user_absences_user_id", "user_absences")
    op.drop_table("user_absences")
    op.drop_index("ix_user_weekly_availability_user_id", "user_weekly_availability")
    op.drop_table("user_weekly_availability")
    op.drop_column("campaigns", "quorum_min_players")
