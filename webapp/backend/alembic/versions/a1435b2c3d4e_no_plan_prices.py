"""The plan prices go (#1143, step 6)

Plans and billing are a server add-on's now, so nothing reads the
``plan_pricing`` setting. Only a hosted server could ever have saved one, and
there has been none.

**Downgrade** saves the default prices again, which is what an older version
uses when none are saved.

Revision ID: a1435b2c3d4e
Revises: a1434b2c3d4e
Create Date: 2026-12-27
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a1435b2c3d4e"
down_revision = "a1434b2c3d4e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DELETE FROM app_settings WHERE key = 'plan_pricing'")


def downgrade() -> None:
    op.execute(
        "INSERT INTO app_settings (key, value) VALUES ('plan_pricing', "
        """'{"slot_price_monthly": 4.0, "credit_block_price": 1.0, """
        """"credit_block_size": 60, "credits_per_hour": 60}'::jsonb) """
        "ON CONFLICT (key) DO NOTHING"
    )
