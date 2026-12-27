"""Passkeys (#1148, part 3)

``user_passkeys`` holds the public half of each passkey. ``users.passkey_offered_at``
is when the person was offered one after signing in, so it is offered once.

**Downgrade** drops both. Everyone can still sign in: nobody's only way in is a
passkey, because an account needs a provider or a confirmed address.

Revision ID: a1434b2c3d4e
Revises: a1433b2c3d4e
Create Date: 2026-12-27
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a1434b2c3d4e"
down_revision = "a1433b2c3d4e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE users ADD COLUMN passkey_offered_at TIMESTAMPTZ")
    op.execute(
        "CREATE TABLE user_passkeys ("
        "id UUID PRIMARY KEY, "
        "user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
        "credential_id BYTEA NOT NULL, "
        "public_key BYTEA NOT NULL, "
        "sign_count BIGINT NOT NULL DEFAULT '0', "
        "name TEXT NOT NULL, "
        "created_at TIMESTAMPTZ NOT NULL DEFAULT now(), "
        "last_used_at TIMESTAMPTZ, "
        "CONSTRAINT uq_user_passkeys_credential_id UNIQUE (credential_id), "
        "CONSTRAINT ck_user_passkeys_name CHECK (char_length(name) BETWEEN 1 AND 60))"
    )
    op.execute("CREATE INDEX ix_user_passkeys_user_id ON user_passkeys (user_id)")


def downgrade() -> None:
    op.execute("DROP TABLE user_passkeys")
    op.execute("ALTER TABLE users DROP COLUMN passkey_offered_at")
