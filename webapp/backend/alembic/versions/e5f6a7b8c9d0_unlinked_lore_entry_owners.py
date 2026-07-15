"""Preserve imported lore entry owners for unlinked member stubs.

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-05-04 00:00:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = "e5f6a7b8c9d0"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "unlinked_lore_entry_owners",
        sa.Column("lore_entry_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("unlinked_member_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "owner_role",
            sa.Enum(
                "primary", "secondary", name="loreentryownerrole", create_type=False
            ),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["lore_entry_id"], ["lore_entries.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["unlinked_member_id"], ["unlinked_members.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("lore_entry_id", "unlinked_member_id"),
    )


def downgrade() -> None:
    op.drop_table("unlinked_lore_entry_owners")
