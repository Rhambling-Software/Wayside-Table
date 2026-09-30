"""character sheets and stat blocks on the server (lane 11 PR 3, #737)

The schema half of lane 11 (contract §3.1). **No data**: today's stat blocks
become sheets in ``11b2c3d4e5f6`` (PR 7, D205), and the built-in definitions
are self-healed from ``app/sheets/builtin/`` by
``sheet_definitions_service.ensure_builtin`` (at start-up, and on first use),
the pattern ``ensure_builtin_systems`` set.

* ``sheet_definitions`` — one row per (system, entity kind, version) (D220).
* ``character_sheets`` — a sheet belongs to its wiki page (D202):
  ``lore_entry_id`` only, NULL only while ``status = 'creating'``.
* ``character_sheet_versions`` — the source half after a save.
* ``reference_entries.fields`` — structured content per kind (§3.3).
* ``ck_reference_entries_kind`` gains ``ancestry`` and ``heritage``.
* ``shelf_cards.resources`` — a rules-monster card's own HP (D207).
* ``campaigns.advancement`` — ``xp`` or ``milestone`` (D204).

**Downgrade** drops everything this made. A reference record of a kind the
older CHECK does not know (``ancestry``/``heritage``) cannot survive it, so
those records are deleted first; nothing before this revision could have
imported one.

Revision ID: 11a1b2c3d4e5
Revises: a9430d1e2f3b
Create Date: 2026-09-30

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "11a1b2c3d4e5"
down_revision = "a9430d1e2f3b"
branch_labels = None
depends_on = None

#: ``app.reference.adapters.base.KINDS`` before and after (a test holds the
#: second equal to it).
OLD_KINDS_SQL = (
    "'creature', 'spell', 'item', 'condition', 'action', 'rule', 'feat', "
    "'hazard', 'class', 'background', 'other'"
)
KINDS_SQL = OLD_KINDS_SQL + ", 'ancestry', 'heritage'"
#: ``app.models.campaign.ADVANCEMENT_MODES`` (a test holds them equal).
ADVANCEMENT_SQL = "'xp', 'milestone'"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE sheet_definitions (
            id               UUID PRIMARY KEY,
            system_id        UUID NOT NULL REFERENCES game_systems (id) ON DELETE RESTRICT,
            entity_kind      TEXT NOT NULL,
            version          INTEGER NOT NULL,
            status           TEXT NOT NULL DEFAULT 'active',
            source           TEXT NOT NULL,
            pack_id          UUID REFERENCES content_packs (id) ON DELETE SET NULL,
            key              TEXT NOT NULL,
            name             TEXT NOT NULL,
            licence          JSONB,
            definition       JSONB NOT NULL,
            digest           TEXT NOT NULL,
            fixtures_report  JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_sheet_definitions_version
                UNIQUE (system_id, entity_kind, version),
            CONSTRAINT ck_sheet_definitions_entity_kind
                CHECK (entity_kind IN ('character', 'creature', 'group')),
            CONSTRAINT ck_sheet_definitions_version CHECK (version >= 1),
            CONSTRAINT ck_sheet_definitions_status
                CHECK (status IN ('draft', 'active', 'deprecated')),
            CONSTRAINT ck_sheet_definitions_source
                CHECK (source IN ('builtin', 'pack', 'generated'))
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_sheet_definitions_system_kind_status "
        "ON sheet_definitions (system_id, entity_kind, status)"
    )

    op.execute(
        """
        CREATE TABLE character_sheets (
            id                  UUID PRIMARY KEY,
            campaign_id         UUID NOT NULL REFERENCES campaigns (id) ON DELETE CASCADE,
            lore_entry_id       UUID REFERENCES lore_entries (id) ON DELETE CASCADE,
            definition_id       UUID NOT NULL REFERENCES sheet_definitions (id) ON DELETE RESTRICT,
            system_id           UUID NOT NULL REFERENCES game_systems (id) ON DELETE RESTRICT,
            entity_kind         TEXT NOT NULL,
            definition_version  INTEGER NOT NULL,
            status              TEXT NOT NULL DEFAULT 'active',
            data                JSONB NOT NULL DEFAULT '{}'::jsonb,
            entries             JSONB NOT NULL DEFAULT '[]'::jsonb,
            resources           JSONB NOT NULL DEFAULT '{}'::jsonb,
            overrides           JSONB NOT NULL DEFAULT '{}'::jsonb,
            field_visibility    JSONB NOT NULL DEFAULT '{}'::jsonb,
            locked_paths        JSONB NOT NULL DEFAULT '[]'::jsonb,
            rolls_log           JSONB NOT NULL DEFAULT '[]'::jsonb,
            source_ref          JSONB NOT NULL DEFAULT '{}'::jsonb,
            version             INTEGER NOT NULL DEFAULT 1,
            resources_rev       INTEGER NOT NULL DEFAULT 0,
            created_by          UUID REFERENCES users (id) ON DELETE SET NULL,
            updated_by          UUID REFERENCES users (id) ON DELETE SET NULL,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_character_sheets_entity_kind
                CHECK (entity_kind IN ('character', 'creature', 'group')),
            CONSTRAINT ck_character_sheets_status
                CHECK (status IN ('creating', 'active')),
            CONSTRAINT ck_character_sheets_page
                CHECK (status = 'creating' OR lore_entry_id IS NOT NULL)
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_character_sheets_campaign_id ON character_sheets (campaign_id)"
    )
    op.execute(
        "CREATE INDEX ix_character_sheets_definition_id "
        "ON character_sheets (definition_id)"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_character_sheets_lore_entry "
        "ON character_sheets (lore_entry_id) WHERE lore_entry_id IS NOT NULL"
    )

    op.execute(
        """
        CREATE TABLE character_sheet_versions (
            id                  UUID PRIMARY KEY,
            sheet_id            UUID NOT NULL REFERENCES character_sheets (id) ON DELETE CASCADE,
            number              INTEGER NOT NULL,
            kind                TEXT NOT NULL,
            summary             TEXT NOT NULL DEFAULT '',
            definition_version  INTEGER NOT NULL,
            data                JSONB NOT NULL,
            entries             JSONB NOT NULL,
            overrides           JSONB NOT NULL,
            field_visibility    JSONB NOT NULL,
            locked_paths        JSONB NOT NULL,
            author_id           UUID REFERENCES users (id) ON DELETE SET NULL,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_character_sheet_versions_number UNIQUE (sheet_id, number),
            CONSTRAINT ck_character_sheet_versions_kind CHECK (kind IN (
                'save', 'creation', 'level_before', 'level_up', 'restore',
                'conversion', 'import', 'migration'))
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_character_sheet_versions_sheet_created "
        "ON character_sheet_versions (sheet_id, created_at DESC)"
    )

    op.execute(
        "ALTER TABLE reference_entries "
        "ADD COLUMN fields JSONB NOT NULL DEFAULT '{}'::jsonb"
    )
    op.execute(
        "ALTER TABLE reference_entries DROP CONSTRAINT IF EXISTS ck_reference_entries_kind"
    )
    op.execute(
        "ALTER TABLE reference_entries ADD CONSTRAINT ck_reference_entries_kind "
        f"CHECK (kind IN ({KINDS_SQL}))"
    )

    op.execute("ALTER TABLE shelf_cards ADD COLUMN resources JSONB")

    op.execute(
        "ALTER TABLE campaigns ADD COLUMN advancement TEXT NOT NULL DEFAULT 'xp'"
    )
    op.execute(
        "ALTER TABLE campaigns ADD CONSTRAINT ck_campaigns_advancement "
        f"CHECK (advancement IN ({ADVANCEMENT_SQL}))"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE campaigns DROP CONSTRAINT IF EXISTS ck_campaigns_advancement")
    op.execute("ALTER TABLE campaigns DROP COLUMN IF EXISTS advancement")

    op.execute("ALTER TABLE shelf_cards DROP COLUMN IF EXISTS resources")

    op.execute(
        "DELETE FROM reference_entries WHERE kind IN ('ancestry', 'heritage')"
    )
    op.execute(
        "ALTER TABLE reference_entries DROP CONSTRAINT IF EXISTS ck_reference_entries_kind"
    )
    op.execute(
        "ALTER TABLE reference_entries ADD CONSTRAINT ck_reference_entries_kind "
        f"CHECK (kind IN ({OLD_KINDS_SQL}))"
    )
    op.execute("ALTER TABLE reference_entries DROP COLUMN IF EXISTS fields")

    op.execute("DROP TABLE IF EXISTS character_sheet_versions")
    op.execute("DROP TABLE IF EXISTS character_sheets")
    op.execute("DROP TABLE IF EXISTS sheet_definitions")
