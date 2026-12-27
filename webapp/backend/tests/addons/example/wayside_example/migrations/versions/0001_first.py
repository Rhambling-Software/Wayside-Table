"""first"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    op.create_table(
        "notes",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("campaign_id", sa.Uuid, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("notes")
