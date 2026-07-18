"""account deletion tombstone user (#117)

Adds ``users.is_system`` (bool, default false) and seeds the reserved
"Deleted user" tombstone row with a fixed, well-known id. When a user deletes
their account, personal data is removed and authored/historical foreign keys
(votes, attendance, session authorship, shared notes, wiki ownership, ledger
entries, ...) are repointed to this tombstone so grids and authorship stay
intact while resolving to "Deleted user". ``is_system`` rows are excluded from
admin user listings and the first-user-admin bootstrap count.

Revision ID: a3b4c5d6e7f8
Revises: a2b3c4d5e6f7
Create Date: 2026-07-18

"""

import sqlalchemy as sa
from alembic import op

revision = "a3b4c5d6e7f8"
down_revision = "a2b3c4d5e6f7"
branch_labels = None
depends_on = None

# Keep in sync with app.models.user.TOMBSTONE_USER_ID and friends.
_TOMBSTONE_ID = "de1e7ed0-0000-0000-0000-000000000000"
_TOMBSTONE_OIDC_SUB = "__deleted__"
_TOMBSTONE_OIDC_ISSUER = "__system__"
_TOMBSTONE_DISPLAY_NAME = "Deleted user"


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "is_system",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    # Seed the reserved tombstone row. Columns with server defaults
    # (is_admin, recap_email_opt_in, calendar_invite_opt_in, created_at) are
    # omitted and take their defaults. Idempotent on re-run.
    op.execute(
        sa.text(
            """
            INSERT INTO users
                (id, oidc_sub, oidc_issuer, display_name, is_system)
            VALUES
                (CAST(:id AS uuid), :sub, :iss, :name, true)
            ON CONFLICT (id) DO NOTHING
            """
        ).bindparams(
            id=_TOMBSTONE_ID,
            sub=_TOMBSTONE_OIDC_SUB,
            iss=_TOMBSTONE_OIDC_ISSUER,
            name=_TOMBSTONE_DISPLAY_NAME,
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text("DELETE FROM users WHERE id = CAST(:id AS uuid)").bindparams(
            id=_TOMBSTONE_ID
        )
    )
    op.drop_column("users", "is_system")
