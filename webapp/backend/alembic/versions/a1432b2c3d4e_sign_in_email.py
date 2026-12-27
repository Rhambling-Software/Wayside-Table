"""Signing in with an emailed code (#1148, part 1)

``users.sign_in_email`` is the address codes go to, lowercase and unique, and
``sign_in_email_confirmed_at`` is when a code to it was used. ``oidc_sub`` and
``oidc_issuer`` may now be empty, together: an account needs a provider or a
confirmed address.

**Downgrade** keeps every account. One with no provider gets a stand-in
(``oidc_issuer`` "email", ``oidc_sub`` its own id), because the older columns
can't be empty. Nobody can sign in to it until the server is upgraded again,
when that stand-in stays and the address must be set again.

Revision ID: a1432b2c3d4e
Revises: a1431b2c3d4e
Create Date: 2026-12-27
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a1432b2c3d4e"
down_revision = "a1431b2c3d4e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE users "
        "ADD COLUMN sign_in_email TEXT, "
        "ADD COLUMN sign_in_email_confirmed_at TIMESTAMPTZ, "
        "ALTER COLUMN oidc_sub DROP NOT NULL, "
        "ALTER COLUMN oidc_issuer DROP NOT NULL, "
        "ADD CONSTRAINT uq_users_sign_in_email UNIQUE (sign_in_email), "
        "ADD CONSTRAINT ck_users_sign_in_email_lower "
        "CHECK (sign_in_email = lower(sign_in_email)), "
        "ADD CONSTRAINT ck_users_oidc_pair "
        "CHECK ((oidc_sub IS NULL) = (oidc_issuer IS NULL)), "
        "ADD CONSTRAINT ck_users_can_sign_in "
        "CHECK (oidc_sub IS NOT NULL OR (sign_in_email IS NOT NULL "
        "AND sign_in_email_confirmed_at IS NOT NULL))"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE users SET oidc_issuer = 'email', oidc_sub = id::text "
        "WHERE oidc_sub IS NULL"
    )
    op.execute(
        "ALTER TABLE users "
        "DROP CONSTRAINT ck_users_can_sign_in, "
        "DROP CONSTRAINT ck_users_oidc_pair, "
        "DROP CONSTRAINT ck_users_sign_in_email_lower, "
        "DROP CONSTRAINT uq_users_sign_in_email, "
        "ALTER COLUMN oidc_sub SET NOT NULL, "
        "ALTER COLUMN oidc_issuer SET NOT NULL, "
        "DROP COLUMN sign_in_email, "
        "DROP COLUMN sign_in_email_confirmed_at"
    )
