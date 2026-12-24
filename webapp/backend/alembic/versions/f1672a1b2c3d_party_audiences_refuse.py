"""A party that is still an audience can't be deleted from under it (#1672).

``atlases``, ``maps``, ``map_markers`` and ``shelf_reveals`` name the party that
may see them in ``audience_party_id``. Their foreign keys said ``ON DELETE SET
NULL``, and an empty value there means the campaign's main party. They now
refuse, like the other audiences, so the database holds the rule
``party_service.delete_party`` already applies.

No row changes.

**Downgrade** restores ``ON DELETE SET NULL``.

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


def _replace(on_delete: str) -> None:
    for table in _TABLES:
        name = f"{table}_audience_party_id_fkey"
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}")
        op.execute(
            f"ALTER TABLE {table} ADD CONSTRAINT {name} "
            f"FOREIGN KEY (audience_party_id) REFERENCES parties (id){on_delete}"
        )


def upgrade() -> None:
    _replace("")


def downgrade() -> None:
    _replace(" ON DELETE SET NULL")
