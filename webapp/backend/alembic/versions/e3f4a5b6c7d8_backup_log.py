"""backup_log table

Revision ID: e3f4a5b6c7d8
Revises: d2e3f4a5b6c7
Create Date: 2026-03-20 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "e3f4a5b6c7d8"
down_revision: Union[str, None] = "d2e3f4a5b6c7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            CREATE TYPE backupstatus AS ENUM ('pending', 'success', 'failed');
        EXCEPTION WHEN duplicate_object THEN NULL;
        END $$
    """)
    # Use raw SQL to avoid SQLAlchemy's _on_table_create event firing a spurious
    # CREATE TYPE even when create_type=False is set (SQLAlchemy 2.x bug).
    op.execute("""
        CREATE TABLE IF NOT EXISTS backup_logs (
            id           UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
            started_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
            completed_at TIMESTAMPTZ,
            status       backupstatus NOT NULL DEFAULT 'pending',
            size_bytes   BIGINT,
            destination  TEXT,
            error_message TEXT
        )
    """)


def downgrade() -> None:
    op.drop_table("backup_logs")
    op.execute("DROP TYPE IF EXISTS backupstatus")
