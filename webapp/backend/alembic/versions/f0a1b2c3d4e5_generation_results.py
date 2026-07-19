"""GM Workbench generation results (#138)

Adds the ``generation_results`` table — a persisted record of GM Workbench tool
runs: input ``params``, produced ``output``, and an async ``status`` the
Workbench UI polls (``pending`` → ``ready`` / ``failed``). Campaign-scoped and
GM-only. Unpinned rows are swept by a daily retention beat task; ``pinned`` rows
are kept indefinitely. ``token_usage`` records provider usage for future
metering (recorded only, not enforced here).

The ``status`` column is plain TEXT + a CHECK constraint (not a PG enum) so new
statuses can be added without a type migration, matching this repo's convention.

Revision ID: f0a1b2c3d4e5
Revises: e9f0a1b2c3d4
Create Date: 2026-07-19

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import UUID

revision = "f0a1b2c3d4e5"
down_revision = "e9f0a1b2c3d4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "generation_results",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("campaign_id", UUID(as_uuid=True), nullable=False),
        sa.Column("tool_id", sa.Text(), nullable=False),
        sa.Column(
            "params",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "output",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "status",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'pending'"),
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "pinned",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("session_id", UUID(as_uuid=True), nullable=True),
        sa.Column(
            "token_usage",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("created_by", UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["campaign_id"], ["campaigns.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["session_id"], ["sessions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "status IN ('pending', 'ready', 'failed')",
            name="ck_generation_results_status",
        ),
    )
    op.create_index(
        op.f("ix_generation_results_campaign_id"),
        "generation_results",
        ["campaign_id"],
    )
    op.create_index(
        "ix_generation_results_campaign_tool",
        "generation_results",
        ["campaign_id", "tool_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_generation_results_campaign_tool",
        table_name="generation_results",
    )
    op.drop_index(
        op.f("ix_generation_results_campaign_id"),
        table_name="generation_results",
    )
    op.drop_table("generation_results")
