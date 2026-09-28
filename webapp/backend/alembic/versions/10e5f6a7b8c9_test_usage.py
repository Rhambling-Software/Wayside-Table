"""a test's AI use counts like any other, marked as a test (D227)

"A test transcribes and summarises with the campaign's models, and on a
hosted server that is real spend. It counts in the campaign's usage and
credits like any other, marked as a test." ``process_recording_test``
(lane 10 PR 6) has, until now, only logged what a run cost — there was
nowhere to put it, because ``session_usage.session_id`` is ``NOT NULL`` and a
recording test is deliberately not a session (see
``app.models.recording_test``). That made every dollar a test spent
invisible to the admin usage page, the per-campaign rollup and the RTF
preflight sample, which is exactly backwards on a hosted server: a test is
real spend and has to land in the same ledger, just labelled.

* **``session_id`` becomes nullable.** A run's usage row now belongs to
  *either* a session or a test, never neither.
* **``recording_test_id``** (``ON DELETE SET NULL``) names which test, when
  there is one. ``SET NULL`` rather than ``CASCADE``: a kept test's results
  can be deleted by its GM (or swept, unkept, after a day) while its spend
  stays in the campaign's ledger — the whole point of this migration is that
  the cost survives the thing that caused it, the same way ``recording_test_id``
  alone would not answer "did this campaign spend anything on tests" once the
  row it pointed at was gone.
* **``purpose``** (``session`` | ``test``, TEXT + CHECK per the house rule —
  see ``app.models.content_pack``) says which one, so a reader never has to
  infer it from whether ``session_id`` is null. A second CHECK ties the two
  together: ``session`` rows keep ``session_id NOT NULL`` and ``test`` rows
  keep it ``NULL`` — the pairing this migration exists to allow, pinned so it
  cannot drift apart later.
* Existing rows are backfilled ``session`` — every one of them was, since a
  test could not write this table until lane 10 PR 6 wires
  ``process_recording_test`` up to it in the same change.

**Downgrade** deletes every ``test`` row before restoring ``NOT NULL`` on
``session_id`` — there is no session for them to be reattributed to, and a
row with neither would violate the constraint the older schema enforced.
Their audio is already gone by the time a run reaches this table at all
(D150), so nothing but the ledger entry is lost, and it is the same entry
this migration exists to add.

Revision ID: 10e5f6a7b8c9
Revises: 8b8c9d0e1f2a
Create Date: 2026-09-28

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "10e5f6a7b8c9"
down_revision = "8b8c9d0e1f2a"
branch_labels = None
depends_on = None

#: ``app.models.session_usage.SESSION_USAGE_PURPOSES`` (a test holds them equal).
PURPOSES_SQL = "'session', 'test'"


def upgrade() -> None:
    op.execute("ALTER TABLE session_usage ALTER COLUMN session_id DROP NOT NULL")
    op.execute(
        "ALTER TABLE session_usage ADD COLUMN recording_test_id UUID "
        "REFERENCES recording_tests (id) ON DELETE SET NULL"
    )
    op.execute(
        "CREATE INDEX ix_session_usage_recording_test_id "
        "ON session_usage (recording_test_id)"
    )
    op.execute(
        "ALTER TABLE session_usage ADD COLUMN purpose TEXT NOT NULL "
        "DEFAULT 'session'"
    )
    op.execute(
        f"""
        ALTER TABLE session_usage
        ADD CONSTRAINT ck_session_usage_purpose
        CHECK (purpose IN ({PURPOSES_SQL}))
        """
    )
    op.execute(
        """
        ALTER TABLE session_usage
        ADD CONSTRAINT ck_session_usage_purpose_session_id
        CHECK (
            (purpose = 'session' AND session_id IS NOT NULL)
            OR (purpose = 'test' AND session_id IS NULL)
        )
        """
    )


def downgrade() -> None:
    op.execute("DELETE FROM session_usage WHERE purpose = 'test'")
    op.execute(
        "ALTER TABLE session_usage "
        "DROP CONSTRAINT IF EXISTS ck_session_usage_purpose_session_id"
    )
    op.execute(
        "ALTER TABLE session_usage DROP CONSTRAINT IF EXISTS ck_session_usage_purpose"
    )
    op.execute("ALTER TABLE session_usage DROP COLUMN purpose")
    op.execute("DROP INDEX IF EXISTS ix_session_usage_recording_test_id")
    op.execute("ALTER TABLE session_usage DROP COLUMN recording_test_id")
    op.execute("ALTER TABLE session_usage ALTER COLUMN session_id SET NOT NULL")
