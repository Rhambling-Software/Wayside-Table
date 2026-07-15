"""Expand lore entry types from 6 to 13 categories.

Old values: location, faction, npc, item, event, other
New values: player_character, npc, settlement, country, geography,
            organization, deity, business, historical_event, artifact,
            creature, concept, document

Data mapping:
  location  → geography
  faction   → organization
  npc       → npc
  item      → artifact
  event     → historical_event
  other     → concept

Revision ID: p6q7r8s9t0u1
Revises: o5p6q7r8s9t0
Create Date: 2026-04-22
"""

from alembic import op
import sqlalchemy as sa

revision = "p6q7r8s9t0u1"
down_revision = "o5p6q7r8s9t0"
branch_labels = None
depends_on = None

_NEW_VALUES = (
    "player_character",
    "npc",
    "settlement",
    "country",
    "geography",
    "organization",
    "deity",
    "business",
    "historical_event",
    "artifact",
    "creature",
    "concept",
    "document",
)

_OLD_VALUES = ("location", "faction", "npc", "item", "event", "other")


def upgrade() -> None:
    # 1. Create the new enum type.
    op.execute(
        "CREATE TYPE loretype_new AS ENUM ("
        "'player_character', 'npc', 'settlement', 'country', 'geography', "
        "'organization', 'deity', 'business', 'historical_event', 'artifact', "
        "'creature', 'concept', 'document'"
        ")"
    )

    # 2. Add a temporary text column, copy data with remapping, then swap.
    op.add_column("lore_entries", sa.Column("entry_type_new", sa.Text(), nullable=True))
    op.execute("""
        UPDATE lore_entries SET entry_type_new = CASE entry_type::text
            WHEN 'location'  THEN 'geography'
            WHEN 'faction'   THEN 'organization'
            WHEN 'npc'       THEN 'npc'
            WHEN 'item'      THEN 'artifact'
            WHEN 'event'     THEN 'historical_event'
            WHEN 'other'     THEN 'concept'
            ELSE 'concept'
        END
    """)

    # 3. Drop the old enum column and rename the new one.
    op.drop_column("lore_entries", "entry_type")
    op.execute(
        "ALTER TABLE lore_entries "
        "ALTER COLUMN entry_type_new TYPE loretype_new "
        "USING entry_type_new::loretype_new"
    )
    op.alter_column(
        "lore_entries", "entry_type_new", new_column_name="entry_type", nullable=False
    )

    # 4. Drop the old enum.
    op.execute("DROP TYPE loretype")

    # 5. Rename the new enum to the canonical name.
    op.execute("ALTER TYPE loretype_new RENAME TO loretype")


def downgrade() -> None:
    op.execute(
        "CREATE TYPE loretype_old AS ENUM ("
        "'location', 'faction', 'npc', 'item', 'event', 'other'"
        ")"
    )
    op.add_column("lore_entries", sa.Column("entry_type_old", sa.Text(), nullable=True))
    op.execute("""
        UPDATE lore_entries SET entry_type_old = CASE entry_type::text
            WHEN 'geography'      THEN 'location'
            WHEN 'settlement'     THEN 'location'
            WHEN 'country'        THEN 'location'
            WHEN 'organization'   THEN 'faction'
            WHEN 'npc'            THEN 'npc'
            WHEN 'artifact'       THEN 'item'
            WHEN 'historical_event' THEN 'event'
            WHEN 'concept'        THEN 'other'
            WHEN 'player_character' THEN 'npc'
            WHEN 'deity'          THEN 'faction'
            WHEN 'business'       THEN 'location'
            WHEN 'creature'       THEN 'other'
            WHEN 'document'       THEN 'other'
            ELSE 'other'
        END
    """)
    op.drop_column("lore_entries", "entry_type")
    op.execute(
        "ALTER TABLE lore_entries "
        "ALTER COLUMN entry_type_old TYPE loretype_old "
        "USING entry_type_old::loretype_old"
    )
    op.alter_column(
        "lore_entries", "entry_type_old", new_column_name="entry_type", nullable=False
    )
    op.execute("DROP TYPE loretype")
    op.execute("ALTER TYPE loretype_old RENAME TO loretype")
