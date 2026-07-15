"""Add lore entry aliases for non-destructive renames.

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-05-04 00:00:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = "f6a7b8c9d0e1"
down_revision = "e5f6a7b8c9d0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "lore_entry_aliases",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("lore_entry_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("alias", sa.Text(), nullable=False),
        sa.Column("start_session_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("end_session_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["end_session_id"], ["sessions.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["lore_entry_id"], ["lore_entries.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["start_session_id"], ["sessions.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_lore_entry_aliases_lore_entry_id", "lore_entry_aliases", ["lore_entry_id"]
    )


def downgrade() -> None:
    op.drop_index(
        "ix_lore_entry_aliases_lore_entry_id", table_name="lore_entry_aliases"
    )
    op.drop_table("lore_entry_aliases")
