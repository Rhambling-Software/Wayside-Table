"""lore draft promote mode (#247)

Adds the ``promote`` value to the ``loredraftmode`` enum. The promote flow
(shelf card → wiki entry) creates the target entry immediately from the card's
scratch content (a stub) when it is brand new, then runs an AI clean/merge draft
on it through the existing per-entry draft rail. No new columns are needed — the
new material captured this session rides in the existing ``last_directive``
column.

GOTCHA: PostgreSQL cannot ``ALTER TYPE ... ADD VALUE`` inside a transaction, and
Alembic runs migrations transactionally. The enum value is therefore added inside
an ``autocommit_block`` (mirrors the convert_stats migration, e9f0a1b2c3d4). No
DML uses the new value in this migration, so the "can't use a new enum value in
the same transaction it was added" rule does not apply.

Revision ID: c8d9e0f1a2b3
Revises: b7c8d9e0f1a2
Create Date: 2026-07-24

"""

from alembic import op

revision = "c8d9e0f1a2b3"
down_revision = "b7c8d9e0f1a2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Postgres forbids ADD VALUE inside a transaction; Alembic is transactional.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE loredraftmode ADD VALUE IF NOT EXISTS 'promote'")


def downgrade() -> None:
    # Intentionally NOT removing the 'promote' enum value: PostgreSQL has no safe
    # way to drop a value from an enum type (it would require rewriting every
    # dependent column and could orphan existing rows). The extra value is inert
    # for older code paths, so it is left in place on downgrade.
    pass
