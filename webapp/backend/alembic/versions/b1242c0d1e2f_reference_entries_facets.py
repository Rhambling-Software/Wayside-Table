"""reference entries: facets for the rules browser's filters (#1242)

Revision ID: b1242c0d1e2f
Revises: a1269b0c1d2e
Create Date: 2026-11-02

`reference_entries.facets`, JSONB NOT NULL DEFAULT '{}': the values a game
system's browse filters query (a spell's tradition and rank, a creature's size,
an item's price in copper), filled from the system's browse definition. Reading
them out of `fields` unpacked every row's whole description; on the PF2e pack a
spell filter took ~100 ms and takes ~5 ms from here. One GIN index
(`jsonb_path_ops`) serves the choice, multi and flag filters.

The migration does not fill the column. Every row starts at `{}`, and the
worker fills it at start (`app.tasks.content_pack_tasks.refill_facets`, also
`python -m app.cli refill_facets`) from the shipped definitions, so a refill is
the same code path every time. Until it has run, a filter finds nothing.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "b1242c0d1e2f"
down_revision = "a1269b0c1d2e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "reference_entries",
        sa.Column(
            "facets",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.execute(
        "CREATE INDEX ix_reference_entries_facets ON reference_entries "
        "USING gin (facets jsonb_path_ops)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_reference_entries_facets")
    op.drop_column("reference_entries", "facets")
