"""A GM's own random tables: ``campaign_tables`` (#1858)

One row per table: its name and its results, in order. Nothing is filled in:
the tables that come with Wayside Table are in its code.

**Downgrade** drops the table, and every table the GMs wrote with it.

Revision ID: a1858b2c3d4e
Revises: a1868b2c3d4e
Create Date: 2027-01-02

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a1858b2c3d4e"
down_revision = "a1868b2c3d4e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE campaign_tables (
            id UUID PRIMARY KEY,
            campaign_id UUID NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            results JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_campaign_tables_campaign_id ON campaign_tables (campaign_id)"
    )


def downgrade() -> None:
    """Deletes the tables the GMs wrote."""
    op.execute("DROP TABLE IF EXISTS campaign_tables")
