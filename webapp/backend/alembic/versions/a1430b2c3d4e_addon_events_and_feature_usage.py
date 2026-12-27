"""Usage of every AI feature, and the add-on's events (#1143, step 3)

``session_usage`` had rows for sessions and for "Test the bot" only. It now
takes one for any feature: ``purpose`` is the feature's name, and only a
``session`` row has a session. ``asr_own_keys`` and ``llm_own_keys`` say the
campaign paid with its own keys; a row from before this can't say, and reads
false.

``addon_events`` holds what an add-on has still to be told. It stays empty on a
server without one.

**Downgrade** deletes the features' rows, which the older check refuses, and the
events.

Revision ID: a1430b2c3d4e
Revises: f1555a1b2c3d
Create Date: 2026-12-27
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a1430b2c3d4e"
down_revision = "f1555a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE session_usage DROP CONSTRAINT ck_session_usage_purpose")
    op.execute(
        "ALTER TABLE session_usage DROP CONSTRAINT ck_session_usage_purpose_session_id"
    )
    op.execute(
        "ALTER TABLE session_usage ADD CONSTRAINT ck_session_usage_purpose_session_id "
        "CHECK ((purpose = 'session') = (session_id IS NOT NULL))"
    )
    op.execute(
        "ALTER TABLE session_usage "
        "ADD COLUMN asr_own_keys BOOLEAN NOT NULL DEFAULT false, "
        "ADD COLUMN llm_own_keys BOOLEAN NOT NULL DEFAULT false"
    )
    op.execute(
        """
        CREATE TABLE addon_events (
            seq BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            id UUID NOT NULL UNIQUE,
            name TEXT NOT NULL,
            data JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            delivered_at TIMESTAMPTZ
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_addon_events_waiting ON addon_events (seq) "
        "WHERE delivered_at IS NULL"
    )


def downgrade() -> None:
    op.execute("DROP TABLE addon_events")
    op.execute("DELETE FROM session_usage WHERE purpose NOT IN ('session', 'test')")
    op.execute(
        "ALTER TABLE session_usage DROP COLUMN asr_own_keys, DROP COLUMN llm_own_keys"
    )
    op.execute(
        "ALTER TABLE session_usage DROP CONSTRAINT ck_session_usage_purpose_session_id"
    )
    op.execute(
        "ALTER TABLE session_usage ADD CONSTRAINT ck_session_usage_purpose_session_id "
        "CHECK ((purpose = 'session' AND session_id IS NOT NULL) "
        "OR (purpose = 'test' AND session_id IS NULL))"
    )
    op.execute(
        "ALTER TABLE session_usage ADD CONSTRAINT ck_session_usage_purpose "
        "CHECK (purpose IN ('session', 'test'))"
    )
