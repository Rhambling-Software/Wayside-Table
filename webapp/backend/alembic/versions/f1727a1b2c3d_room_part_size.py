"""Keep the size of a recording file being uploaded (#1727).

An upload that stopped is continued by choosing the file again. With its size
kept beside its name, a different file is refused instead of being joined on
to the first one.

Revision ID: f1727a1b2c3d
Revises: f1714a1b2c3d
Create Date: 2026-12-23

"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "f1727a1b2c3d"
down_revision = "f1714a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "room_recording_parts", sa.Column("size", sa.BigInteger(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("room_recording_parts", "size")
