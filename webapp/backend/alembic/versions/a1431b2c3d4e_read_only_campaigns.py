"""Campaigns that can be read and not changed (#1143, step 4).

``read_only_since`` is set while a campaign is read-only, and
``read_only_reason`` is the sentence its members read
(``app.services.campaign_access``).

**Downgrade** lets every campaign be changed again.

Revision ID: a1431b2c3d4e
Revises: a1430b2c3d4e
Create Date: 2026-12-27
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a1431b2c3d4e"
down_revision = "a1430b2c3d4e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE campaigns ADD COLUMN read_only_since TIMESTAMPTZ, "
        "ADD COLUMN read_only_reason TEXT"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE campaigns DROP COLUMN read_only_since, "
        "DROP COLUMN read_only_reason"
    )
