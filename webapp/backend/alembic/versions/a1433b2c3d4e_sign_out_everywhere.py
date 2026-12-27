"""Profile → Signing in (#1148, part 2)

``users.session_number`` is raised by "Sign out everywhere": a session carries
the number it began with, and only the current one counts. ``provider_used_at``
is the last sign-in through the identity provider. ``restore_links_ended`` is the
spans of time whose "Restore this address" links don't work any more.

**Downgrade** drops all three. A session ended by "Sign out everywhere" and still in
Redis would work again until it expires, within 8 hours.

Revision ID: a1433b2c3d4e
Revises: a1432b2c3d4e
Create Date: 2026-12-27
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a1433b2c3d4e"
down_revision = "a1432b2c3d4e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE users "
        "ADD COLUMN session_number INTEGER NOT NULL DEFAULT 0, "
        "ADD COLUMN restore_links_ended JSONB NOT NULL DEFAULT '[]', "
        "ADD COLUMN provider_used_at TIMESTAMPTZ"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE users DROP COLUMN session_number, "
        "DROP COLUMN restore_links_ended, DROP COLUMN provider_used_at"
    )
