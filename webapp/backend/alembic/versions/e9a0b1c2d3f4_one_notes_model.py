"""One notes model: mine, table and gm (D30, D97, D98, D106)

A session had three kinds of note: ``sessions.session_notes`` (the GM wrote it,
everyone read it), and per-person ``session_notes`` rows that were ``private``
(the author alone) or ``public`` (a GM's, read by everyone in the journal —
which is also where the automatic journal entry wrote). D97 makes them one
model with three audiences:

* ``mine`` — **Just me and the GM**. A player's own; every GM can read it.
* ``table`` — **The table**. One per session; anyone at the table edits it.
* ``gm`` — **GMs only**. One per session, shared by the GMs.

A shared note (``table``, ``gm``) keeps every save in ``session_note_versions``,
#808's version shape (``TextVersionMixin``), and says who saved it last in
``session_notes.updated_by_id``. On a shared note ``user_id`` means "created
by".

**The data, in this order:**

1. A **player's** ``private`` note becomes their ``mine`` — the same note, now
   readable by the GMs (D106). "Player" is anyone who is not a GM of the
   campaign today, former members included.
2. **``sessions.session_notes``** becomes the session's ``table`` note, and its
   first version, ``legacy``.
3. **Every ``public`` note** — each GM's, and the journal task's entries,
   which were written as public notes under the session's creator — is added
   to the table note. With more than one text, each is headed by a line
   ``— {display name}`` (``— Session notes`` for the old column), so nothing
   is lost and it is clear who wrote what. The combined text is a
   ``migrated`` version.
4. **Every GM's ``private`` note** makes the ``gm`` note the same way (D106:
   nothing stays hidden from the GMs), recorded as ``migrated``.
5. The ``public`` and ``private`` rows that were combined are removed. A blank
   one (only whitespace) contributes nothing and goes too.
6. **``sessions.session_notes`` is dropped.** ``Session.session_notes`` is now
   a read-only view of the table note in the ORM, so the session response,
   the bot's ``/recap`` and the export keep their field. A column kept and no
   longer written would drift from the note and still be read by anything
   that forgot; there is one text now, in one place.

An assembled note has no "last changed by" (``updated_by_id`` NULL: nobody
saved that text), is created by the first person whose text is in it (the
session's creator when there is none), and is dated by the newest text in it.

``notevisibility`` becomes ``TEXT`` + CHECK (the house rule) and the enum type
is dropped. Uniqueness is a partial index per shape: one ``mine`` per (session,
user), one ``table`` and one ``gm`` per session.

**Downgrade** is honest but lossy, because text that was combined cannot be
un-combined:

* the table note goes back into ``sessions.session_notes`` — the old model's
  "everyone reads it" text — rather than into a ``public`` row;
* the ``gm`` note becomes a ``private`` note of whoever created it, added
  under a ``— GMs only`` line to that person's own note if they have one. Not
  ``public``: the old journal showed public notes to every member, and a note
  written for the GMs must not reach the players on the way back;
* ``mine`` becomes ``private``;
* the versions and ``updated_by_id`` are dropped.

No text is lost. Authorship is: every combined text stays under its ``— name``
line but belongs to one person, the other GMs lose sight of the old GMs' note,
and the history goes.

Revision ID: e9a0b1c2d3f4
Revises: d7e8f9a0b1c3
Create Date: 2026-09-24

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "e9a0b1c2d3f4"
down_revision = "d7e8f9a0b1c3"
branch_labels = None
depends_on = None


AUDIENCES_SQL = "'mine', 'table', 'gm'"
SOURCES_SQL = "'edit', 'put_back', 'legacy', 'migrated', 'moved'"
#: The line heading the old ``sessions.session_notes`` text in a combined note.
SESSION_NOTES_LABEL = "Session notes"
#: The line heading a GMs' note added to someone's own note on the way down.
GM_NOTE_LABEL = "GMs only"


def upgrade() -> None:
    # ── The shape ────────────────────────────────────────────────────────────
    op.execute(
        "ALTER TABLE session_notes "
        "DROP CONSTRAINT IF EXISTS uq_session_notes_session_user_visibility"
    )
    op.execute("ALTER TABLE session_notes ALTER COLUMN visibility DROP DEFAULT")
    op.execute(
        "ALTER TABLE session_notes "
        "ALTER COLUMN visibility TYPE TEXT USING visibility::text"
    )
    op.execute(
        "ALTER TABLE session_notes ADD COLUMN IF NOT EXISTS updated_by_id UUID "
        "REFERENCES users (id) ON DELETE SET NULL"
    )
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS session_note_versions (
            id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            note_id           UUID NOT NULL
                              REFERENCES session_notes (id) ON DELETE CASCADE,
            text              TEXT NOT NULL,
            source            TEXT NOT NULL,
            restored_from_id  UUID
                              REFERENCES session_note_versions (id)
                              ON DELETE SET NULL,
            created_by        UUID REFERENCES users (id) ON DELETE SET NULL,
            created_at        TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            CONSTRAINT ck_session_note_versions_source
                CHECK (source IN ({SOURCES_SQL}))
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_session_note_versions_note "
        "ON session_note_versions (note_id, created_at)"
    )

    # ── 1. A player's private note is their "just me and the GM" note ───────
    op.execute(
        """
        UPDATE session_notes n
        SET visibility = 'mine',
            -- Nobody else could write it, so they saved it last.
            updated_by_id = n.user_id
        FROM sessions s
        WHERE s.id = n.session_id
          AND n.visibility = 'private'
          AND NOT EXISTS (
              SELECT 1 FROM campaign_members m
              WHERE m.campaign_id = s.campaign_id
                AND m.user_id = n.user_id
                AND m.role::text = 'gm'
          )
        """
    )

    # ── 2–4. Every text that makes a shared note, and the notes they make ───
    # What is left private is a GM's (step 4); every public note is the
    # table's (step 3); the old column is the table's too (step 2).
    op.execute(
        f"""
        CREATE TEMP TABLE l4e_sources AS
        SELECT s.id AS session_id,
               'table'::text AS audience,
               0 AS ord,
               s.updated_at AS written_at,
               NULL::uuid AS author,
               '{SESSION_NOTES_LABEL}'::text AS label,
               s.session_notes AS body,
               s.updated_at AS touched,
               true AS is_legacy
        FROM sessions s
        WHERE coalesce(s.session_notes, '') ~ '\\S'
        UNION ALL
        SELECT n.session_id,
               CASE n.visibility WHEN 'public' THEN 'table' ELSE 'gm' END,
               1,
               n.created_at,
               n.user_id,
               coalesce(u.display_name_override, u.display_name, 'Someone'),
               n.content,
               n.updated_at,
               false
        FROM session_notes n
        LEFT JOIN users u ON u.id = n.user_id
        WHERE n.visibility IN ('public', 'private')
          AND n.content ~ '\\S'
        """
    )
    op.execute(
        """
        CREATE TEMP TABLE l4e_notes AS
        SELECT gen_random_uuid() AS id,
               src.session_id,
               src.audience,
               CASE WHEN count(*) = 1 THEN min(src.body)
                    ELSE string_agg(
                        '— ' || src.label || E'\\n' || src.body,
                        E'\\n\\n'
                        ORDER BY src.ord, src.written_at, src.author
                    )
               END AS content,
               coalesce(
                   (array_agg(src.author ORDER BY src.ord, src.written_at)
                        FILTER (WHERE src.author IS NOT NULL))[1],
                   s.created_by
               ) AS user_id,
               min(src.written_at) AS created_at,
               bool_or(src.is_legacy) AS has_legacy,
               bool_or(NOT src.is_legacy) AS has_rows,
               s.updated_at AS legacy_at,
               -- The newest text in it; never at the legacy version's instant,
               -- so the migrated version is the newest, the one showing.
               CASE WHEN bool_or(src.is_legacy) AND bool_or(NOT src.is_legacy)
                    THEN greatest(max(src.touched),
                                  s.updated_at + interval '1 microsecond')
                    ELSE max(src.touched)
               END AS updated_at
        FROM l4e_sources src
        JOIN sessions s ON s.id = src.session_id
        GROUP BY src.session_id, src.audience, s.created_by, s.updated_at
        """
    )
    op.execute(
        """
        INSERT INTO session_notes
            (id, session_id, user_id, content, visibility,
             created_at, updated_at, updated_by_id)
        SELECT id, session_id, user_id, content, audience,
               created_at, updated_at, NULL
        FROM l4e_notes
        """
    )
    op.execute(
        """
        INSERT INTO session_note_versions (id, note_id, text, source, created_at)
        SELECT gen_random_uuid(), n.id, s.session_notes, 'legacy', n.legacy_at
        FROM l4e_notes n
        JOIN sessions s ON s.id = n.session_id
        WHERE n.audience = 'table' AND n.has_legacy
        UNION ALL
        SELECT gen_random_uuid(), n.id, n.content, 'migrated', n.updated_at
        FROM l4e_notes n
        WHERE n.has_rows
        """
    )

    # ── 5. The rows combined above ───────────────────────────────────────────
    op.execute("DELETE FROM session_notes WHERE visibility IN ('public', 'private')")
    op.execute("DROP TABLE l4e_notes")
    op.execute("DROP TABLE l4e_sources")

    # ── 6. The old column: the table note is the one text now ────────────────
    op.execute("ALTER TABLE sessions DROP COLUMN IF EXISTS session_notes")

    # ── The rules, now that every row keeps them ─────────────────────────────
    op.execute(
        "ALTER TABLE session_notes ADD CONSTRAINT ck_session_notes_visibility "
        f"CHECK (visibility IN ({AUDIENCES_SQL}))"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_session_notes_mine "
        "ON session_notes (session_id, user_id) WHERE visibility = 'mine'"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_session_notes_shared "
        "ON session_notes (session_id, visibility) "
        "WHERE visibility IN ('table', 'gm')"
    )
    op.execute("DROP TYPE IF EXISTS notevisibility")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_session_notes_shared")
    op.execute("DROP INDEX IF EXISTS uq_session_notes_mine")
    op.execute(
        "ALTER TABLE session_notes DROP CONSTRAINT IF EXISTS ck_session_notes_visibility"
    )

    # The table note is the old "everyone reads it" text.
    op.execute("ALTER TABLE sessions ADD COLUMN IF NOT EXISTS session_notes TEXT")
    op.execute(
        """
        UPDATE sessions s
        SET session_notes = n.content
        FROM session_notes n
        WHERE n.session_id = s.id
          AND n.visibility = 'table'
          AND n.content ~ '\\S'
        """
    )
    op.execute("DELETE FROM session_notes WHERE visibility = 'table'")

    # The GMs' note: its creator's private note — joined to their own, if they
    # have one (a GM made from a player), under a heading so it reads as two.
    op.execute(
        f"""
        UPDATE session_notes m
        SET content = CASE
                WHEN m.content !~ '\\S' THEN g.content
                ELSE m.content || E'\\n\\n— {GM_NOTE_LABEL}\\n' || g.content
            END,
            updated_at = greatest(m.updated_at, g.updated_at)
        FROM session_notes g
        WHERE g.visibility = 'gm'
          AND m.visibility = 'mine'
          AND m.session_id = g.session_id
          AND m.user_id = g.user_id
          AND g.content ~ '\\S'
        """
    )
    op.execute(
        """
        DELETE FROM session_notes g
        WHERE g.visibility = 'gm'
          AND EXISTS (
              SELECT 1 FROM session_notes m
              WHERE m.visibility = 'mine'
                AND m.session_id = g.session_id
                AND m.user_id = g.user_id
          )
        """
    )
    op.execute(
        "UPDATE session_notes SET visibility = 'private' "
        "WHERE visibility IN ('mine', 'gm')"
    )

    op.execute("DROP TABLE IF EXISTS session_note_versions")
    op.execute("ALTER TABLE session_notes DROP COLUMN IF EXISTS updated_by_id")
    op.execute("CREATE TYPE notevisibility AS ENUM ('private', 'public')")
    op.execute(
        "ALTER TABLE session_notes ALTER COLUMN visibility "
        "TYPE notevisibility USING visibility::notevisibility"
    )
    op.execute(
        "ALTER TABLE session_notes ALTER COLUMN visibility SET DEFAULT 'private'"
    )
    op.execute(
        "ALTER TABLE session_notes ADD CONSTRAINT "
        "uq_session_notes_session_user_visibility "
        "UNIQUE (session_id, user_id, visibility)"
    )
