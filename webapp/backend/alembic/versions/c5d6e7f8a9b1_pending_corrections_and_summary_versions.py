"""Saved corrections (D31) and summary versions (IS-379, D51)

Two tables for the GM's review of a summary, lane 4.

**``session_pending_corrections``** (D31). A GM's strikes, rewrites, relabels
and emphases lived in the page's state until Regenerate, so a reload lost them.
One row per (session, beat, action), shared by every GM of the campaign, each
naming who made it and the run it was made against. Every foreign key
cascades, apart from ``created_by``: a correction to a beat that no longer
exists — its run or its session deleted — has nothing left to correct. The
five actions are ``BeatCorrection``'s; a rewrite's text is bounded as the
recompose request bounds it (``MAX_REWRITE_CHARS``, 500). Created empty: the
corrections that existed before were in browser tabs.

**``session_summary_versions``** (IS-379, D51). Every text ``sessions.summary``
has held, append-only; the newest row is the one showing. ``sessions.summary``
stays canonical and every reader keeps using it. ``created_at`` is
``clock_timestamp()`` so rows written in one transaction still order.

**The backfill.** Each session with a summary gets:

* one ``legacy`` row per recomposed run that kept a ``previous_summary`` — the
  text that run replaced — at the run's ``created_at``;
* one ``legacy`` row for the summary it has now, at
  ``coalesce(transcript_updated_at, updated_at)`` — but never earlier than a
  microsecond after the newest of those runs. ``transcript_updated_at`` is
  stamped by processing and not by a regenerate, so on a regenerated session
  it is *older* than the runs, and taken alone it would put the summary
  showing today behind the text it replaced. The newest row always equals
  ``sessions.summary``, which is what "showing" means.

A session whose summary is NULL gets no rows, so a list is never "showing"
something the session does not show. A session that already has rows is
skipped, which makes the upgrade safe to run twice.

**Downgrade** drops both tables. Nothing else reads them; the older code keeps
reading ``sessions.summary`` and ``previous_summary``, which this never
changes.

Raw DDL and TEXT + CHECK rather than ``sa.Enum``, per the house rule. The
allowed values are module constants so a test can compare them with the
models'.

Revision ID: c5d6e7f8a9b1
Revises: f3a4b5c6d7e8
Create Date: 2026-09-24

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "c5d6e7f8a9b1"
down_revision = "f3a4b5c6d7e8"
branch_labels = None
depends_on = None


ACTIONS_SQL = "'strike', 'rewrite', 'relabel', 'emphasise', 'unemphasise'"
SOURCES_SQL = "'pipeline', 'rewrite', 'gm_edit', 'put_back', 'import', 'legacy'"
#: ``app.schemas.session_beat.MAX_REWRITE_CHARS``, as it was when this ran.
MAX_REWRITE_CHARS = 500


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS session_pending_corrections (
            id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            session_id   UUID NOT NULL
                         REFERENCES sessions (id) ON DELETE CASCADE,
            base_run_id  UUID NOT NULL
                         REFERENCES summarisation_runs (id) ON DELETE CASCADE,
            beat_id      UUID NOT NULL
                         REFERENCES session_beats (id) ON DELETE CASCADE,
            action       TEXT NOT NULL,
            summary      TEXT,
            kind         TEXT,
            created_by   UUID REFERENCES users (id) ON DELETE SET NULL,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            updated_at   TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            CONSTRAINT ck_session_pending_corrections_action
                CHECK (action IN ({ACTIONS_SQL})),
            CONSTRAINT ck_session_pending_corrections_summary_length
                CHECK (summary IS NULL
                       OR char_length(summary) <= {MAX_REWRITE_CHARS}),
            CONSTRAINT uq_session_pending_corrections_beat_action
                UNIQUE (session_id, beat_id, action)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_session_pending_corrections_session "
        "ON session_pending_corrections (session_id)"
    )

    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS session_summary_versions (
            id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            session_id        UUID NOT NULL
                              REFERENCES sessions (id) ON DELETE CASCADE,
            text              TEXT NOT NULL,
            source            TEXT NOT NULL,
            run_id            UUID
                              REFERENCES summarisation_runs (id) ON DELETE SET NULL,
            correction_count  INTEGER,
            restored_from_id  UUID
                              REFERENCES session_summary_versions (id)
                              ON DELETE SET NULL,
            created_by        UUID REFERENCES users (id) ON DELETE SET NULL,
            created_at        TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            CONSTRAINT ck_session_summary_versions_source
                CHECK (source IN ({SOURCES_SQL}))
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_session_summary_versions_session "
        "ON session_summary_versions (session_id, created_at)"
    )

    # The backfill — see the module docstring. One statement, over sessions
    # that have a summary and no versions yet.
    op.execute(
        """
        WITH todo AS (
            SELECT s.id, s.summary,
                   coalesce(s.transcript_updated_at, s.updated_at) AS written_at
            FROM sessions s
            WHERE s.summary IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1 FROM session_summary_versions v
                  WHERE v.session_id = s.id
              )
        ),
        replaced AS (
            SELECT r.session_id, r.previous_summary AS text, r.created_at
            FROM summarisation_runs r
            JOIN todo ON todo.id = r.session_id
            WHERE r.recomposed_from_run_id IS NOT NULL
              AND r.previous_summary IS NOT NULL
        ),
        newest_replaced AS (
            SELECT session_id, max(created_at) AS at
            FROM replaced
            GROUP BY session_id
        )
        INSERT INTO session_summary_versions
            (id, session_id, text, source, created_at)
        SELECT gen_random_uuid(), session_id, text, 'legacy', created_at
        FROM replaced
        UNION ALL
        SELECT gen_random_uuid(), todo.id, todo.summary, 'legacy',
               CASE
                   WHEN newest_replaced.at IS NULL THEN todo.written_at
                   ELSE greatest(
                       todo.written_at,
                       newest_replaced.at + interval '1 microsecond'
                   )
               END
        FROM todo
        LEFT JOIN newest_replaced ON newest_replaced.session_id = todo.id
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS session_summary_versions")
    op.execute("DROP TABLE IF EXISTS session_pending_corrections")
