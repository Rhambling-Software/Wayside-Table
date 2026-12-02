"""Session transcript versions (#1491).

**``session_transcript_versions``**: every text ``sessions.transcript`` has
held, the last five of them (Q285), one row per write and the newest showing.
Modelled on ``session_summary_versions`` (IS-379, D51) with the same columns
bar the summary's run and correction count, and the same CHECK on ``source``.

Every write path records one: the pipeline (first run, retry, Process again),
a GM's edit, a version put back, an import, and erasure's scrub. Erasure also
scrubs a member's words from every stored version (D94), and retention drops
the rows with the transcript.

**Backfill.** Each session that has a transcript gets one ``legacy`` row
holding it, dated when it was last written, so the version list is never
empty for a transcript that exists. Nothing older is recoverable.

Revises ``f1464a1b2c3d``. The downgrade drops the table.
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a1491b2c3d4e"
down_revision = "f1464a1b2c3d"
branch_labels = None
depends_on = None

SOURCES = ("pipeline", "gm_edit", "put_back", "import", "erasure", "legacy")
SOURCES_SQL = ", ".join(f"'{source}'" for source in SOURCES)


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS session_transcript_versions (
            id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            session_id        UUID NOT NULL
                              REFERENCES sessions (id) ON DELETE CASCADE,
            text              TEXT NOT NULL,
            source            TEXT NOT NULL,
            restored_from_id  UUID
                              REFERENCES session_transcript_versions (id)
                              ON DELETE SET NULL,
            created_by        UUID REFERENCES users (id) ON DELETE SET NULL,
            created_at        TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            CONSTRAINT ck_session_transcript_versions_source
                CHECK (source IN ({SOURCES_SQL}))
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_session_transcript_versions_session "
        "ON session_transcript_versions (session_id, created_at)"
    )
    op.execute(
        """
        INSERT INTO session_transcript_versions
            (id, session_id, text, source, created_at)
        SELECT gen_random_uuid(), s.id, s.transcript, 'legacy',
               coalesce(s.transcript_updated_at, s.updated_at, now())
        FROM sessions s
        WHERE s.transcript IS NOT NULL
          AND NOT EXISTS (
              SELECT 1 FROM session_transcript_versions v
              WHERE v.session_id = s.id
          )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS session_transcript_versions")
