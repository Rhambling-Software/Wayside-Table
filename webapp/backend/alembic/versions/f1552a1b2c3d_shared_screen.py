"""The shared screen: a TV or tablet paired to a session by a code (#1552).

* ``table_screens``: one per screen. ``token_hash`` is the sha256 of the screen's
  secret (never the secret); ``code`` is unique while set and cleared on pairing.
* ``shelf_reveals.targets`` is a JSONB list with no CHECK, so the new value
  ``screen`` needs no schema change.

Revision ID: f1552a1b2c3d
Revises: e1541a1b2c3d
Create Date: 2026-12-22

**Downgrade** drops the table; reveals keep the string ``screen`` in their
targets, which nothing reads once the table is gone.
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "f1552a1b2c3d"
down_revision = "e1541a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE table_screens (
            id UUID PRIMARY KEY,
            token_hash TEXT NOT NULL,
            code TEXT,
            code_expires_at TIMESTAMPTZ,
            session_id UUID REFERENCES sessions(id) ON DELETE CASCADE,
            paired_at TIMESTAMPTZ,
            paired_by_id UUID REFERENCES users(id) ON DELETE SET NULL,
            number INTEGER,
            last_seen_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            revoked_at TIMESTAMPTZ,
            CONSTRAINT uq_table_screens_token_hash UNIQUE (token_hash),
            CONSTRAINT uq_table_screens_code UNIQUE (code)
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_table_screens_session_live ON table_screens (session_id) "
        "WHERE revoked_at IS NULL"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS table_screens")
