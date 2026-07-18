"""campaign session title suggestions (#23)

Adds:
  * ``campaigns.next_session_title_suggestions`` — JSONB list of
    ``{title, description}`` objects (most recent generated set only)
  * ``campaigns.next_session_title_suggestions_generated_at`` — when that
    set was generated

Revision ID: d7e8f9a0b1c2
Revises: c6d7e8f9a0b1
Create Date: 2026-07-17

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "d7e8f9a0b1c2"
down_revision = "c6d7e8f9a0b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "campaigns",
        sa.Column(
            "next_session_title_suggestions",
            JSONB(),
            nullable=True,
        ),
    )
    op.add_column(
        "campaigns",
        sa.Column(
            "next_session_title_suggestions_generated_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("campaigns", "next_session_title_suggestions_generated_at")
    op.drop_column("campaigns", "next_session_title_suggestions")
