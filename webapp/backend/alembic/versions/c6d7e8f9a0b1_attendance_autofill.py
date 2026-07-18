"""attendance auto-fill from recording speakers (#114)

Adds:
  * ``attendanceproposalsource`` enum (spoke | in_channel_silent)
  * ``attendanceautofillmode`` enum (propose | auto_apply | off)
  * ``attendance_proposals`` table — GM-reviewable draft attendance
  * ``campaigns.attendance_autofill`` — per-campaign mode (default ``propose``)
  * ``sessions.attendance_unmatched_speakers`` — JSONB list of captured speaker
    display names that resolved to no verified member

Revision ID: c6d7e8f9a0b1
Revises: b4c5d6e7f8a9
Create Date: 2026-07-17

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "c6d7e8f9a0b1"
down_revision = "b4c5d6e7f8a9"
branch_labels = None
depends_on = None

# create_type=False so the column/table references below don't implicitly
# CREATE TYPE — the enum lifecycle is managed explicitly in up/downgrade.
_source = postgresql.ENUM(
    "spoke",
    "in_channel_silent",
    name="attendanceproposalsource",
    create_type=False,
)
_mode = postgresql.ENUM(
    "propose",
    "auto_apply",
    "off",
    name="attendanceautofillmode",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    _source.create(bind, checkfirst=True)
    _mode.create(bind, checkfirst=True)

    op.add_column(
        "campaigns",
        sa.Column(
            "attendance_autofill",
            _mode,
            nullable=False,
            server_default="propose",
        ),
    )
    op.add_column(
        "sessions",
        sa.Column(
            "attendance_unmatched_speakers",
            JSONB(),
            nullable=True,
        ),
    )

    op.create_table(
        "attendance_proposals",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "session_id",
            UUID(as_uuid=True),
            sa.ForeignKey("sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source", _source, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "session_id", "user_id", name="uq_attendance_proposals_session_user"
        ),
    )
    op.create_index(
        "ix_attendance_proposals_session_id", "attendance_proposals", ["session_id"]
    )
    op.create_index(
        "ix_attendance_proposals_user_id", "attendance_proposals", ["user_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_attendance_proposals_user_id", table_name="attendance_proposals")
    op.drop_index(
        "ix_attendance_proposals_session_id", table_name="attendance_proposals"
    )
    op.drop_table("attendance_proposals")

    op.drop_column("sessions", "attendance_unmatched_speakers")
    op.drop_column("campaigns", "attendance_autofill")

    # Postgres enum types are not dropped with their columns/table — drop them
    # explicitly, after every dependent column/table is gone.
    bind = op.get_bind()
    sa.Enum(name="attendanceautofillmode").drop(bind)
    sa.Enum(name="attendanceproposalsource").drop(bind)
