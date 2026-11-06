"""The weekly email digest: ``users.digest_email_opt_in``, ``digest_sent_at`` (#11)

Adds:
  - users.digest_email_opt_in (Boolean, NOT NULL, server_default false) — off
    for everyone, so nothing is sent until a person turns it on.
  - users.digest_weekday (SmallInteger, NOT NULL, server_default 0, CHECK 0-6)
    — the day each person picked, 0 Monday to 6 Sunday; the hour stays 08:00
    local.
  - users.digest_sent_at (timestamptz, NULL) — when the last digest was queued
    for this person; the hourly poll's once-a-week guard.

**Downgrade** drops the three columns (the opt-ins, days and stamps are lost).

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
        sa.Column(
            "digest_weekday", sa.SmallInteger(), nullable=False, server_default="0"
        ),
    )
    op.create_check_constraint(
        "ck_users_digest_weekday", "users", "digest_weekday BETWEEN 0 AND 6"
    )
    op.add_column(
        "users",
        sa.Column("digest_sent_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "digest_sent_at")
    op.drop_constraint("ck_users_digest_weekday", "users", type_="check")
    op.drop_column("users", "digest_weekday")
    op.drop_column("users", "digest_email_opt_in")
