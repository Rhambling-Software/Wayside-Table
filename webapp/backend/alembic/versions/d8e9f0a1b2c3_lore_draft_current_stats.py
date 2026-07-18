"""lore draft staged stats envelope (#142)

Adds a nullable ``current_stats`` JSONB column to ``lore_entry_drafts`` so the
``generate_statblock`` flow can stage a schema-validated stat envelope
(``{system, schema_version, values, visibility}``) for GM review alongside the
existing ``current_sidebar_fields`` markdown/infobox rows. Only the
schema-targeted stat-block path populates it; every other flow (and the #130
free-form fallback) leaves it NULL.

Revision ID: d8e9f0a1b2c3
Revises: c7d8e9f0a1b2
Create Date: 2026-07-18

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "d8e9f0a1b2c3"
down_revision = "c7d8e9f0a1b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "lore_entry_drafts",
        sa.Column(
            "current_stats",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("lore_entry_drafts", "current_stats")
