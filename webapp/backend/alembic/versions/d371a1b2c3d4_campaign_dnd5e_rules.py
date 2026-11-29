"""Which D&D 5e rules a campaign uses (D371, #1399).

``campaigns.dnd5e_rules``: ``2024`` (SRD 5.2.1) or ``2014`` (SRD 5.1). Every
existing campaign starts at ``2024``, which is what Quest Board assumed before
the setting existed. It is read only for a 5e campaign.

Revision ID: d371a1b2c3d4
Revises: e9007a1b2c3d
Create Date: 2026-11-29

**Downgrade** drops the constraint and the column; nothing else refers to it.
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "d371a1b2c3d4"
down_revision = "e9007a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE campaigns ADD COLUMN dnd5e_rules TEXT NOT NULL DEFAULT '2024'"
    )
    op.execute(
        "ALTER TABLE campaigns ADD CONSTRAINT ck_campaigns_dnd5e_rules "
        "CHECK (dnd5e_rules IN ('2024', '2014'))"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE campaigns DROP CONSTRAINT IF EXISTS ck_campaigns_dnd5e_rules"
    )
    op.execute("ALTER TABLE campaigns DROP COLUMN IF EXISTS dnd5e_rules")
