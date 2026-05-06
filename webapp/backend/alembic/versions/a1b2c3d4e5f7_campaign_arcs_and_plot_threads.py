"""campaign arcs and plot threads

Revision ID: a1b2c3d4e5f7
Revises: a7b8c9d0e1f2
Create Date: 2026-05-05

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "a1b2c3d4e5f7"
down_revision = "a7b8c9d0e1f2"
branch_labels = None
depends_on = None

# Use create_type=False so SQLAlchemy doesn't try to CREATE TYPE itself;
# we manage the enum lifecycle with raw SQL (per project convention).
_arcstatus = postgresql.ENUM("planned", "active", "concluded", name="arcstatus", create_type=False)


def upgrade() -> None:
    op.execute("CREATE TYPE IF NOT EXISTS arcstatus AS ENUM ('planned', 'active', 'concluded')")

    op.create_table(
        "campaign_arcs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("campaign_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("status", _arcstatus, nullable=False, server_default="planned"),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_campaign_arcs_campaign_id", "campaign_arcs", ["campaign_id"])

    op.create_table(
        "plot_threads",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("campaign_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("resolved", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("introduced_session_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("sessions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("resolved_session_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("sessions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("linked_lore_entry_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("lore_entries.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_plot_threads_campaign_id", "plot_threads", ["campaign_id"])

    op.add_column("sessions", sa.Column("beat_notes", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("sessions", "beat_notes")
    op.drop_index("ix_plot_threads_campaign_id", table_name="plot_threads")
    op.drop_table("plot_threads")
    op.drop_index("ix_campaign_arcs_campaign_id", table_name="campaign_arcs")
    op.drop_table("campaign_arcs")
    op.execute("DROP TYPE IF EXISTS arcstatus")
