"""analytics_share_token column on campaigns

Revision ID: f4a5b6c7d8e9
Revises: e3f4a5b6c7d8
Create Date: 2026-03-20 00:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "f4a5b6c7d8e9"
down_revision: Union[str, None] = "e3f4a5b6c7d8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "campaigns",
        sa.Column("analytics_share_token", sa.Text(), nullable=True),
    )
    op.create_unique_constraint(
        "uq_campaigns_analytics_share_token",
        "campaigns",
        ["analytics_share_token"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_campaigns_analytics_share_token", "campaigns", type_="unique"
    )
    op.drop_column("campaigns", "analytics_share_token")
