"""player-visible quest log — plot thread status / visibility (#115)

Extends the existing plot_threads table so GM plot threads double as
player-facing quests:

  * adds the ``queststatus`` enum (rumored/active/completed/failed/abandoned)
    and a ``status`` column (default ``active``)
  * adds ``player_visible`` (default false) and ``player_summary`` (nullable)
  * drops the boolean ``resolved`` column, migrating its meaning into
    ``status`` (resolved rows become ``completed``) so there is a single
    source of truth for thread state

Revision ID: f2a3b4c5d6e7
Revises: e2f3a4b5c6d7
Create Date: 2026-07-17

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "f2a3b4c5d6e7"
down_revision = "e2f3a4b5c6d7"
branch_labels = None
depends_on = None

# create_type=False so column references don't implicitly CREATE TYPE a second
# time — the enum lifecycle is managed explicitly in up/downgrade.
_queststatus = postgresql.ENUM(
    "rumored",
    "active",
    "completed",
    "failed",
    "abandoned",
    name="queststatus",
    create_type=False,
)


def upgrade() -> None:
    _queststatus.create(op.get_bind(), checkfirst=True)

    op.add_column(
        "plot_threads",
        sa.Column(
            "status",
            _queststatus,
            nullable=False,
            server_default="active",
        ),
    )
    op.add_column(
        "plot_threads",
        sa.Column(
            "player_visible",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
    )
    op.add_column(
        "plot_threads",
        sa.Column("player_summary", sa.Text(), nullable=True),
    )

    # Data-migrate: previously-resolved threads become completed quests. Rows
    # with resolved=false keep the 'active' default set above.
    op.execute("UPDATE plot_threads SET status = 'completed' WHERE resolved = true")

    op.drop_column("plot_threads", "resolved")


def downgrade() -> None:
    op.add_column(
        "plot_threads",
        sa.Column(
            "resolved",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
    )

    # Back-fill the boolean from status before dropping the new columns.
    op.execute("UPDATE plot_threads SET resolved = (status = 'completed')")

    op.drop_column("plot_threads", "player_summary")
    op.drop_column("plot_threads", "player_visible")
    op.drop_column("plot_threads", "status")

    # Postgres enum types are not dropped with their column — drop explicitly.
    sa.Enum(name="queststatus").drop(op.get_bind())
