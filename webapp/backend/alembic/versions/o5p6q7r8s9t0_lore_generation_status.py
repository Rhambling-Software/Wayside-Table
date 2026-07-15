"""Add lore_generation_status and lore_generation_error to sessions.

Revision ID: o5p6q7r8s9t0
Revises: n4o5p6q7r8s9
Create Date: 2026-04-22
"""

from alembic import op
import sqlalchemy as sa

revision = "o5p6q7r8s9t0"
down_revision = "n4o5p6q7r8s9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE TYPE loregenerationstatus AS ENUM ('pending', 'ready', 'failed')"
    )
    op.add_column(
        "sessions",
        sa.Column(
            "lore_generation_status",
            sa.Enum(
                "pending",
                "ready",
                "failed",
                name="loregenerationstatus",
                create_type=False,
            ),
            nullable=True,
        ),
    )
    op.add_column(
        "sessions",
        sa.Column("lore_generation_error", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("sessions", "lore_generation_error")
    op.drop_column("sessions", "lore_generation_status")
    op.execute("DROP TYPE loregenerationstatus")
