"""Handouts, private files, and rules' "Make it ours" (lane 8 PR 5, #734, §3.8, §3.10)

**Attachments.** A new table, ``lore_attachments``: one row per file on a
page (``image | pdf | text``), stored under
``media_root/private/campaigns/{cid}/files/{uuid}.{ext}`` — a random name,
unlike a page's public picture, **and** one level below the public media
root, which is what stops the name being the only thing standing between the
file and nginx's public, cache-forever ``/media/`` location (W7 — see
``app.services.files_service`` and ``nginx.conf``). A handout is simply a
``document`` page with an attachment; no new ``LoreType`` value is needed.

**Private files (W7).** Nothing here serves a file: the files route
(``app.services.files_service``, ``app.routers.campaigns``) decides on every
request whether the caller may read it, then answers with
``X-Accel-Redirect`` to nginx's ``internal`` location, which is aliased into
the same ``private/`` subtree — refused a second, independent way by a
``return 404`` on ``/media/private/`` itself. This migration only gives that
route something to check against.

**Reveals (W8), on ``shelf_reveals``.** Every column here is additive:

* ``lore_entry_id`` — the handout being shown. ``NULL`` for the shelf's
  existing card reveals (#245), which this migration does not touch.
* ``piece_label`` — which piece of a page was shown (the torn letter,
  IS-098): ``NULL`` means "the whole page".
* ``audience_kind`` / ``audience_user_id`` / ``audience_party_id`` — lane 7's
  audience model (``app.services.audience_service``), the same shape as a
  wiki page's own. ``DEFAULT 'table'`` is what every reveal already meant:
  today's ``targets: ["players"]`` was always the whole table.
* ``shelf_reveal_audience_people`` — the ``chosen`` audience's named people,
  lane 7's ``PeopleTable`` shape.
* ``session_id`` becomes **nullable** — a handout can be shown between
  sessions, from the wiki, outside a live game (W8's "between sessions").

A handout's own audience, read at request time, is **the union of its live
(unrevoked) reveals** — not stored, computed by
``app.services.handout_service``.

**"Make it ours" (IS-068, IS-123).** ``lore_entries.source_reference_entry_id``
names the rules-pack entry ("Marsh viper", a spell, an item) a page was made
from, so the page can show "Based on Marsh viper" and the rules chapter needs
no new endpoint of its own — ``GET /reference/{id}`` already reads it.

**``ck_notifications_kind`` gains ``handout_shown``** (D61: the bell told when
a handout has been shown), and **``ck_notifications_subject_type`` gains
``lore_entry``** (the handout's own page is the subject). Both lists are the
**union** of every kind and subject type before it on the chain —
``KINDS_SQL_BEFORE`` is exactly ``10b2c3d4e5f6``'s (lane 10 PR 4b, the last
kind widen before this one: ``10a1b2c3d4e5``'s union plus
``reveal_taken_back``) and ``SUBJECT_TYPES_SQL_BEFORE`` is exactly
``7f2d0c1a3b4e``'s (lane 7 PR 2, the last subject-type widen), so an upgrade
through this revision keeps every kind and subject type the chain already
relies on.

**Lane 10's ``shelf_reveals`` columns (#883).** ``discord_message_id`` and
``discord_channel_id`` belong to lane 10's ``10b2c3d4e5f6``, which was written
on another chain; lane 8 was re-chained onto it at merge, so it now runs
before this migration. This migration neither adds nor drops those two
columns — its downgrade leaves them to ``10b2c3d4e5f6``'s. Every column it
does add to ``shelf_reveals`` uses ``ADD COLUMN IF NOT EXISTS``, and the
downgrade ``DROP COLUMN IF EXISTS``.

**Downgrade** deletes the ``handout_shown`` and ``lore_entry`` bell rows, then
**every handout reveal** (``lore_entry_id`` set), before narrowing
``shelf_reveals`` back: the older schema has no reveal audience and lists every
live reveal on a session for the whole table, so a handout shown to one player
would otherwise have its title shown to everyone. Attachments, the people
table, and "Make it ours" links are lost.

Revision ID: 8a7b8c9d0e1f
Revises: 8f6a7b8c9d0e
Create Date: 2026-09-27

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "8a7b8c9d0e1f"
down_revision = "8f6a7b8c9d0e"
branch_labels = None
depends_on = None

#: The kinds this migration adds.
HANDOUT_KINDS = ("handout_shown",)
#: The subject types this migration adds.
HANDOUT_SUBJECTS = ("lore_entry",)

#: ``10b2c3d4e5f6``'s (lane 10 PR 4b) list — the union in force on this chain
#: before this migration (``10a1b2c3d4e5``'s, plus ``reveal_taken_back``).
#: What ``downgrade`` narrows back to.
KINDS_SQL_BEFORE = (
    "'session_scheduled', 'session_confirmed', 'session_cancelled', "
    "'vote_opened', 'rsvp_requested', 'transcript_ready', 'summary_ready', "
    "'wiki_suggestions', 'member_joined', 'ownership_offer', "
    "'ownership_answered', 'calendar_invite', 'transcript_failed', "
    "'safety_waiting', 'server_ownership_offer', 'campaign_handed_on', "
    "'thread_started', 'thread_reply', 'rumour_decided', 'thread_widened', "
    "'session_reminder', 'session_at_risk', 'audio_deletion_pending', "
    "'feedback_requested', 'reveal_taken_back'"
)
KINDS_SQL = KINDS_SQL_BEFORE + ", " + ", ".join(f"'{k}'" for k in HANDOUT_KINDS)

#: ``7f2d0c1a3b4e``'s (lane 7 PR 2) list — the union in force on this branch
#: before this migration.
SUBJECT_TYPES_SQL_BEFORE = (
    "'session', 'campaign', 'wiki_proposal_batch', 'ownership_offer', "
    "'membership', 'server_ownership_offer', 'discussion_thread', "
    "'discussion_post'"
)
SUBJECT_TYPES_SQL = (
    SUBJECT_TYPES_SQL_BEFORE + ", " + ", ".join(f"'{s}'" for s in HANDOUT_SUBJECTS)
)

#: The audience kinds a reveal (like a page) may carry — lane 7's model.
AUDIENCE_KINDS_SQL = "'table', 'party', 'mine', 'chosen', 'gm'"


def _check(name: str, column: str, values_sql: str) -> None:
    op.execute(f"ALTER TABLE notifications DROP CONSTRAINT IF EXISTS {name}")
    op.execute(
        f"ALTER TABLE notifications ADD CONSTRAINT {name} "
        f"CHECK ({column} IN ({values_sql}))"
    )


def upgrade() -> None:
    # ── Attachments ──────────────────────────────────────────────────────
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS lore_attachments (
            id            UUID PRIMARY KEY,
            lore_entry_id UUID NOT NULL
                          REFERENCES lore_entries (id) ON DELETE CASCADE,
            kind          TEXT NOT NULL,
            path          TEXT NOT NULL,
            bytes         INTEGER NOT NULL,
            pages         INTEGER,
            created_by    UUID REFERENCES users (id) ON DELETE SET NULL,
            created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_lore_attachments_kind
                CHECK (kind IN ('image', 'pdf', 'text'))
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_lore_attachments_lore_entry_id "
        "ON lore_attachments (lore_entry_id)"
    )

    # ── "Make it ours" ───────────────────────────────────────────────────
    op.execute(
        "ALTER TABLE lore_entries ADD COLUMN IF NOT EXISTS "
        "source_reference_entry_id UUID "
        "REFERENCES reference_entries (id) ON DELETE SET NULL"
    )

    # ── Reveals: audience, page, nullable session (W8) ──────────────────
    # ADD COLUMN IF NOT EXISTS throughout: lane 10's #883 touches this same
    # table on another chain (see module docstring).
    op.execute(
        "ALTER TABLE shelf_reveals ADD COLUMN IF NOT EXISTS lore_entry_id UUID "
        "REFERENCES lore_entries (id) ON DELETE CASCADE"
    )
    op.execute("ALTER TABLE shelf_reveals ADD COLUMN IF NOT EXISTS piece_label TEXT")
    op.execute(
        "ALTER TABLE shelf_reveals ADD COLUMN IF NOT EXISTS audience_kind TEXT "
        "NOT NULL DEFAULT 'table'"
    )
    op.execute(
        "ALTER TABLE shelf_reveals DROP CONSTRAINT IF EXISTS "
        "ck_shelf_reveals_audience_kind"
    )
    op.execute(
        "ALTER TABLE shelf_reveals ADD CONSTRAINT ck_shelf_reveals_audience_kind "
        f"CHECK (audience_kind IN ({AUDIENCE_KINDS_SQL}))"
    )
    op.execute(
        "ALTER TABLE shelf_reveals ADD COLUMN IF NOT EXISTS audience_user_id UUID "
        "REFERENCES users (id) ON DELETE SET NULL"
    )
    op.execute(
        "ALTER TABLE shelf_reveals ADD COLUMN IF NOT EXISTS audience_party_id UUID "
        "REFERENCES parties (id) ON DELETE SET NULL"
    )
    # A handout shown outside play (W8) has no session.
    op.execute("ALTER TABLE shelf_reveals ALTER COLUMN session_id DROP NOT NULL")

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS shelf_reveal_audience_people (
            id           UUID PRIMARY KEY,
            reveal_id    UUID NOT NULL
                         REFERENCES shelf_reveals (id) ON DELETE CASCADE,
            user_id      UUID REFERENCES users (id) ON DELETE CASCADE,
            character_id UUID REFERENCES campaign_characters (id) ON DELETE CASCADE,
            CONSTRAINT ck_shelf_reveal_audience_people_who
                CHECK (num_nonnulls(user_id, character_id) = 1)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_shelf_reveal_audience_people_reveal_id "
        "ON shelf_reveal_audience_people (reveal_id)"
    )
    # The model's other indexes (``app.models.shelf_reveal``); a test holds a
    # migrated database's to the model's.
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_shelf_reveal_audience_people_user_id "
        "ON shelf_reveal_audience_people (user_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_shelf_reveal_audience_people_character_id "
        "ON shelf_reveal_audience_people (character_id)"
    )
    # A handout's live reveals: "the union of every reveal naming this page
    # that hasn't been revoked".
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_shelf_reveals_lore_entry_live "
        "ON shelf_reveals (lore_entry_id, revealed_at) WHERE revoked_at IS NULL"
    )

    # ── The bell (D61) ───────────────────────────────────────────────────
    _check("ck_notifications_kind", "kind", KINDS_SQL)
    _check("ck_notifications_subject_type", "subject_type", SUBJECT_TYPES_SQL)


def downgrade() -> None:
    kinds = ", ".join(f"'{k}'" for k in HANDOUT_KINDS)
    subjects = ", ".join(f"'{s}'" for s in HANDOUT_SUBJECTS)
    op.execute(
        f"DELETE FROM notifications WHERE kind IN ({kinds}) "
        f"OR subject_type IN ({subjects})"
    )
    _check("ck_notifications_kind", "kind", KINDS_SQL_BEFORE)
    _check("ck_notifications_subject_type", "subject_type", SUBJECT_TYPES_SQL_BEFORE)

    op.execute("DROP INDEX IF EXISTS ix_shelf_reveal_audience_people_character_id")
    op.execute("DROP INDEX IF EXISTS ix_shelf_reveal_audience_people_user_id")
    op.execute("DROP TABLE IF EXISTS shelf_reveal_audience_people")
    op.execute("DROP INDEX IF EXISTS ix_shelf_reveals_lore_entry_live")
    # Every handout reveal goes, not only the ones made outside play: the
    # older schema has no audience column and shows every live reveal on a
    # session to the whole table, so a handout shown to one player (or to the
    # GMs) would otherwise have its title listed for everyone. The sessionless
    # ones could not survive ``session_id NOT NULL`` either way. Real data,
    # not only an empty table: this is why the test seeds both kinds.
    op.execute("DELETE FROM shelf_reveals WHERE lore_entry_id IS NOT NULL")
    op.execute("DELETE FROM shelf_reveals WHERE session_id IS NULL")
    op.execute("ALTER TABLE shelf_reveals ALTER COLUMN session_id SET NOT NULL")
    op.execute("ALTER TABLE shelf_reveals DROP COLUMN IF EXISTS audience_party_id")
    op.execute("ALTER TABLE shelf_reveals DROP COLUMN IF EXISTS audience_user_id")
    op.execute(
        "ALTER TABLE shelf_reveals DROP CONSTRAINT IF EXISTS "
        "ck_shelf_reveals_audience_kind"
    )
    op.execute("ALTER TABLE shelf_reveals DROP COLUMN IF EXISTS audience_kind")
    op.execute("ALTER TABLE shelf_reveals DROP COLUMN IF EXISTS piece_label")
    op.execute("ALTER TABLE shelf_reveals DROP COLUMN IF EXISTS lore_entry_id")

    op.execute(
        "ALTER TABLE lore_entries DROP COLUMN IF EXISTS source_reference_entry_id"
    )

    op.execute("DROP TABLE IF EXISTS lore_attachments")
