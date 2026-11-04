"""Names already offered in a campaign: ``name_offers`` (#1257)

The built-in name generator never offers the same name twice in a campaign. The
memory is one row per name offered: the campaign and the name as compared
(``name_key``: case-folded, punctuation gone, spaces collapsed). A draw leaves
out every key here and every live wiki page's title and aliases.

**Downgrade** drops the table (the campaign forgets what it was offered; the
generator may then offer a name again).

Revision ID: a1257b0c1d2e
Revises: f1280a0b1c2d
Create Date: 2026-11-03

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a1257b0c1d2e"
down_revision = "f1280a0b1c2d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE name_offers (
            campaign_id UUID NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
            name_key TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (campaign_id, name_key)
        )
        """
    )


def downgrade() -> None:
    """Drops the memory of what each campaign was offered."""
    op.execute("DROP TABLE IF EXISTS name_offers")
