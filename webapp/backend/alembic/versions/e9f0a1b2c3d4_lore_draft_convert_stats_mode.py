"""lore draft convert_stats mode + review notes (#145)

Adds the ``convert_stats`` value to the ``loredraftmode`` enum and a nullable
``current_stats_notes`` JSONB column to ``lore_entry_drafts``. The convert_stats
flow MAPS an entry's existing free-form data (body + loose ``sidebar_fields``)
into a schema-validated ``stats`` envelope (staged in the existing
``current_stats`` column) for GM review, carrying per-field confidence/source in
``current_stats_notes`` for the review UI only. It never rewrites the prose or
the loose sidebar rows.

GOTCHA: PostgreSQL cannot ``ALTER TYPE ... ADD VALUE`` inside a transaction, and
Alembic runs migrations transactionally. The enum value is therefore added inside
an ``autocommit_block``. The (transactional) column add follows outside it — the
new enum value is not *used* by any DML here, so the "can't use a new enum value
in the same transaction it was added" rule does not apply.

Revision ID: e9f0a1b2c3d4
Revises: d8e9f0a1b2c3
Create Date: 2026-07-18

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "e9f0a1b2c3d4"
down_revision = "d8e9f0a1b2c3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Postgres forbids ADD VALUE inside a transaction; Alembic is transactional.
    with op.get_context().autocommit_block():
        op.execute(
            "ALTER TYPE loredraftmode ADD VALUE IF NOT EXISTS 'convert_stats'"
        )

    op.add_column(
        "lore_entry_drafts",
        sa.Column(
            "current_stats_notes",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("lore_entry_drafts", "current_stats_notes")
    # Intentionally NOT removing the 'convert_stats' enum value: PostgreSQL has no
    # safe way to drop a value from an enum type (it would require rewriting every
    # dependent column and could orphan existing rows). The extra value is inert
    # for older code paths, so it is left in place on downgrade.
