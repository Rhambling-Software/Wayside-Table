"""The pronoun mix for a campaign's generated people (#1376, D378).

``campaigns.pronoun_mix`` JSONB, nullable: the weights generated people's
pronouns are rolled from, and the opt-in sets (neopronouns, sets a GM typed in
five forms). NULL is the default mix (she/her 40, he/him 40, they/them and the
mixed sets 20, Q284 (b)), so every existing campaign rolls the default without
a backfill.

Revision ID: b1376a1b2c3d
Revises: f1513a1b2c3d
Create Date: 2026-12-02

**Downgrade** drops the column; nothing else refers to it.
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "b1376a1b2c3d"
down_revision = "f1513a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE campaigns ADD COLUMN IF NOT EXISTS pronoun_mix JSONB")


def downgrade() -> None:
    op.execute("ALTER TABLE campaigns DROP COLUMN IF EXISTS pronoun_mix")
