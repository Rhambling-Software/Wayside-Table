"""The weekly email digest: ``users.digest_email_opt_in``, ``digest_sent_at`` (#11)

Adds:
  - users.digest_email_opt_in (Boolean, NOT NULL, server_default false) — off
    for everyone, so nothing is sent until a person turns it on.
  - users.digest_sent_at (timestamptz, NULL) — when the last digest was queued
    for this person; the hourly poll's once-a-week guard.

**Downgrade** drops both columns (the opt-ins and stamps are lost).

Revision ID: b0011d1ae570
Revises: a1257b0c1d2e
Create Date: 2026-11-06

"""

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "b0011d1ae570"
down_revision = "a1257b0c1d2e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "digest_email_opt_in",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
    )
    op.add_column(
        "users",
        sa.Column("digest_sent_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "digest_sent_at")
    op.drop_column("users", "digest_email_opt_in")
