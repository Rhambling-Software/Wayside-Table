"""the ``quest`` kind (lane 8 PR 4, #734, §3.7)

Adds the ``quest`` value to the ``loretype`` enum, on its own so the next
migration (``8f6a7b8c9d0e``) can create pages of that kind: PostgreSQL forbids
using a value added by ``ALTER TYPE ... ADD VALUE`` in the same transaction
that added it, and Alembic runs each migration in one transaction. Splitting
the enum change into its own revision, rather than an ``autocommit_block``
around only the ``ALTER TYPE`` inside a migration that also writes rows of the
new kind, keeps that rule impossible to violate by a later edit to this file.

Six groups become seven in ``WIKI_GROUPS`` once quests are pages (WIKI-2).

Revision ID: 8e5f6a7b8c9d
Revises: 8c3d4e5f6a7b
Create Date: 2026-09-27

"""

from alembic import op

revision = "8e5f6a7b8c9d"
down_revision = "8c3d4e5f6a7b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Postgres forbids ADD VALUE inside a transaction; Alembic is transactional.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE loretype ADD VALUE IF NOT EXISTS 'quest'")


def downgrade() -> None:
    # Intentionally a no-op: PostgreSQL has no safe way to drop a value from an
    # enum type without rewriting every dependent column, and the next
    # migration's downgrade already turns every quest page back into a
    # ``plot_threads`` row, so nothing live is left using the value. The extra
    # enum value is inert for older code, which never selects for it.
    pass
