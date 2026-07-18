"""configurable retention policy overrides on campaigns (#119)

Adds nullable per-campaign retention override columns to ``campaigns``. A null
value on any field means "inherit the instance-level default" resolved in
``settings_service.get_effective_retention``:

  * ``audio_retention_mode``      — delete_after_processing | retain_days |
                                    retain_indefinitely (null = inherit)
  * ``audio_retention_days``      — window for retain_days mode (null = inherit)
  * ``transcript_retention_mode`` — retain_indefinitely | retain_months
                                    (null = inherit)
  * ``transcript_retention_months`` — window for retain_months mode
                                      (null = inherit)

The modes are stored as free-text strings (not PG enums) so the recommended
posture can evolve without an enum migration; values are validated at the
schema/service layer.

Revision ID: f1a2b3c4d5e6
Revises: a1c2d3e4f5a6
Create Date: 2026-07-18

"""

from alembic import op
import sqlalchemy as sa

revision = "f1a2b3c4d5e6"
down_revision = "a1c2d3e4f5a6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "campaigns",
        sa.Column("audio_retention_mode", sa.Text(), nullable=True),
    )
    op.add_column(
        "campaigns",
        sa.Column("audio_retention_days", sa.Integer(), nullable=True),
    )
    op.add_column(
        "campaigns",
        sa.Column("transcript_retention_mode", sa.Text(), nullable=True),
    )
    op.add_column(
        "campaigns",
        sa.Column("transcript_retention_months", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("campaigns", "transcript_retention_months")
    op.drop_column("campaigns", "transcript_retention_mode")
    op.drop_column("campaigns", "audio_retention_days")
    op.drop_column("campaigns", "audio_retention_mode")
