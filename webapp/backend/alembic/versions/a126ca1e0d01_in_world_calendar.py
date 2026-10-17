"""The in-world calendar (#126, design C14).

One additive migration:

* ``world_calendars``: one row per campaign (``campaign_id`` unique, CASCADE),
  holding the calendar's definition as JSONB, a ``revision`` bumped on each
  save, and where it came from (``source``).
* ``sessions`` gains ``world_start`` (JSONB, the day the GM picked),
  ``world_span_amount`` / ``world_span_unit`` (TEXT + CHECK ``hours`` or
  ``days``), ``world_past_midnight`` (bool, default false) and the derived
  ``world_start_sort`` / ``world_end_sort`` (bigint, each indexed for the
  Storyline's in-world order).

Nothing is backfilled: no campaign is given a calendar it did not choose.

**Downgrade** drops the indexes, the columns and the table.

Revision ID: a126ca1e0d01
Revises: a1181f11e5a1
Create Date: 2026-10-17

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a126ca1e0d01"
down_revision = "a1181f11e5a1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE world_calendars (
            id UUID PRIMARY KEY,
            campaign_id UUID NOT NULL UNIQUE
                REFERENCES campaigns (id) ON DELETE CASCADE,
            name TEXT NOT NULL DEFAULT '',
            definition JSONB NOT NULL,
            revision INTEGER NOT NULL DEFAULT 1,
            source TEXT NOT NULL DEFAULT 'custom',
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_by_id UUID REFERENCES users (id) ON DELETE SET NULL
        )
        """
    )
    op.execute("ALTER TABLE sessions ADD COLUMN world_start JSONB")
    op.execute("ALTER TABLE sessions ADD COLUMN world_span_amount INTEGER")
    op.execute("ALTER TABLE sessions ADD COLUMN world_span_unit TEXT")
    op.execute(
        "ALTER TABLE sessions ADD COLUMN world_past_midnight BOOLEAN "
        "NOT NULL DEFAULT false"
    )
    op.execute("ALTER TABLE sessions ADD COLUMN world_start_sort BIGINT")
    op.execute("ALTER TABLE sessions ADD COLUMN world_end_sort BIGINT")
    op.execute(
        "ALTER TABLE sessions ADD CONSTRAINT ck_sessions_world_span_unit "
        "CHECK (world_span_unit IS NULL OR world_span_unit IN ('hours', 'days'))"
    )
    op.execute(
        "CREATE INDEX ix_sessions_world_start_sort ON sessions (world_start_sort)"
    )
    op.execute("CREATE INDEX ix_sessions_world_end_sort ON sessions (world_end_sort)")


def downgrade() -> None:
    op.execute("DROP INDEX ix_sessions_world_end_sort")
    op.execute("DROP INDEX ix_sessions_world_start_sort")
    op.execute("ALTER TABLE sessions DROP CONSTRAINT ck_sessions_world_span_unit")
    op.execute("ALTER TABLE sessions DROP COLUMN world_end_sort")
    op.execute("ALTER TABLE sessions DROP COLUMN world_start_sort")
    op.execute("ALTER TABLE sessions DROP COLUMN world_past_midnight")
    op.execute("ALTER TABLE sessions DROP COLUMN world_span_unit")
    op.execute("ALTER TABLE sessions DROP COLUMN world_span_amount")
    op.execute("ALTER TABLE sessions DROP COLUMN world_start")
    op.execute("DROP TABLE world_calendars")
