"""enforce unique external platform account ownership

Revision ID: i7j8k9l0m1n2
Revises: h6i7j8k9l0m1
Create Date: 2026-04-04 00:15:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "i7j8k9l0m1n2"
down_revision: Union[str, None] = "h6i7j8k9l0m1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    duplicates = conn.execute(
        sa.text(
            """
            SELECT platform, platform_user_id
            FROM platform_links
            GROUP BY platform, platform_user_id
            HAVING COUNT(*) > 1
            """
        )
    ).fetchall()
    if duplicates:
        duplicate_list = ", ".join(
            f"{row.platform}:{row.platform_user_id}" for row in duplicates
        )
        raise RuntimeError(
            "Cannot enforce unique external platform ownership until duplicate "
            f"platform links are resolved: {duplicate_list}"
        )

    op.create_unique_constraint(
        "uq_platform_links_platform_user_id",
        "platform_links",
        ["platform", "platform_user_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_platform_links_platform_user_id",
        "platform_links",
        type_="unique",
    )
