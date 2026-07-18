"""versioned stat schemas + lore stats storage (#139)

Adds the ``game_system_schemas`` table (a versioned, per-entry-type description
of the structured stat fields a game system supports) seeded with v1 ``active``
schemas for the two built-in systems that ship one — D&D 5e and Pathfinder 2e —
loaded from the JSON files under ``app/game_systems/<key>/schema_v1.json``. Also
adds a nullable ``stats`` JSONB envelope column to ``lore_entries`` and
``lore_entry_versions`` so a lore entry can carry a validated stat block and
snapshot it into its version history.

The ``status`` column is plain TEXT + a CHECK constraint (not a PG enum) so new
statuses can be added without a type migration.

Revision ID: c7d8e9f0a1b2
Revises: b5c6d7e8f9a0
Create Date: 2026-07-18

"""

import json
import uuid
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import UUID

revision = "c7d8e9f0a1b2"
down_revision = "b5c6d7e8f9a0"
branch_labels = None
depends_on = None

# Fixed built-in system ids — keep in sync with
# app.services.game_system_service.BUILTIN_SYSTEMS and the #133 seed migration.
_DND5E_ID = "5e5e5e5e-5e5e-5e5e-5e5e-5e5e5e5e5e5e"
_PF2E_ID = "2e2e2e2e-2e2e-2e2e-2e2e-2e2e2e2e2e2e"

# app/game_systems/, resolved relative to this migration file
# (alembic/versions/ -> backend/ -> app/game_systems).
_SCHEMA_DIR = Path(__file__).resolve().parents[2] / "app" / "game_systems"


def _load_definition(key: str) -> str:
    """Load a built-in schema JSON file and return it as a JSON string."""
    path = _SCHEMA_DIR / key / "schema_v1.json"
    with path.open(encoding="utf-8") as fh:
        return json.dumps(json.load(fh))


def _insert_schema(system_id: str, key: str) -> None:
    op.execute(
        sa.text(
            """
            INSERT INTO game_system_schemas
                (id, system_id, version, status, definition)
            VALUES
                (CAST(:id AS uuid), CAST(:system_id AS uuid), :version,
                 :status, CAST(:definition AS jsonb))
            ON CONFLICT (system_id, version) DO NOTHING
            """
        ).bindparams(
            id=str(uuid.uuid4()),
            system_id=system_id,
            version=1,
            status="active",
            definition=_load_definition(key),
        )
    )


def upgrade() -> None:
    op.create_table(
        "game_system_schemas",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("system_id", UUID(as_uuid=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'active'"),
        ),
        sa.Column(
            "definition",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["system_id"], ["game_systems.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "system_id", "version", name="uq_game_system_schema_version"
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'active', 'deprecated')",
            name="ck_game_system_schema_status",
        ),
    )
    op.create_index(
        op.f("ix_game_system_schemas_system_id"),
        "game_system_schemas",
        ["system_id"],
    )

    _insert_schema(_DND5E_ID, "dnd5e")
    _insert_schema(_PF2E_ID, "pf2e")

    op.add_column(
        "lore_entries",
        sa.Column(
            "stats", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
    )
    op.add_column(
        "lore_entry_versions",
        sa.Column(
            "stats", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
    )


def downgrade() -> None:
    op.drop_column("lore_entry_versions", "stats")
    op.drop_column("lore_entries", "stats")
    op.drop_index(
        op.f("ix_game_system_schemas_system_id"),
        table_name="game_system_schemas",
    )
    op.drop_table("game_system_schemas")
