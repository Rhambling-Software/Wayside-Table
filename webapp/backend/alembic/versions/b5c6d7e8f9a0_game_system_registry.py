"""game system registry + campaign linkage (#133)

Adds the ``game_systems`` table (a small registry of TTRPG rulesets a
campaign may optionally link to) seeded with three built-in rows — D&D 5e,
Pathfinder 2e, and a system-agnostic "Generic" fallback — at fixed,
well-known ids. Adds ``campaigns.game_system_id`` (nullable FK, ON DELETE SET
NULL) so a campaign can link to a registry row without disturbing its
existing free-text ``game_system`` column.

Revision ID: b5c6d7e8f9a0
Revises: a3b4c5d6e7f8
Create Date: 2026-07-18

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import UUID

revision = "b5c6d7e8f9a0"
down_revision = "a3b4c5d6e7f8"
branch_labels = None
depends_on = None

# Keep these in sync with app.services.game_system_service.BUILTIN_SYSTEMS —
# that module mirrors the same fixed ids so the test harness (which builds
# tables via create_all, not migrations) can self-heal the same rows.
_DND5E_ID = "5e5e5e5e-5e5e-5e5e-5e5e-5e5e5e5e5e5e"
_PF2E_ID = "2e2e2e2e-2e2e-2e2e-2e2e-2e2e2e2e2e2e"
_GENERIC_ID = "00000000-0000-0000-0000-000000000001"

_DND5E_PROMPT_HINT = (
    "D&D 5th Edition characters are built from a class (e.g. Fighter, Wizard, "
    "Cleric) and level 1-20, with six ability scores (STR, DEX, CON, INT, WIS, "
    "CHA) driving checks and saves. Combat tracks Armor Class (AC) and Hit "
    "Points (HP); monsters are rated by Challenge Rating (CR) to gauge "
    "difficulty."
)
_PF2E_PROMPT_HINT = (
    "Pathfinder Second Edition characters combine an ancestry, heritage, "
    "background, and class, advancing through levels 1-20. Actions resolve on "
    "a four-degree success scale (critical success, success, failure, "
    "critical failure). Combat tracks Armor Class (AC) and Hit Points (HP); "
    "monsters are rated by a numeric creature level."
)


def upgrade() -> None:
    op.create_table(
        "game_systems",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("short_name", sa.Text(), nullable=False),
        sa.Column("publisher", sa.Text(), nullable=True),
        sa.Column(
            "aliases",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("prompt_hint", sa.Text(), nullable=True),
        sa.Column("foundry_system_id", sa.Text(), nullable=True),
        sa.Column(
            "is_builtin", sa.Boolean(), nullable=False, server_default="true"
        ),
        sa.Column(
            "is_active", sa.Boolean(), nullable=False, server_default="true"
        ),
        sa.Column("created_by", UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key", name="uq_game_systems_key"),
    )

    op.execute(
        sa.text(
            """
            INSERT INTO game_systems
                (id, key, name, short_name, publisher, aliases, prompt_hint,
                 foundry_system_id, is_builtin, is_active)
            VALUES
                (CAST(:id AS uuid), :key, :name, :short_name, :publisher,
                 CAST(:aliases AS jsonb), :prompt_hint, :foundry_system_id,
                 true, true)
            ON CONFLICT (id) DO NOTHING
            """
        ).bindparams(
            id=_DND5E_ID,
            key="dnd5e",
            name="Dungeons & Dragons 5th Edition",
            short_name="D&D 5e",
            publisher="Wizards of the Coast",
            aliases='["5e", "dnd 5e", "d&d 5e", "dnd5e", "dungeons and dragons", "dnd"]',
            prompt_hint=_DND5E_PROMPT_HINT,
            foundry_system_id="dnd5e",
        )
    )
    op.execute(
        sa.text(
            """
            INSERT INTO game_systems
                (id, key, name, short_name, publisher, aliases, prompt_hint,
                 foundry_system_id, is_builtin, is_active)
            VALUES
                (CAST(:id AS uuid), :key, :name, :short_name, :publisher,
                 CAST(:aliases AS jsonb), :prompt_hint, :foundry_system_id,
                 true, true)
            ON CONFLICT (id) DO NOTHING
            """
        ).bindparams(
            id=_PF2E_ID,
            key="pf2e",
            name="Pathfinder Second Edition",
            short_name="PF2e",
            publisher="Paizo",
            aliases='["pf2e", "pf2", "pathfinder 2e", "pathfinder second edition", "pathfinder2e"]',
            prompt_hint=_PF2E_PROMPT_HINT,
            foundry_system_id="pf2e",
        )
    )
    op.execute(
        sa.text(
            """
            INSERT INTO game_systems
                (id, key, name, short_name, publisher, aliases, prompt_hint,
                 foundry_system_id, is_builtin, is_active)
            VALUES
                (CAST(:id AS uuid), :key, :name, :short_name, NULL,
                 CAST(:aliases AS jsonb), NULL, NULL, true, true)
            ON CONFLICT (id) DO NOTHING
            """
        ).bindparams(
            id=_GENERIC_ID,
            key="generic",
            name="Generic / System-Agnostic",
            short_name="Generic",
            aliases="[]",
        )
    )

    op.add_column(
        "campaigns",
        sa.Column("game_system_id", UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_campaigns_game_system_id",
        "campaigns",
        "game_systems",
        ["game_system_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_campaigns_game_system_id", "campaigns", type_="foreignkey"
    )
    op.drop_column("campaigns", "game_system_id")
    op.drop_table("game_systems")
