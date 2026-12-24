"""A pack in use says when a newer file is being read for it (#1740).

``content_packs.pending_update`` holds ``{"state", "version", "at", "detail"}``
while a large re-import waits for the worker, and afterwards if it failed. Until
now the pack's own row was changed first, so its records left every search for
as long as the import took, and for good if it failed.

NULL for every existing row: nothing is being read for them.

**Downgrade** drops the column. Only the note about an update goes with it.

Revision ID: f1740a1b2c3d
Revises: f1672a1b2c3d
Create Date: 2026-12-24

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "f1740a1b2c3d"
down_revision = "f1672a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "content_packs",
        sa.Column("pending_update", postgresql.JSONB(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("content_packs", "pending_update")
