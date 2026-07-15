"""session_in_progress: add in_progress enum value and end_time column

Revision ID: g5h6i7j8k9l0
Revises: f4a5b6c7d8e9
Create Date: 2026-03-24 00:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "g5h6i7j8k9l0"
down_revision: Union[str, None] = "f4a5b6c7d8e9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add the new enum value using raw SQL to avoid SQLAlchemy's spurious
    # CREATE TYPE ... AS ENUM behaviour in alter_column paths.
    op.execute("ALTER TYPE sessionstatus ADD VALUE IF NOT EXISTS 'in_progress'")

    # Add the optional scheduled end time for a session.
    op.add_column(
        "sessions",
        sa.Column("end_time", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("sessions", "end_time")
    # PostgreSQL does not support removing enum values; the downgrade intentionally
    # leaves 'in_progress' in the type.  Rows with status='in_progress' must be
    # migrated to another status before running downgrade in production.
