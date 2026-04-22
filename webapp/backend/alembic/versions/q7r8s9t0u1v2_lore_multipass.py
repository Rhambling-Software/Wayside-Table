"""Multi-pass lore pipeline: add sub-states to loregenerationstatus enum,
create lore_extract_cache table.

Revision ID: q7r8s9t0u1v2
Revises: p6q7r8s9t0u1
Create Date: 2026-04-22
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "q7r8s9t0u1v2"
down_revision = "p6q7r8s9t0u1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Add new values to the loregenerationstatus enum.
    #    PostgreSQL allows ADD VALUE outside a transaction block only, so we
    #    use COMMIT / BEGIN to step outside the implicit transaction.
    op.execute("COMMIT")
    op.execute("ALTER TYPE loregenerationstatus ADD VALUE IF NOT EXISTS 'extracting'")
    op.execute("ALTER TYPE loregenerationstatus ADD VALUE IF NOT EXISTS 'matching'")
    op.execute("BEGIN")

    # 2. Create the lore_extract_cache table using raw SQL to avoid
    #    SQLAlchemy emitting a spurious CREATE TYPE for the FK column.
    op.execute("""
        CREATE TABLE lore_extract_cache (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            session_id UUID NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
            chunk_index INTEGER NOT NULL,
            extracts JSONB NOT NULL DEFAULT '[]'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute(
        "CREATE INDEX ix_lore_extract_cache_session_id "
        "ON lore_extract_cache (session_id)"
    )


def downgrade() -> None:
    # Drop the table first.
    op.execute("DROP TABLE IF EXISTS lore_extract_cache")

    # PostgreSQL does not support DROP VALUE from an enum.
    # Downgrade recreates the enum without the new values using the
    # same temp-column swap pattern used elsewhere in this project.
    op.execute(
        "CREATE TYPE loregenerationstatus_old AS ENUM "
        "('pending', 'ready', 'failed')"
    )
    op.add_column(
        "sessions",
        sa.Column("lore_generation_status_old", sa.Text(), nullable=True),
    )
    op.execute("""
        UPDATE sessions SET lore_generation_status_old =
            CASE lore_generation_status::text
                WHEN 'extracting' THEN 'pending'
                WHEN 'matching'   THEN 'pending'
                ELSE lore_generation_status::text
            END
    """)
    op.drop_column("sessions", "lore_generation_status")
    op.execute(
        "ALTER TABLE sessions "
        "ALTER COLUMN lore_generation_status_old "
        "TYPE loregenerationstatus_old "
        "USING lore_generation_status_old::loregenerationstatus_old"
    )
    op.alter_column(
        "sessions",
        "lore_generation_status_old",
        new_column_name="lore_generation_status",
        nullable=True,
    )
    op.execute("DROP TYPE loregenerationstatus")
    op.execute(
        "ALTER TYPE loregenerationstatus_old RENAME TO loregenerationstatus"
    )
