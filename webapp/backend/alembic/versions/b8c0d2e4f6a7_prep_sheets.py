"""Prep sheets, their items, and a pin's shelf start (lane 6, #732, D38–D41)

Until now a session's prep was one text field, ``sessions.beat_notes``. The
prep sheet (PREP-1) is a document, kept for good (D39):

* **``prep_sheets``**, one per session, made on its first save. ``want`` is
  "What I want from this session"; ``plan`` is the drafted plan (D38), which
  the GM may edit; ``plan_result_id`` (→ ``generation_results`` SET NULL) and
  ``plan_drafted_at`` say which run drafted it and when;
  ``inputs_changed_at`` is set when ``want`` or the beats change after that
  (IS-329). ``version`` is the autosave's conflict token (D40). The beats stay
  in ``sessions.beat_notes``, a named contract, and are saved under this
  version.
* **``prep_items``**, what was put into a sheet. ``session_id`` NULL is For
  later (IS-352). ``section`` is ``generated``, ``rules`` or ``wiki`` (P10);
  ``kind`` is the source's, with a ``snapshot`` the block renders from when
  the source has gone, as shelf cards do. ``pin_id`` is the one pin an item
  and its shelf card share (D39); ``removed_at`` is Remove, with an undo.
* **``shelf_pins.shelf_start_session_id``** (→ ``sessions`` SET NULL, P3):
  a pin always rides the later **sheets** from ``start_session_id``, but the
  later **shelves** only from here. NULL means the pin is on the sheets only.
  The backfill sets it to ``start_session_id`` for every existing pin — they
  were all made at the table, and have always ridden the shelves from there —
  and runs only when the column is made, so a second run never puts a
  sheet-only pin on the shelves.

**Downgrade.** The old model has one start, and every pin rides the shelves
from it. A sheet-only pin would start filling every later shelf, so it is
deleted; a pin shelved later than it was pinned starts at its shelf start, so
no earlier shelf gains a card. Lost on the way down: the sheets (what the GM
wanted, and the plan), their items, sheet-only pins, and the sessions a pin
rode on the sheets before it reached a shelf. The beats are on the session and
are untouched.

Revision ID: b8c0d2e4f6a7
Revises: e5f7a9b1c3d4
Create Date: 2026-09-26

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "b8c0d2e4f6a7"
down_revision = "e5f7a9b1c3d4"
branch_labels = None
depends_on = None

#: ``app.models.prep_item``'s CHECKs (a test holds them equal).
ITEM_SECTION_CHECK = "section IN ('generated', 'rules', 'wiki')"
ITEM_KIND_CHECK = "kind IN ('generation', 'lore', 'rule', 'note')"


def upgrade() -> None:
    # ── The sheet ────────────────────────────────────────────────────────────
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS prep_sheets (
            id                 UUID PRIMARY KEY,
            campaign_id        UUID NOT NULL
                               REFERENCES campaigns (id) ON DELETE CASCADE,
            session_id         UUID NOT NULL UNIQUE
                               REFERENCES sessions (id) ON DELETE CASCADE,
            want               TEXT,
            plan               JSONB,
            plan_result_id     UUID
                               REFERENCES generation_results (id) ON DELETE SET NULL,
            plan_drafted_at    TIMESTAMPTZ,
            inputs_changed_at  TIMESTAMPTZ,
            version            INTEGER NOT NULL DEFAULT 1,
            updated_by         UUID REFERENCES users (id) ON DELETE SET NULL,
            created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_prep_sheets_campaign_id "
        "ON prep_sheets (campaign_id)"
    )

    # ── The pin's shelf start (P3), backfilled once ──────────────────────────
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = 'shelf_pins'
                  AND column_name = 'shelf_start_session_id'
            ) THEN
                ALTER TABLE shelf_pins ADD COLUMN shelf_start_session_id UUID
                    REFERENCES sessions (id) ON DELETE SET NULL;
                UPDATE shelf_pins SET shelf_start_session_id = start_session_id;
            END IF;
        END
        $$
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_shelf_pins_shelf_start_session_id "
        "ON shelf_pins (shelf_start_session_id)"
    )

    # ── What was put into a sheet ────────────────────────────────────────────
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS prep_items (
            id                    UUID PRIMARY KEY,
            campaign_id           UUID NOT NULL
                                  REFERENCES campaigns (id) ON DELETE CASCADE,
            session_id            UUID
                                  REFERENCES sessions (id) ON DELETE CASCADE,
            section               TEXT NOT NULL,
            kind                  TEXT NOT NULL,
            generation_result_id  UUID
                                  REFERENCES generation_results (id) ON DELETE SET NULL,
            lore_entry_id         UUID
                                  REFERENCES lore_entries (id) ON DELETE SET NULL,
            reference_entry_id    UUID
                                  REFERENCES reference_entries (id) ON DELETE SET NULL,
            snapshot              JSONB NOT NULL DEFAULT '{{}}'::jsonb,
            pin_id                UUID
                                  REFERENCES shelf_pins (id) ON DELETE SET NULL,
            sort                  INTEGER NOT NULL DEFAULT 0,
            removed_at            TIMESTAMPTZ,
            created_by            UUID REFERENCES users (id) ON DELETE SET NULL,
            created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_prep_items_section CHECK ({ITEM_SECTION_CHECK}),
            CONSTRAINT ck_prep_items_kind CHECK ({ITEM_KIND_CHECK})
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_prep_items_campaign_id "
        "ON prep_items (campaign_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_prep_items_session_id "
        "ON prep_items (session_id)"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_prep_items_pin_id ON prep_items (pin_id)")
    # The history sweep asks "does a live item keep this run?" (lane 6 PR 2).
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_prep_items_live_generation_result "
        "ON prep_items (generation_result_id) WHERE removed_at IS NULL"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS prep_items")
    op.execute("DELETE FROM shelf_pins WHERE shelf_start_session_id IS NULL")
    op.execute(
        "UPDATE shelf_pins SET start_session_id = shelf_start_session_id "
        "WHERE shelf_start_session_id <> start_session_id"
    )
    op.execute("DROP INDEX IF EXISTS ix_shelf_pins_shelf_start_session_id")
    op.execute("ALTER TABLE shelf_pins DROP COLUMN IF EXISTS shelf_start_session_id")
    op.execute("DROP TABLE IF EXISTS prep_sheets")
