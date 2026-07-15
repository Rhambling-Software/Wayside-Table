"""unlinked_members table for campaign import stubs

Revision ID: a0b1c2d3e4f5
Revises: z6a7b8c9d0e1
Create Date: 2026-04-25

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision = "a0b1c2d3e4f5"
down_revision = "z6a7b8c9d0e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if "unlinked_members" not in inspector.get_table_names():
        op.create_table(
            "unlinked_members",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column(
                "campaign_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("campaigns.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("display_name", sa.Text(), nullable=False),
            sa.Column(
                "role",
                postgresql.ENUM("gm", "player", name="memberrole", create_type=False),
                nullable=False,
            ),
            sa.Column("character_name", sa.Text(), nullable=True),
            sa.Column("character_pronouns", sa.Text(), nullable=True),
            sa.Column("character_sheet_url", sa.Text(), nullable=True),
            sa.Column("character_sheet_notes", sa.Text(), nullable=True),
            sa.Column("original_joined_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
        )
    index_names = {index["name"] for index in inspector.get_indexes("unlinked_members")}
    if "ix_unlinked_members_campaign_id" not in index_names:
        op.create_index(
            "ix_unlinked_members_campaign_id", "unlinked_members", ["campaign_id"]
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if "unlinked_members" not in inspector.get_table_names():
        return
    index_names = {index["name"] for index in inspector.get_indexes("unlinked_members")}
    if "ix_unlinked_members_campaign_id" in index_names:
        op.drop_index("ix_unlinked_members_campaign_id", table_name="unlinked_members")
    op.drop_table("unlinked_members")
