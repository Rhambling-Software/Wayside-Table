"""A party that is still an audience can't be deleted from under it (#1672).

``atlases``, ``maps``, ``map_markers`` and ``shelf_reveals`` name the party that
may see them in ``audience_party_id``. Their foreign keys said ``ON DELETE SET
NULL``, and an empty value there means the campaign's main party. They now
refuse, like the other audiences, so the database holds the rule
``party_service.delete_party`` already applies.

Every audience's check now waits for the end of the transaction. Deleting a
campaign cascades to its parties and to what is shown to them, and a check made
at once can run before the cascade has reached a marker or a post, which would
refuse the whole deletion: a map marker did. Which one runs first depends on
the order the constraints were made in, so all nine wait, not only the four
above.

No row changes.

**Downgrade** restores ``ON DELETE SET NULL`` and the immediate checks.

Revision ID: f1672a1b2c3d
Revises: f1673a1b2c3d
Create Date: 2026-12-24

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "f1672a1b2c3d"
down_revision = "f1673a1b2c3d"
branch_labels = None
depends_on = None

_TABLES = ("atlases", "maps", "map_markers", "shelf_reveals")
# Already refused, but at once.
_WAIT = {
    "lore_entries": "fk_lore_entries_audience_party_id",
    "lore_relationships": "lore_relationships_audience_party_id_fkey",
    "reputation_changes": "reputation_changes_audience_party_id_fkey",
    "discussion_threads": "discussion_threads_audience_party_id_fkey",
    "discussion_posts": "discussion_posts_audience_party_id_fkey",
}


def _replace(rule: str) -> None:
    for table in _TABLES:
        name = f"{table}_audience_party_id_fkey"
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}")
        op.execute(
            f"ALTER TABLE {table} ADD CONSTRAINT {name} "
            f"FOREIGN KEY (audience_party_id) REFERENCES parties (id) {rule}"
        )


def _when(rule: str) -> None:
    for table, name in _WAIT.items():
        op.execute(f"ALTER TABLE {table} ALTER CONSTRAINT {name} {rule}")


def upgrade() -> None:
    _replace("DEFERRABLE INITIALLY DEFERRED")
    _when("DEFERRABLE INITIALLY DEFERRED")


def downgrade() -> None:
    # A table with a check still waiting can't be altered. The same goes for a
    # later migration that writes to one of these tables and then alters it.
    op.execute("SET CONSTRAINTS ALL IMMEDIATE")
    _when("NOT DEFERRABLE")
    _replace("ON DELETE SET NULL")
