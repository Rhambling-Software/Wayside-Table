"""When the GM paused the session for a break (#1555).

``sessions.break_started_at``: set by "Pause for a break", NULL once the break
is over. The shared screen says the table is paused while it is the newest
thing the GM did there.

**Downgrade** drops the column: a break under way is forgotten.

Revision ID: f1555a1b2c3d
Revises: f1775a1b2c3d
Create Date: 2026-12-25

"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "f1555a1b2c3d"
down_revision = "f1775a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sessions",
        sa.Column("break_started_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("sessions", "break_started_at")
