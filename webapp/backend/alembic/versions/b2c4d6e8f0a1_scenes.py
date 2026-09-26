"""Scenes as their own table (#689, D33, D113, D114; lane 5)

Until now a scene was a free-text tag on each shelf card
(``shelf_cards.scene``). This makes it a row of the campaign:

* **``scenes``** — ``id``, ``campaign_id`` (CASCADE), ``name``, ``sort`` (the
  scene bar's order), ``deleted_at`` (a soft delete, for the undo),
  ``created_by`` (SET NULL), ``created_at``, ``updated_at``. Names are unique
  among a campaign's live scenes, ignoring case and spacing: a partial unique
  index on ``(campaign_id, lower(btrim(regexp_replace(name, '\\s+', ' ', 'g'))))
  WHERE deleted_at IS NULL``.
* **``shelf_cards.scene_id``** and **``shelf_pins.scene_id``** → ``scenes``
  ON DELETE SET NULL, indexed. A pin carries its card's scene, so a carried
  card arrives filed.

No Foundry map column (D113): pairing is a seam until v5.0.0 (#5, #6).

**The data (D114).** Per campaign, every card's non-blank ``scene`` is
cleaned (trimmed, inner whitespace collapsed) and names that match ignoring
case and spacing become **one** scene. Merging is lossless — a card keeps its
session and position, only the filing is shared — and a GM who meant two
"The docks" renames one. The merged scene takes the spelling used on the
most cards (the earliest on a tie), is made by whoever filed the first card
in it, dated by that card, and scenes are ordered by first use. A pin is
filed where its own card on the pin's first session is.

``shelf_cards.scene`` **stays** in the database, frozen: the ORM no longer
maps it and nothing writes it. The page that files by name keeps working
through the API, which now answers ``scene`` from the scene's name. The
column goes with that page (lane 5, PR 4b).

**Downgrade** writes each card's filing back into ``shelf_cards.scene`` as
its live scene's name (NULL for Unfiled, or a deleted scene — which is how
the app shows it), then drops the columns and the table. Lost on the way down,
because the old model has nowhere to keep them: empty scenes, deleted scenes,
the bar's order, and pins' scenes.

Revision ID: b2c4d6e8f0a1
Revises: a9b0c1d2e3f5
Create Date: 2026-09-25

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "b2c4d6e8f0a1"
down_revision = "a9b0c1d2e3f5"
branch_labels = None
depends_on = None


#: ``app.models.scene.SCENE_NAME_KEY_SQL``, over any column or expression.
def _key(expr: str) -> str:
    return f"lower(btrim(regexp_replace({expr}, '\\s+', ' ', 'g')))"


def _clean(expr: str) -> str:
    return f"btrim(regexp_replace({expr}, '\\s+', ' ', 'g'))"


def upgrade() -> None:
    # ── The shape ────────────────────────────────────────────────────────────
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS scenes (
            id           UUID PRIMARY KEY,
            campaign_id  UUID NOT NULL
                         REFERENCES campaigns (id) ON DELETE CASCADE,
            name         TEXT NOT NULL,
            sort         INTEGER NOT NULL DEFAULT 0,
            deleted_at   TIMESTAMPTZ,
            created_by   UUID REFERENCES users (id) ON DELETE SET NULL,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_scenes_campaign_id ON scenes (campaign_id)"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_scenes_campaign_name "
        f"ON scenes (campaign_id, {_key('name')}) WHERE deleted_at IS NULL"
    )
    for table in ("shelf_cards", "shelf_pins"):
        op.execute(
            f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS scene_id UUID "
            "REFERENCES scenes (id) ON DELETE SET NULL"
        )
        op.execute(
            f"CREATE INDEX IF NOT EXISTS ix_{table}_scene_id ON {table} (scene_id)"
        )

    # ── The data: one scene per name per campaign (D114) ─────────────────────
    # Only cards not yet filed, so running this twice finds nothing to do.
    op.execute(
        f"""
        CREATE TEMP TABLE l5s_uses AS
        SELECT c.id AS card_id,
               s.campaign_id,
               {_clean('c.scene')} AS clean,
               {_key('c.scene')} AS key,
               c.created_at,
               c.created_by
        FROM shelf_cards c
        JOIN sessions s ON s.id = c.session_id
        WHERE c.scene ~ '\\S'
          AND c.scene_id IS NULL
        """
    )
    op.execute(
        """
        CREATE TEMP TABLE l5s_spellings AS
        SELECT campaign_id, key, clean,
               row_number() OVER (
                   PARTITION BY campaign_id, key
                   ORDER BY count(*) DESC, min(created_at), clean
               ) AS rank
        FROM l5s_uses
        GROUP BY campaign_id, key, clean
        """
    )
    op.execute(
        """
        CREATE TEMP TABLE l5s_scenes AS
        SELECT coalesce(existing.id, gen_random_uuid()) AS id,
               u.campaign_id,
               u.key,
               sp.clean AS name,
               min(u.created_at) AS first_used,
               (array_agg(u.created_by ORDER BY u.created_at, u.card_id))[1]
                   AS created_by,
               existing.id IS NOT NULL AS exists_already
        FROM l5s_uses u
        JOIN l5s_spellings sp
          ON sp.campaign_id = u.campaign_id AND sp.key = u.key AND sp.rank = 1
        LEFT JOIN scenes existing
          ON existing.campaign_id = u.campaign_id
         AND existing.deleted_at IS NULL
         AND """
        + _key("existing.name")
        + """ = u.key
        GROUP BY u.campaign_id, u.key, sp.clean, existing.id
        """
    )
    op.execute(
        """
        INSERT INTO scenes
            (id, campaign_id, name, sort, created_by, created_at, updated_at)
        SELECT id, campaign_id, name,
               (SELECT count(*) FROM scenes o WHERE o.campaign_id = n.campaign_id)
               + row_number() OVER (
                     PARTITION BY campaign_id ORDER BY first_used, name
                 ) - 1,
               created_by, first_used, first_used
        FROM l5s_scenes n
        WHERE NOT exists_already
        """
    )
    op.execute(
        """
        UPDATE shelf_cards c
        SET scene_id = n.id
        FROM l5s_uses u
        JOIN l5s_scenes n ON n.campaign_id = u.campaign_id AND n.key = u.key
        WHERE c.id = u.card_id
        """
    )
    # A pin files its cards where its own card on its first session is.
    op.execute(
        """
        UPDATE shelf_pins p
        SET scene_id = c.scene_id
        FROM shelf_cards c
        WHERE c.pin_id = p.id
          AND c.session_id = p.start_session_id
          AND c.scene_id IS NOT NULL
          AND p.scene_id IS NULL
        """
    )
    op.execute("DROP TABLE l5s_scenes")
    op.execute("DROP TABLE l5s_spellings")
    op.execute("DROP TABLE l5s_uses")


def downgrade() -> None:
    # Each card's filing back as a name; Unfiled (or a deleted scene) is NULL.
    op.execute(
        """
        UPDATE shelf_cards c
        SET scene = (
            SELECT sc.name FROM scenes sc
            WHERE sc.id = c.scene_id AND sc.deleted_at IS NULL
        )
        """
    )
    for table in ("shelf_pins", "shelf_cards"):
        op.execute(f"DROP INDEX IF EXISTS ix_{table}_scene_id")
        op.execute(f"ALTER TABLE {table} DROP COLUMN IF EXISTS scene_id")
    op.execute("DROP TABLE IF EXISTS scenes")
