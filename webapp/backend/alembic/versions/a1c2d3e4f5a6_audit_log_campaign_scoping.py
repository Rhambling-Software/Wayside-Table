"""audit_log: campaign scoping and target columns (#120)

Adds ``campaign_id`` (nullable, indexed), ``target_type`` (nullable), and
``target_id`` (nullable, text — not a FK, so it can reference an already-deleted
row) to ``audit_logs``. Adds a composite index on ``(campaign_id, created_at)``
for the admin audit-log UI's campaign-scoped queries. All new columns are
nullable so existing ``log_event`` call sites are unaffected.

Revision ID: a1c2d3e4f5a6
Revises: f9a0b1c2d3e4
Create Date: 2026-07-18

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a1c2d3e4f5a6"
down_revision: Union[str, None] = "f9a0b1c2d3e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "audit_logs",
        sa.Column("campaign_id", sa.UUID(), nullable=True),
    )
    op.add_column(
        "audit_logs",
        sa.Column("target_type", sa.String(50), nullable=True),
    )
    op.add_column(
        "audit_logs",
        sa.Column("target_id", sa.Text(), nullable=True),
    )
    op.create_index("ix_audit_logs_campaign_id", "audit_logs", ["campaign_id"])
    op.create_index(
        "ix_audit_logs_campaign_id_created_at",
        "audit_logs",
        ["campaign_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_audit_logs_campaign_id_created_at", "audit_logs")
    op.drop_index("ix_audit_logs_campaign_id", "audit_logs")
    op.drop_column("audit_logs", "target_id")
    op.drop_column("audit_logs", "target_type")
    op.drop_column("audit_logs", "campaign_id")
