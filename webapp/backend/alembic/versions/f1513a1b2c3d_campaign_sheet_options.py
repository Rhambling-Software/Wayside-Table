"""The optional rules a campaign turns on for its sheets (#1513).

``campaigns.sheet_options``: JSONB NOT NULL DEFAULT ``{}``, the GM's choice
for each option the campaign's sheet definition declares (``options`` in the
definition), as ``{key: bool}``. A key that is absent takes the definition's
default. The first is Honey Heist's Human Believability Score (disguise).
Sheets read them as ``@ext.option_<key>``.

Revision ID: f1513a1b2c3d
Revises: e1513a1b2c3d
Create Date: 2026-12-11

**Downgrade** drops the column: the choices are lost and every option falls
back to its definition's default (off for the disguise rules).
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "f1513a1b2c3d"
down_revision = "e1513a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "campaigns",
        sa.Column(
            "sheet_options",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("campaigns", "sheet_options")
