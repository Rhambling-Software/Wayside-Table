"""multiple characters per player (#330)

`campaign_members` carried one character inline across five columns, so a player
running a main and a familiar — or one who dies in session 12 and is replaced —
had every line they spoke attributed to whichever single name the row held.

Two tables:

* `campaign_characters` — one row per character, owned by a membership via a
  composite FK so a character cannot outlive it. A partial unique index enforces
  at most one active character per member, because "exactly one active" is what
  every read path assumes and two browser tabs would otherwise race into two.
* `session_character_overrides` — which character a member was running for one
  specific session. Without it, correcting a member's character to reflect a
  mid-campaign swap rewrites the past: re-running attribution over an old
  session (#421, #397) would label it with the character they run *now*.

**Expand only — nothing is dropped or rewritten.** The five
`campaign_members.character_*` columns are backfilled into `campaign_characters`
and then left in place, unmapped by the ORM. That is deliberate:

* A downgrade is `DROP TABLE` twice. No data is ever at risk, on a database
  holding recordings that cannot be re-made.
* The one row shape that would lose something on a contract — a member who set a
  character sheet URL but never named the character — keeps its data in the old
  column instead of being backfilled under an invented name like "Unnamed
  character", which would then appear as a transcript speaker label.

Dropping the columns is a separate contract migration, once this has run in
production and the old values are provably unread.

Revision ID: c4d5e6f7a8b0
Revises: b3c4d5e6f7a9
Create Date: 2026-08-26

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "c4d5e6f7a8b0"
down_revision = "b3c4d5e6f7a9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "campaign_characters",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("campaign_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("pronouns", sa.Text(), nullable=True),
        sa.Column("lore_entry_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("sheet_url", sa.Text(), nullable=True),
        sa.Column("sheet_notes", sa.Text(), nullable=True),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "position", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["campaign_id", "user_id"],
            ["campaign_members.campaign_id", "campaign_members.user_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["lore_entry_id"], ["lore_entries.id"], ondelete="SET NULL"
        ),
    )
    op.create_index(
        "ix_campaign_characters_campaign_user",
        "campaign_characters",
        ["campaign_id", "user_id"],
    )
    op.create_index(
        "ix_campaign_characters_campaign", "campaign_characters", ["campaign_id"]
    )
    op.create_index(
        "uq_campaign_characters_one_active",
        "campaign_characters",
        ["campaign_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )

    op.create_table(
        "session_character_overrides",
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("character_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("session_id", "user_id"),
        sa.ForeignKeyConstraint(["session_id"], ["sessions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["character_id"], ["campaign_characters.id"], ondelete="CASCADE"
        ),
    )

    # Backfill. Every member with a named character gets exactly one active
    # character carrying all five of the old values, so nothing needs a GM to
    # touch it. Members whose character_name is NULL or blank get no row —
    # they had no character before and still have none.
    op.execute(
        """
        INSERT INTO campaign_characters (
            id, campaign_id, user_id, name, pronouns,
            lore_entry_id, sheet_url, sheet_notes, is_active, position
        )
        SELECT
            gen_random_uuid(),
            campaign_id,
            user_id,
            btrim(character_name),
            character_pronouns,
            character_lore_entry_id,
            character_sheet_url,
            character_sheet_notes,
            true,
            0
        FROM campaign_members
        WHERE character_name IS NOT NULL AND btrim(character_name) <> ''
        """
    )


def downgrade() -> None:
    # The source columns were never dropped, so this is a clean reversal: the
    # pre-#330 values are still sitting in campaign_members exactly as they were.
    op.drop_table("session_character_overrides")
    op.drop_index("uq_campaign_characters_one_active", table_name="campaign_characters")
    op.drop_index("ix_campaign_characters_campaign", table_name="campaign_characters")
    op.drop_index(
        "ix_campaign_characters_campaign_user", table_name="campaign_characters"
    )
    op.drop_table("campaign_characters")
