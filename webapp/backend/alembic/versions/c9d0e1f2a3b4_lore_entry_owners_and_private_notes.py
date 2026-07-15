"""lore entry owners, private notes, and member wiki links

Revision ID: c9d0e1f2a3b4
Revises: b1c2d3e4f5a
Create Date: 2026-05-04

Changes:
  lore_entries      — add player_private_notes
  lore_entry_versions — add pronouns, gm_notes, player_private_notes
  lore_entry_owners — new ownership table for player-character entries
  campaign_members  — add character_lore_entry_id
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "c9d0e1f2a3b4"
down_revision = "b1c2d3e4f5a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "lore_entries", sa.Column("player_private_notes", sa.Text(), nullable=True)
    )
    op.add_column(
        "lore_entry_versions", sa.Column("pronouns", sa.Text(), nullable=True)
    )
    op.add_column(
        "lore_entry_versions", sa.Column("gm_notes", sa.Text(), nullable=True)
    )
    op.add_column(
        "lore_entry_versions",
        sa.Column("player_private_notes", sa.Text(), nullable=True),
    )
    op.add_column(
        "campaign_members",
        sa.Column(
            "character_lore_entry_id", postgresql.UUID(as_uuid=True), nullable=True
        ),
    )
    op.create_foreign_key(
        "fk_campaign_members_character_lore_entry_id_lore_entries",
        "campaign_members",
        "lore_entries",
        ["character_lore_entry_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
        "lore_entry_owners",
        sa.Column("lore_entry_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "owner_role",
            sa.Enum("primary", "secondary", name="loreentryownerrole"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["lore_entry_id"], ["lore_entries.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("lore_entry_id", "user_id"),
    )
    op.create_index(
        "ix_lore_entry_owners_user_id",
        "lore_entry_owners",
        ["user_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_lore_entry_owners_user_id", table_name="lore_entry_owners")
    op.drop_table("lore_entry_owners")
    op.drop_constraint(
        "fk_campaign_members_character_lore_entry_id_lore_entries",
        "campaign_members",
        type_="foreignkey",
    )
    op.drop_column("campaign_members", "character_lore_entry_id")
    op.drop_column("lore_entry_versions", "player_private_notes")
    op.drop_column("lore_entry_versions", "gm_notes")
    op.drop_column("lore_entry_versions", "pronouns")
    op.drop_column("lore_entries", "player_private_notes")
    sa.Enum(name="loreentryownerrole").drop(op.get_bind(), checkfirst=False)
