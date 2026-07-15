"""Wiki redesign phase 1: gm_notes and summary on lore_entries,
lore_session_appearances table, migrate NPC tracker into lore_entries,
drop npcs and npc_appearances tables.

Revision ID: r8s9t0u1v2w3
Revises: q7r8s9t0u1v2
Create Date: 2026-04-22
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "r8s9t0u1v2w3"
down_revision = "q7r8s9t0u1v2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── 1. New columns on lore_entries ────────────────────────────────────────
    op.add_column("lore_entries", sa.Column("gm_notes", sa.Text(), nullable=True))
    op.add_column("lore_entries", sa.Column("summary", sa.Text(), nullable=True))

    # ── 2. lore_session_appearances join table ────────────────────────────────
    op.create_table(
        "lore_session_appearances",
        sa.Column(
            "lore_entry_id",
            UUID(as_uuid=True),
            sa.ForeignKey("lore_entries.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "session_id",
            UUID(as_uuid=True),
            sa.ForeignKey("sessions.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )

    # ── 3. Migrate NPC tracker rows into lore_entries ─────────────────────────
    # Copy each NPC as an entry_type='npc' lore entry, preserving all auditing
    # fields. The 'description' field maps to 'body' (NPC body may be null —
    # use an empty string as fallback since body is NOT NULL on lore_entries).
    op.execute("""
        INSERT INTO lore_entries (
            id, campaign_id, entry_type, title, pronouns, body,
            gm_notes, summary,
            linked_session_id, proposed_for_entry_id,
            created_by, created_at, updated_at,
            proposed_by_bot, bot_proposed_at
        )
        SELECT
            id,
            campaign_id,
            'npc'::loretype,
            name,
            pronouns,
            COALESCE(description, ''),
            NULL,
            NULL,
            NULL,
            NULL,
            created_by,
            created_at,
            updated_at,
            false,
            NULL
        FROM npcs
        ON CONFLICT (id) DO NOTHING
    """)

    # Migrate npc_appearances into lore_session_appearances
    op.execute("""
        INSERT INTO lore_session_appearances (lore_entry_id, session_id, created_at)
        SELECT npc_id, session_id, created_at
        FROM npc_appearances
        ON CONFLICT DO NOTHING
    """)

    # ── 4. Drop old NPC tables ────────────────────────────────────────────────
    op.drop_table("npc_appearances")
    op.drop_table("npcs")


def downgrade() -> None:
    # Recreate npcs table
    op.create_table(
        "npcs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "campaign_id",
            UUID(as_uuid=True),
            sa.ForeignKey("campaigns.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("pronouns", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("tags", JSONB(), nullable=False, server_default="[]"),
        sa.Column(
            "created_by",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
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
    )

    # Recreate npc_appearances table
    op.create_table(
        "npc_appearances",
        sa.Column(
            "npc_id",
            UUID(as_uuid=True),
            sa.ForeignKey("npcs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "session_id",
            UUID(as_uuid=True),
            sa.ForeignKey("sessions.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )

    # Restore NPC rows from lore_entries (best-effort — tags JSONB will be empty)
    op.execute("""
        INSERT INTO npcs (id, campaign_id, name, pronouns, description, tags, created_by, created_at, updated_at)
        SELECT id, campaign_id, title, pronouns, NULLIF(body, ''), '[]'::jsonb, created_by, created_at, updated_at
        FROM lore_entries
        WHERE entry_type = 'npc'
        ON CONFLICT (id) DO NOTHING
    """)

    # Restore npc_appearances
    op.execute("""
        INSERT INTO npc_appearances (npc_id, session_id, created_at)
        SELECT lsa.lore_entry_id, lsa.session_id, lsa.created_at
        FROM lore_session_appearances lsa
        JOIN lore_entries le ON le.id = lsa.lore_entry_id
        WHERE le.entry_type = 'npc'
        ON CONFLICT DO NOTHING
    """)

    op.drop_table("lore_session_appearances")
    op.drop_column("lore_entries", "summary")
    op.drop_column("lore_entries", "gm_notes")
