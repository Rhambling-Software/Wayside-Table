"""When a session began, the quick note's versions, and the recording window (D116, IS-381, D123, #731)

Three small things Table mode's server needs:

- ``sessions.started_at`` TIMESTAMPTZ, nullable. Stamped when the session goes
  ``in_progress``: by a GM starting the recording on a confirmed session (D116:
  starting the recording starts the session), or by the lifecycle poller at the
  confirmed time. Until now nothing recorded the moment, and every reader used
  the confirmed time instead.

  **Backfill:** a session that is ``in_progress`` right now was put there by
  the poller at its confirmed time — the only way in before this revision — so
  it gets ``started_at = confirmed_time``. Nothing else is backfilled: a
  finished session's start was never recorded, and inventing one would be a
  claim the pages then repeat.

- ``session_note_versions.source`` gains ``quick_note`` (the CHECK is swapped).
  Table mode's quick note appends a stamped line to the GMs' note, and a run of
  them by one GM shares one version rather than writing thirty in an evening.

- ``campaigns.recording_start_window_minutes`` INT NOT NULL DEFAULT 30, CHECK
  0–1440 (D123): how many minutes before a session's confirmed start a
  recording may begin. Every existing campaign gets the default.

**Downgrade** drops both columns and puts the CHECK back. A ``quick_note``
version is relabelled ``edit`` first — it *is* a save of the note by that
person — so no history is lost and the old CHECK holds.

Revision ID: d4e6f8a0b2c3
Revises: a9b0c1d2e3f5
Create Date: 2026-09-25

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "d4e6f8a0b2c3"
down_revision = "a9b0c1d2e3f5"
branch_labels = None
depends_on = None

#: The CHECK's list after this revision, and before it. A test compares the
#: first with ``app.models.session_note.NOTE_VERSION_SOURCES``.
SOURCES_SQL = "'edit', 'put_back', 'legacy', 'migrated', 'moved', 'quick_note'"
OLD_SOURCES_SQL = "'edit', 'put_back', 'legacy', 'migrated', 'moved'"

#: D123's default and ceiling, spelled here as the migration's own; a test
#: compares them with ``app.models.campaign``'s.
WINDOW_DEFAULT = 30
WINDOW_MAX = 1440


def _swap_sources_check(sources_sql: str) -> None:
    op.execute(
        "ALTER TABLE session_note_versions "
        "DROP CONSTRAINT IF EXISTS ck_session_note_versions_source"
    )
    op.execute(
        "ALTER TABLE session_note_versions "
        "ADD CONSTRAINT ck_session_note_versions_source "
        f"CHECK (source IN ({sources_sql}))"
    )


def upgrade() -> None:
    op.execute("ALTER TABLE sessions ADD COLUMN IF NOT EXISTS started_at TIMESTAMPTZ")
    op.execute(
        "UPDATE sessions SET started_at = confirmed_time "
        "WHERE status = 'in_progress' AND started_at IS NULL"
    )
    _swap_sources_check(SOURCES_SQL)
    op.execute(
        "ALTER TABLE campaigns ADD COLUMN IF NOT EXISTS "
        f"recording_start_window_minutes INTEGER NOT NULL DEFAULT {WINDOW_DEFAULT}"
    )
    op.execute(
        "ALTER TABLE campaigns DROP CONSTRAINT IF EXISTS "
        "ck_campaigns_recording_start_window_minutes"
    )
    op.execute(
        "ALTER TABLE campaigns ADD CONSTRAINT "
        "ck_campaigns_recording_start_window_minutes "
        f"CHECK (recording_start_window_minutes BETWEEN 0 AND {WINDOW_MAX})"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE campaigns DROP COLUMN IF EXISTS recording_start_window_minutes"
    )
    op.execute(
        "UPDATE session_note_versions SET source = 'edit' WHERE source = 'quick_note'"
    )
    _swap_sources_check(OLD_SOURCES_SQL)
    op.execute("ALTER TABLE sessions DROP COLUMN IF EXISTS started_at")
