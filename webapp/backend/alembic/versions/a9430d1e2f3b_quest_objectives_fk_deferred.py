"""a quest objective's quest foreign key is deferred (#943)

One ``DELETE FROM campaigns`` reaches a quest objective that has a
``done_session_id`` by two routes at once: CASCADE through its quest page
(``quest_details`` / ``lore_entries``) and SET NULL through the session it was
done in. Postgres can run the SET NULL's update after the quest has already
gone, and ``quest_objectives_lore_entry_id_fkey`` then fails the update
because the row it points at is being deleted in the same statement.

Making that one constraint ``DEFERRABLE INITIALLY DEFERRED`` moves its check
to commit, by which point the objective is gone too. The columns and
``ON DELETE CASCADE`` are unchanged; it only changes *when* the constraint is
checked, so nothing that was valid becomes invalid.

**Downgrade** restores the immediate, non-deferrable constraint.

Revision ID: a9430d1e2f3b
Revises: 10e5f6a7b8c9
Create Date: 2026-09-30

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a9430d1e2f3b"
down_revision = "10e5f6a7b8c9"
branch_labels = None
depends_on = None

FK = "quest_objectives_lore_entry_id_fkey"


def _recreate(timing: str) -> None:
    op.execute(f"ALTER TABLE quest_objectives DROP CONSTRAINT IF EXISTS {FK}")
    op.execute(
        f"ALTER TABLE quest_objectives ADD CONSTRAINT {FK} "
        "FOREIGN KEY (lore_entry_id) REFERENCES quest_details (lore_entry_id) "
        f"ON DELETE CASCADE {timing}"
    )


def upgrade() -> None:
    _recreate("DEFERRABLE INITIALLY DEFERRED")


def downgrade() -> None:
    _recreate("NOT DEFERRABLE")
