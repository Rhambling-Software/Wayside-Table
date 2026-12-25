"""The "everyone has voted" notice is sent once for each vote (#1643).

``sessions.all_voted_notified_at`` is when it went. NULL for every existing
row: a vote that is open and complete now may send it once more, when someone
changes their vote.

**Downgrade** drops the column; every changed vote sends the notice again, as
before.

Revision ID: f1643a1b2c3d
Revises: f1794a1b2c3d
Create Date: 2026-12-25

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "f1643a1b2c3d"
down_revision = "f1794a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sessions",
        sa.Column("all_voted_notified_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("sessions", "all_voted_notified_at")
