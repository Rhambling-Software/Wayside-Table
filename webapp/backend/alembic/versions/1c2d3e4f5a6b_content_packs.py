"""content packs and reference entries (#553)

The two tables behind imported rules and bestiary lookup. Quest Board ships no
game content of its own; a person loads content they hold, affirming at import
that they may, and everything needed to act on that later — provenance,
licence, the affirmation itself — lives on the pack row.

Written as raw SQL rather than through ``op.create_table``. Three reasons, all
of them things the builder handles badly or not at all here:

* ``CHECK ... IN (...)`` on TEXT is the house alternative to a PG enum
  (``game_system_schemas.status`` is the precedent), and ``sa.Enum`` inside
  ``op.create_table`` emits a spurious ``CREATE TYPE`` under SQLAlchemy 2.x.
* the partial unique indexes are the whole of the scope invariant, and reading
  them as SQL is how a reviewer checks that "one key per instance, one key per
  campaign" is actually what was written.
* ``search_vector`` is a stored generated column whose expression must match
  ``app.models.reference_entry.SEARCH_VECTOR_SQL`` exactly, and importing that
  constant into the migration would tie a historical migration to a module
  that will keep changing.

``traits`` is cast to text inside the tsvector expression rather than unnested:
a generated column's expression may not contain a subquery, and the JSON
punctuation tokenises away, so ``["undead","fire"]`` indexes as ``undead`` and
``fire``.

Revision ID: 1c2d3e4f5a6b
Revises: 0b1c2d3e4f5a
Create Date: 2026-09-08

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "1c2d3e4f5a6b"
down_revision = "0b1c2d3e4f5a"
branch_labels = None
depends_on = None


KINDS_SQL = (
    "'creature', 'spell', 'item', 'condition', 'action', 'rule', 'feat', "
    "'hazard', 'class', 'background', 'other'"
)

SEARCH_VECTOR_SQL = (
    "setweight(to_tsvector('english'::regconfig, coalesce(name, '')), 'A') || "
    "setweight(to_tsvector('english'::regconfig, coalesce(traits::text, '')), 'B') || "
    "setweight(to_tsvector('english'::regconfig, coalesce(summary, '')), 'B') || "
    "setweight(to_tsvector('english'::regconfig, coalesce(body_md, '')), 'C')"
)


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE content_packs (
            id                 UUID PRIMARY KEY,
            scope              TEXT NOT NULL,
            campaign_id        UUID REFERENCES campaigns(id) ON DELETE CASCADE,
            system_id          UUID NOT NULL
                                 REFERENCES game_systems(id) ON DELETE RESTRICT,
            key                TEXT NOT NULL,
            name               TEXT NOT NULL,
            version            TEXT,
            publisher          TEXT,
            description        TEXT,
            language           TEXT NOT NULL DEFAULT 'en',
            format             TEXT NOT NULL,
            source             JSONB NOT NULL DEFAULT '{}'::jsonb,
            licence            JSONB NOT NULL DEFAULT '{}'::jsonb,
            counts             JSONB NOT NULL DEFAULT '{}'::jsonb,
            status             TEXT NOT NULL DEFAULT 'active',
            status_detail      TEXT,
            default_visibility TEXT NOT NULL DEFAULT 'members',
            affirmation        JSONB NOT NULL DEFAULT '{}'::jsonb,
            imported_by        UUID REFERENCES users(id) ON DELETE SET NULL,
            imported_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
            created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
            disabled_at        TIMESTAMPTZ,
            disabled_by        UUID,
            CONSTRAINT ck_content_packs_scope
                CHECK (scope IN ('instance', 'campaign')),
            CONSTRAINT ck_content_packs_status
                CHECK (status IN ('importing', 'active', 'failed', 'disabled')),
            CONSTRAINT ck_content_packs_default_visibility
                CHECK (default_visibility IN ('members', 'gm')),
            CONSTRAINT ck_content_packs_scope_campaign
                CHECK (
                    (scope = 'campaign' AND campaign_id IS NOT NULL)
                    OR (scope = 'instance' AND campaign_id IS NULL)
                )
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_content_packs_instance_key "
        "ON content_packs (key) WHERE scope = 'instance'"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_content_packs_campaign_key "
        "ON content_packs (campaign_id, key) WHERE scope = 'campaign'"
    )
    op.execute(
        "CREATE INDEX ix_content_packs_campaign_id ON content_packs (campaign_id)"
    )
    op.execute("CREATE INDEX ix_content_packs_system_id ON content_packs (system_id)")
    op.execute(
        "CREATE INDEX ix_content_packs_system_id_status "
        "ON content_packs (system_id, status)"
    )

    op.execute(
        f"""
        CREATE TABLE reference_entries (
            id            UUID PRIMARY KEY,
            pack_id       UUID NOT NULL
                            REFERENCES content_packs(id) ON DELETE CASCADE,
            system_id     UUID NOT NULL
                            REFERENCES game_systems(id) ON DELETE RESTRICT,
            kind          TEXT NOT NULL,
            slug          TEXT NOT NULL,
            name          TEXT NOT NULL,
            level         NUMERIC,
            traits        JSONB NOT NULL DEFAULT '[]'::jsonb,
            summary       TEXT NOT NULL DEFAULT '',
            body_md       TEXT NOT NULL DEFAULT '',
            stats         JSONB,
            extra         JSONB NOT NULL DEFAULT '{{}}'::jsonb,
            visibility    TEXT NOT NULL DEFAULT 'members',
            source_ref    JSONB NOT NULL DEFAULT '{{}}'::jsonb,
            licence       JSONB,
            search_vector TSVECTOR GENERATED ALWAYS AS ({SEARCH_VECTOR_SQL}) STORED,
            created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_reference_entries_slug UNIQUE (pack_id, kind, slug),
            CONSTRAINT ck_reference_entries_kind CHECK (kind IN ({KINDS_SQL})),
            CONSTRAINT ck_reference_entries_visibility
                CHECK (visibility IN ('members', 'gm'))
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_reference_entries_pack_id ON reference_entries (pack_id)"
    )
    op.execute(
        "CREATE INDEX ix_reference_entries_search_vector "
        "ON reference_entries USING gin (search_vector)"
    )
    op.execute(
        "CREATE INDEX ix_reference_entries_system_id_kind "
        "ON reference_entries (system_id, kind)"
    )
    op.execute(
        "CREATE INDEX ix_reference_entries_name_prefix "
        "ON reference_entries (lower(name) text_pattern_ops)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS reference_entries")
    op.execute("DROP TABLE IF EXISTS content_packs")
