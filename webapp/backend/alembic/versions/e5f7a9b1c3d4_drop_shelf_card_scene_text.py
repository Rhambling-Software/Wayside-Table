"""Drop the frozen free-text ``shelf_cards.scene`` (#689, D33; lane 5, #731)

``b2c4d6e8f0a1`` made scenes rows of the campaign and filed every card by
``scene_id``, but left the old ``scene`` text column in place, frozen and
unmapped, so the old shelf page (``SessionShelf.jsx``) kept working on main
while Table mode was built. That page is gone (lane 5, PR 4a), nothing in the
app reads or writes the column — the ORM has not mapped it since
``b2c4d6e8f0a1``, and the API answers ``scene`` from the live scene's name — so
it goes.

**Downgrade** puts the column back and writes each card's filing into it as its
live scene's name (NULL for Unfiled, or a scene that has been deleted), which is
what ``b2c4d6e8f0a1``'s own downgrade does and then relies on. The frozen text
is not recoverable, and does not need to be: the filing it held is in
``scene_id``.

Revision ID: e5f7a9b1c3d4
Revises: 7e5afe7a1b2c
Create Date: 2026-09-26

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "e5f7a9b1c3d4"
down_revision = "7e5afe7a1b2c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE shelf_cards DROP COLUMN IF EXISTS scene")


def downgrade() -> None:
    op.execute("ALTER TABLE shelf_cards ADD COLUMN IF NOT EXISTS scene TEXT")
    op.execute(
        """
        UPDATE shelf_cards c
        SET scene = (
            SELECT sc.name FROM scenes sc
            WHERE sc.id = c.scene_id AND sc.deleted_at IS NULL
        )
        """
    )
