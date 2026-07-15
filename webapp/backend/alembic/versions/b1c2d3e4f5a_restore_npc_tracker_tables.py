"""Restore NPC tracker tables from lore data when missing.

Revision ID: b1c2d3e4f5a
Revises: a0b1c2d3e4f5
Create Date: 2026-05-04

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql


revision = "b1c2d3e4f5a"
down_revision = "a0b1c2d3e4f5"
branch_labels = None
depends_on = None


def _table_names(inspector) -> set[str]:
    return set(inspector.get_table_names())


def _column_names(inspector, table_name: str) -> set[str]:
    return {column["name"] for column in inspector.get_columns(table_name)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    table_names = _table_names(inspector)

    if "npcs" not in table_names:
        op.create_table(
            "npcs",
            sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("campaign_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("name", sa.Text(), nullable=False),
            sa.Column("pronouns", sa.Text(), nullable=True),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column(
                "tags",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'[]'::jsonb"),
            ),
            sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(
                ["campaign_id"], ["campaigns.id"], ondelete="CASCADE"
            ),
            sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        inspector = inspect(bind)
    else:
        npc_columns = _column_names(inspector, "npcs")
        if "pronouns" not in npc_columns:
            op.add_column("npcs", sa.Column("pronouns", sa.Text(), nullable=True))
            inspector = inspect(bind)

    npc_indexes = {index["name"] for index in inspector.get_indexes("npcs")}
    if "ix_npcs_campaign_id" not in npc_indexes:
        op.create_index("ix_npcs_campaign_id", "npcs", ["campaign_id"])

    table_names = _table_names(inspector)
    if "npc_appearances" not in table_names:
        op.create_table(
            "npc_appearances",
            sa.Column("npc_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(["npc_id"], ["npcs.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(
                ["session_id"], ["sessions.id"], ondelete="CASCADE"
            ),
            sa.PrimaryKeyConstraint("npc_id", "session_id"),
        )

    # Rehydrate the tracker from lore data for databases that previously had
    # the NPC tables dropped by the wiki redesign migration.
    op.execute(
        """
        INSERT INTO npcs (id, campaign_id, name, pronouns, description, tags, created_by, created_at, updated_at)
        SELECT
            id,
            campaign_id,
            title,
            pronouns,
            NULLIF(body, ''),
            '[]'::jsonb,
            created_by,
            created_at,
            updated_at
        FROM lore_entries
        WHERE entry_type = 'npc'
        ON CONFLICT (id) DO NOTHING
        """
    )

    op.execute(
        """
        INSERT INTO npc_appearances (npc_id, session_id, created_at)
        SELECT
            lsa.lore_entry_id,
            lsa.session_id,
            lsa.created_at
        FROM lore_session_appearances lsa
        JOIN lore_entries le ON le.id = lsa.lore_entry_id
        WHERE le.entry_type = 'npc'
        ON CONFLICT DO NOTHING
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    table_names = _table_names(inspector)
    if "npc_appearances" in table_names:
        op.drop_table("npc_appearances")
    if "npcs" in table_names:
        npc_indexes = {index["name"] for index in inspector.get_indexes("npcs")}
        if "ix_npcs_campaign_id" in npc_indexes:
            op.drop_index("ix_npcs_campaign_id", table_name="npcs")
        op.drop_table("npcs")
