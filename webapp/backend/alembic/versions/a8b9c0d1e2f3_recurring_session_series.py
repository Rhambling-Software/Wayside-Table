"""recurring session series (#98)

Adds the session_series table (recurrence templates), the seriescadence enum,
and two columns on sessions (series_id, series_occurrence_date) plus a partial
unique index that guarantees exactly-once materialization per occurrence.

Revision ID: a8b9c0d1e2f3
Revises: e5f6g7h8i9j0
Create Date: 2026-07-17

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import UUID

revision = "a8b9c0d1e2f3"
down_revision = "e5f6g7h8i9j0"
branch_labels = None
depends_on = None

# create_type=False so the column reference below does not try to CREATE TYPE a
# second time — the enum lifecycle is managed explicitly in up/downgrade.
_seriescadence = postgresql.ENUM(
    "weekly",
    "biweekly",
    "monthly_by_weekday",
    name="seriescadence",
    create_type=False,
)


def upgrade() -> None:
    _seriescadence.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "session_series",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "campaign_id",
            UUID(as_uuid=True),
            sa.ForeignKey("campaigns.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("cadence", _seriescadence, nullable=False),
        sa.Column("weekday", sa.Integer(), nullable=False),
        sa.Column("time_of_day", sa.Time(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("until_date", sa.Date(), nullable=True),
        sa.Column("count", sa.Integer(), nullable=True),
        sa.Column("default_duration_minutes", sa.Integer(), nullable=False),
        sa.Column("title_template", sa.Text(), nullable=True),
        sa.Column(
            "created_by",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_session_series_campaign_id", "session_series", ["campaign_id"])

    op.add_column(
        "sessions",
        sa.Column(
            "series_id",
            UUID(as_uuid=True),
            sa.ForeignKey("session_series.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "sessions",
        sa.Column("series_occurrence_date", sa.Date(), nullable=True),
    )
    op.create_index("ix_sessions_series_id", "sessions", ["series_id"])
    op.create_index(
        "uq_session_series_occurrence",
        "sessions",
        ["series_id", "series_occurrence_date"],
        unique=True,
        postgresql_where=sa.text("series_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_session_series_occurrence", table_name="sessions")
    op.drop_index("ix_sessions_series_id", table_name="sessions")
    op.drop_column("sessions", "series_occurrence_date")
    op.drop_column("sessions", "series_id")
    op.drop_index("ix_session_series_campaign_id", table_name="session_series")
    op.drop_table("session_series")
    sa.Enum(name="seriescadence").drop(op.get_bind())
