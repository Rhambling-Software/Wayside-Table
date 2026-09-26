"""Planning: an arc's soft delete, and the session a scene was made for (lane 6,
#732, PREP-4)

* **``campaign_arcs.deleted_at``**. Deleting an arc on Planning is undone from
  a banner ("Deleted “The Drowned Halls” [Undo]", IS-351), not confirmed with a
  question first (PR-019), so a delete has to be a soft one. Every read of the
  arcs leaves a deleted one out.
* **``scenes.session_id``** (→ ``sessions`` SET NULL): the session a scene was
  made for, from a prep sheet's Shelf section. Planning's scene library reads
  it as "Made for Session 14 · empty" (IS-349). Null for a scene made anywhere
  else, and for every scene made before this.

**Downgrade.** The old model has no soft delete, so an arc deleted since the
upgrade is deleted for good on the way down rather than coming back: the GM
deleted it, and nothing on the old page could undo it. Lost on the way down:
which session each scene was made for.

Revision ID: a7b9c1d3e5f6
Revises: b8c0d2e4f6a7
Create Date: 2026-09-26

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a7b9c1d3e5f6"
down_revision = "b8c0d2e4f6a7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE campaign_arcs ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ")
    op.execute(
        "ALTER TABLE scenes ADD COLUMN IF NOT EXISTS session_id UUID "
        "REFERENCES sessions (id) ON DELETE SET NULL"
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_scenes_session_id ON scenes (session_id)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_scenes_session_id")
    op.execute("ALTER TABLE scenes DROP COLUMN IF EXISTS session_id")
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = 'campaign_arcs'
                  AND column_name = 'deleted_at'
            ) THEN
                DELETE FROM campaign_arcs WHERE deleted_at IS NOT NULL;
            END IF;
        END
        $$
        """
    )
    op.execute("ALTER TABLE campaign_arcs DROP COLUMN IF EXISTS deleted_at")
