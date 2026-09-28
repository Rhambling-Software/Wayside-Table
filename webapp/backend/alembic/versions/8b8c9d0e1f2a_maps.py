"""The map: atlases, maps, markers, links and trail stops (lane 8 PR 6,
#734, §3.9).

**Tables**, all new; nothing here touches an existing column.

* ``atlases`` — a chain of maps for one campaign.
* ``maps`` — one image (``image_path``, relative to
  ``media_root/private`` — see ``app.services.files_service`` and W7),
  tiled by ``app.tasks.map_tiles`` into a ``z/x/y`` pyramid under the same
  private subtree. ``tiles_status`` tracks "Cutting it into tiles".
* ``map_markers`` — a pin, by kind (place, quest, note, holding, portal,
  danger), with an audience of its own (lane 7's model, like a wiki page's).
  ``revealed_at`` records a GM-only marker widened by "Reveal it…"; the undo
  narrows it straight back to ``gm`` (§3.9 — only a ``gm``-audience marker is
  ever revealed, so there is exactly one prior state to return to).
* ``map_links`` — a travel link between two markers (IS-071).
* ``trail_stops`` — one stop on a party's route (IS-077, IS-093).
  ``days_on_road`` is a count, never a date (D102, W5).

**Two circular references**, both resolved with ``use_alter`` at the ORM
level and the matching two-step DDL here: ``atlases.root_map_id`` points at
``maps.id`` (a map cannot exist before its atlas, but the atlas needs to name
one of its maps as the root), and ``maps.parent_marker_id`` points at
``map_markers.id`` (a marker cannot exist before its map, but a nested map
needs to name the marker that zooms into it). Both foreign keys are added
with a separate ``ALTER TABLE`` after every table exists, and dropped first
on the way down.

**Privacy is enforced by the reader, not by this migration** (W7): every
column here is data, and it is ``app.routers.maps`` and
``app.services.map_audience`` that refuse a caller outside a map's audience,
the exact split lane 8 PR 5 used for handouts. This migration only gives
those readers something to check against.

**No notification kind.** Nothing here writes to the bell (unlike PR 5's
``handout_shown``): a map reveal is on-screen only, in keeping with how a
wiki page's own audience change is silent today. ``ck_notifications_kind``
and ``ck_notifications_subject_type`` are untouched, so this migration keeps
whatever union ``8a7b8c9d0e1f`` (lane 8 PR 5) left in force.

**Downgrade** drops every table this migration creates, in dependency order
(dropping the two ``use_alter`` foreign keys before their tables).

Revision ID: 8b8c9d0e1f2a
Revises: 8a7b8c9d0e1f
Create Date: 2026-09-27

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "8b8c9d0e1f2a"
down_revision = "8a7b8c9d0e1f"
branch_labels = None
depends_on = None

#: The five audience kinds (lane 7's model) — the migration spells the same
#: list every audience CHECK in the app does.
AUDIENCE_KINDS_SQL = "'table', 'party', 'mine', 'chosen', 'gm'"
TILE_STATUSES_SQL = "'none', 'cutting', 'ready', 'failed'"
MARKER_KINDS_SQL = "'place', 'quest', 'note', 'holding', 'portal', 'danger'"


def upgrade() -> None:
    # ── Atlases ──────────────────────────────────────────────────────────
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS atlases (
            id                 UUID PRIMARY KEY,
            campaign_id        UUID NOT NULL
                               REFERENCES campaigns (id) ON DELETE CASCADE,
            name               TEXT NOT NULL,
            root_map_id        UUID,
            audience_kind      TEXT NOT NULL DEFAULT 'table',
            audience_user_id   UUID REFERENCES users (id) ON DELETE SET NULL,
            audience_party_id  UUID REFERENCES parties (id) ON DELETE SET NULL,
            created_by         UUID REFERENCES users (id) ON DELETE SET NULL,
            created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_atlases_audience_kind
                CHECK (audience_kind IN ({AUDIENCE_KINDS_SQL}))
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_atlases_campaign_id ON atlases (campaign_id)"
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS atlas_audience_people (
            id           UUID PRIMARY KEY,
            atlas_id     UUID NOT NULL REFERENCES atlases (id) ON DELETE CASCADE,
            user_id      UUID REFERENCES users (id) ON DELETE CASCADE,
            character_id UUID REFERENCES campaign_characters (id) ON DELETE CASCADE,
            CONSTRAINT ck_atlas_audience_people_who
                CHECK (num_nonnulls(user_id, character_id) = 1)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_atlas_audience_people_atlas_id "
        "ON atlas_audience_people (atlas_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_atlas_audience_people_user_id "
        "ON atlas_audience_people (user_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_atlas_audience_people_character_id "
        "ON atlas_audience_people (character_id)"
    )

    # ── Maps ─────────────────────────────────────────────────────────────
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS maps (
            id                     UUID PRIMARY KEY,
            campaign_id            UUID NOT NULL
                                   REFERENCES campaigns (id) ON DELETE CASCADE,
            atlas_id               UUID NOT NULL
                                   REFERENCES atlases (id) ON DELETE CASCADE,
            parent_marker_id       UUID,
            name                   TEXT NOT NULL,
            scale_label            TEXT,
            image_path             TEXT,
            width                  INTEGER,
            height                 INTEGER,
            bytes                  INTEGER,
            tiles_status           TEXT NOT NULL DEFAULT 'none',
            tiles_failure_reason   TEXT,
            audience_kind          TEXT NOT NULL DEFAULT 'table',
            audience_user_id       UUID REFERENCES users (id) ON DELETE SET NULL,
            audience_party_id      UUID REFERENCES parties (id) ON DELETE SET NULL,
            created_by             UUID REFERENCES users (id) ON DELETE SET NULL,
            created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_maps_audience_kind
                CHECK (audience_kind IN ({AUDIENCE_KINDS_SQL})),
            CONSTRAINT ck_maps_tiles_status
                CHECK (tiles_status IN ({TILE_STATUSES_SQL}))
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_maps_campaign_id ON maps (campaign_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_maps_atlas_id ON maps (atlas_id)")

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS map_audience_people (
            id           UUID PRIMARY KEY,
            map_id       UUID NOT NULL REFERENCES maps (id) ON DELETE CASCADE,
            user_id      UUID REFERENCES users (id) ON DELETE CASCADE,
            character_id UUID REFERENCES campaign_characters (id) ON DELETE CASCADE,
            CONSTRAINT ck_map_audience_people_who
                CHECK (num_nonnulls(user_id, character_id) = 1)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_map_audience_people_map_id "
        "ON map_audience_people (map_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_map_audience_people_user_id "
        "ON map_audience_people (user_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_map_audience_people_character_id "
        "ON map_audience_people (character_id)"
    )

    # atlases.root_map_id -> maps.id, added now that both tables exist
    # (use_alter on the ORM side; see the module docstring).
    op.execute(
        "ALTER TABLE atlases ADD CONSTRAINT fk_atlases_root_map_id "
        "FOREIGN KEY (root_map_id) REFERENCES maps (id) ON DELETE SET NULL"
    )

    # ── Markers ──────────────────────────────────────────────────────────
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS map_markers (
            id                 UUID PRIMARY KEY,
            map_id             UUID NOT NULL REFERENCES maps (id) ON DELETE CASCADE,
            x                  DOUBLE PRECISION NOT NULL,
            y                  DOUBLE PRECISION NOT NULL,
            kind               TEXT NOT NULL,
            label              TEXT NOT NULL,
            line               TEXT,
            lore_entry_id      UUID REFERENCES lore_entries (id) ON DELETE SET NULL,
            child_map_id       UUID REFERENCES maps (id) ON DELETE SET NULL,
            org_entry_id       UUID REFERENCES lore_entries (id) ON DELETE SET NULL,
            created_by         UUID REFERENCES users (id) ON DELETE SET NULL,
            created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
            audience_kind      TEXT NOT NULL DEFAULT 'table',
            audience_user_id   UUID REFERENCES users (id) ON DELETE SET NULL,
            audience_party_id  UUID REFERENCES parties (id) ON DELETE SET NULL,
            revealed_at        TIMESTAMPTZ,
            CONSTRAINT ck_map_markers_audience_kind
                CHECK (audience_kind IN ({AUDIENCE_KINDS_SQL})),
            CONSTRAINT ck_map_markers_kind
                CHECK (kind IN ({MARKER_KINDS_SQL}))
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_map_markers_map_id ON map_markers (map_id)"
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS map_marker_audience_people (
            id           UUID PRIMARY KEY,
            marker_id    UUID NOT NULL REFERENCES map_markers (id) ON DELETE CASCADE,
            user_id      UUID REFERENCES users (id) ON DELETE CASCADE,
            character_id UUID REFERENCES campaign_characters (id) ON DELETE CASCADE,
            CONSTRAINT ck_map_marker_audience_people_who
                CHECK (num_nonnulls(user_id, character_id) = 1)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_map_marker_audience_people_marker_id "
        "ON map_marker_audience_people (marker_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_map_marker_audience_people_user_id "
        "ON map_marker_audience_people (user_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_map_marker_audience_people_character_id "
        "ON map_marker_audience_people (character_id)"
    )

    # maps.parent_marker_id -> map_markers.id, added now that both tables
    # exist (use_alter on the ORM side; see the module docstring).
    op.execute(
        "ALTER TABLE maps ADD CONSTRAINT fk_maps_parent_marker_id "
        "FOREIGN KEY (parent_marker_id) REFERENCES map_markers (id) ON DELETE SET NULL"
    )

    # ── Links ────────────────────────────────────────────────────────────
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS map_links (
            id              UUID PRIMARY KEY,
            from_marker_id  UUID NOT NULL
                            REFERENCES map_markers (id) ON DELETE CASCADE,
            to_marker_id    UUID NOT NULL
                            REFERENCES map_markers (id) ON DELETE CASCADE,
            note            TEXT,
            audience_kind   TEXT NOT NULL DEFAULT 'table',
            CONSTRAINT ck_map_links_audience_kind
                CHECK (audience_kind IN ({AUDIENCE_KINDS_SQL}))
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_map_links_from_marker_id "
        "ON map_links (from_marker_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_map_links_to_marker_id "
        "ON map_links (to_marker_id)"
    )

    # ── Trail stops ──────────────────────────────────────────────────────
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS trail_stops (
            id             UUID PRIMARY KEY,
            party_id       UUID NOT NULL REFERENCES parties (id) ON DELETE CASCADE,
            session_id     UUID REFERENCES sessions (id) ON DELETE SET NULL,
            marker_id      UUID REFERENCES map_markers (id) ON DELETE SET NULL,
            map_id         UUID REFERENCES maps (id) ON DELETE SET NULL,
            x              DOUBLE PRECISION,
            y              DOUBLE PRECISION,
            days_on_road   INTEGER,
            created_by     UUID REFERENCES users (id) ON DELETE SET NULL,
            created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_trail_stops_where CHECK (
                (marker_id IS NOT NULL)
                OR (map_id IS NOT NULL AND x IS NOT NULL AND y IS NOT NULL)
            )
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_trail_stops_party_id ON trail_stops (party_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS trail_stops")
    op.execute("DROP TABLE IF EXISTS map_links")

    op.execute("ALTER TABLE maps DROP CONSTRAINT IF EXISTS fk_maps_parent_marker_id")
    op.execute("DROP TABLE IF EXISTS map_marker_audience_people")
    op.execute("DROP TABLE IF EXISTS map_markers")

    op.execute("ALTER TABLE atlases DROP CONSTRAINT IF EXISTS fk_atlases_root_map_id")
    op.execute("DROP TABLE IF EXISTS map_audience_people")
    op.execute("DROP TABLE IF EXISTS maps")

    op.execute("DROP TABLE IF EXISTS atlas_audience_people")
    op.execute("DROP TABLE IF EXISTS atlases")
