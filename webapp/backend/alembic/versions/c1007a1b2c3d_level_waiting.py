"""A level a milestone campaign's GM has handed to the player (D255, #1007).

In a campaign that levels by milestones only the GM could level a character:
the GM says when, and there was no way to hand "Level 7 is waiting" to the
player the way the XP ledger does in an XP campaign. The owner's answer (D255):
the GM marks the next level as waiting, and the player does it.

**``character_sheets`` gains three nullable columns**: ``level_waiting_to`` (the
level that is waiting — the mark counts only while it names the level after the
sheet's own, so a level changed some other way leaves a stale mark meaning
nothing rather than handing over a level nobody offered), ``level_waiting_at``
and ``level_waiting_by`` (which GM, ``ON DELETE SET NULL``). They are table
state, not sheet content: ``character_sheet_versions`` has no such columns,
setting or clearing the mark bumps no version, and no export reads them.

Nullable, not backfilled: NULL means "nothing is waiting", true of every
existing sheet — a milestone campaign's players could not level before this,
and still cannot until their GM says so.

**``ck_notifications_kind`` gains ``level_waiting``**: the bell tells the
player when the GM sets the mark. ``KINDS_SQL_BEFORE`` is exactly
``8a7b8c9d0e1f``'s (lane 8 PR 5, the last migration on the chain to widen this
CHECK, with ``handout_shown``). Its subject is the character's page
(``lore_entry``, already in ``ck_notifications_subject_type``).

**Downgrade** deletes the ``level_waiting`` bell rows (the narrowed CHECK would
refuse them), narrows the CHECK and drops the columns. A level that was waiting
is then simply not waiting: the GM levels the character, as before.

Revision ID: c1007a1b2c3d
Revises: b680d1e2f3a4
Create Date: 2026-10-01

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "c1007a1b2c3d"
down_revision = "b680d1e2f3a4"
branch_labels = None
depends_on = None

#: The kinds this migration adds.
LEVEL_KINDS = ("level_waiting",)

#: ``8a7b8c9d0e1f``'s list — the union in force before this migration. What
#: ``downgrade`` narrows back to.
KINDS_SQL_BEFORE = (
    "'session_scheduled', 'session_confirmed', 'session_cancelled', "
    "'vote_opened', 'rsvp_requested', 'transcript_ready', 'summary_ready', "
    "'wiki_suggestions', 'member_joined', 'ownership_offer', "
    "'ownership_answered', 'calendar_invite', 'transcript_failed', "
    "'safety_waiting', 'server_ownership_offer', 'campaign_handed_on', "
    "'thread_started', 'thread_reply', 'rumour_decided', 'thread_widened', "
    "'session_reminder', 'session_at_risk', 'audio_deletion_pending', "
    "'feedback_requested', 'reveal_taken_back', 'handout_shown'"
)
KINDS_SQL = KINDS_SQL_BEFORE + ", " + ", ".join(f"'{k}'" for k in LEVEL_KINDS)

COLUMNS = (
    ("level_waiting_to", "INTEGER"),
    ("level_waiting_at", "TIMESTAMPTZ"),
    ("level_waiting_by", "UUID REFERENCES users(id) ON DELETE SET NULL"),
)


def _kind_check(values_sql: str) -> None:
    op.execute(
        "ALTER TABLE notifications DROP CONSTRAINT IF EXISTS ck_notifications_kind"
    )
    op.execute(
        "ALTER TABLE notifications ADD CONSTRAINT ck_notifications_kind "
        f"CHECK (kind IN ({values_sql}))"
    )


def upgrade() -> None:
    for name, ddl in COLUMNS:
        op.execute(
            f"ALTER TABLE character_sheets ADD COLUMN IF NOT EXISTS {name} {ddl}"
        )
    _kind_check(KINDS_SQL)


def downgrade() -> None:
    kinds = ", ".join(f"'{k}'" for k in LEVEL_KINDS)
    op.execute(f"DELETE FROM notifications WHERE kind IN ({kinds})")
    _kind_check(KINDS_SQL_BEFORE)
    for name, _ddl in reversed(COLUMNS):
        op.execute(f"ALTER TABLE character_sheets DROP COLUMN IF EXISTS {name}")
