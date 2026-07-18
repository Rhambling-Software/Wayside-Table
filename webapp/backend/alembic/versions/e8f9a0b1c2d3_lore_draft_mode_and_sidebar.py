"""lore draft mode + staged stat-block sidebar rows (#130)

Adds two columns to ``lore_entry_drafts`` to support the one-click NPC/creature
"flesh out" actions, both of which reuse the existing LLM draft-review rail:

  * ``mode`` — new ``loredraftmode`` enum
    (rephrase | merge | expand_backstory | generate_statblock). Defaults to
    'rephrase' so existing rows and the rephrase/merge flows keep working.
  * ``current_sidebar_fields`` — nullable JSONB staging the PROPOSED structured
    stat rows for review. Only ``generate_statblock`` populates it.

Revision ID: e8f9a0b1c2d3
Revises: d7e8f9a0b1c2
Create Date: 2026-07-17

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "e8f9a0b1c2d3"
down_revision = "d7e8f9a0b1c2"
branch_labels = None
depends_on = None

# create_type=False so the column reference below doesn't implicitly CREATE TYPE
# a second time — the enum lifecycle is managed explicitly in up/downgrade.
_loredraftmode = postgresql.ENUM(
    "rephrase",
    "merge",
    "expand_backstory",
    "generate_statblock",
    name="loredraftmode",
    create_type=False,
)


def upgrade() -> None:
    _loredraftmode.create(op.get_bind(), checkfirst=True)

    op.add_column(
        "lore_entry_drafts",
        sa.Column(
            "mode",
            _loredraftmode,
            nullable=False,
            server_default=sa.text("'rephrase'"),
        ),
    )
    op.add_column(
        "lore_entry_drafts",
        sa.Column(
            "current_sidebar_fields",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("lore_entry_drafts", "current_sidebar_fields")
    op.drop_column("lore_entry_drafts", "mode")

    # Postgres enum types are not dropped with their column — drop explicitly.
    sa.Enum(name="loredraftmode").drop(op.get_bind())
