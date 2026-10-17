"""Starting a campaign from another, and the one-shot's archive suggestion (#125).

Additive columns:

* ``campaigns.one_shot_archive_dismissed_at`` (TIMESTAMPTZ, nullable): when the
  GM answered the one-shot's single suggestion to archive it once its session
  is played. NULL on every existing campaign: none has been asked.
* ``campaign_invites.invited_role`` (TEXT + CHECK ``player`` or ``gm``, default
  ``player``): the role the holder gets on joining. Every existing invite adds
  a player, as it always did; only the invitations "Start a new campaign from
  this one" makes for the source's GMs say ``gm``.

* ``import_jobs.kind`` (TEXT + CHECK ``import`` or ``clone``, default
  ``import``) and ``import_jobs.clone_args`` (JSONB, nullable): what a job is,
  and for a clone the choices the worker builds it from. The hourly sweep
  queues a waiting job again with the task for its kind, and a clone's task
  needs its choices, which the first message carried and a lost one takes with
  it. Every existing job is an import.

* ``ck_notifications_kind`` gains ``campaign_invitation`` and
  ``ck_notifications_subject_type`` gains ``campaign_invite``: "Invite the same
  people" sends each person their invitation through the bell and, per their
  own settings, email. ``KINDS_SQL_BEFORE`` is exactly ``c1007a1b2c3d``'s union
  (the last kind widen on the chain) and ``SUBJECT_TYPES_SQL_BEFORE`` is
  ``8a7b8c9d0e1f``'s (the last subject-type widen).

**Downgrade** deletes the ``campaign_invitation`` bell rows (the narrowed CHECKs
would refuse them), narrows both CHECKs, drops the CHECKs and all the columns. An invite that said ``gm`` then
adds a player, which is what the invites page's own links have always done.

Revision ID: a125c0b1e5e1
Revises: a126ca1e0d01
Create Date: 2026-10-17

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a125c0b1e5e1"
down_revision = "a126ca1e0d01"
branch_labels = None
depends_on = None


#: The kind and subject type this migration adds.
INVITE_KINDS = ("campaign_invitation",)
INVITE_SUBJECTS = ("campaign_invite",)

#: ``c1007a1b2c3d``'s list: the union in force before this migration.
KINDS_SQL_BEFORE = (
    "'session_scheduled', 'session_confirmed', 'session_cancelled', "
    "'vote_opened', 'rsvp_requested', 'transcript_ready', 'summary_ready', "
    "'wiki_suggestions', 'member_joined', 'ownership_offer', "
    "'ownership_answered', 'calendar_invite', 'transcript_failed', "
    "'safety_waiting', 'server_ownership_offer', 'campaign_handed_on', "
    "'thread_started', 'thread_reply', 'rumour_decided', 'thread_widened', "
    "'session_reminder', 'session_at_risk', 'audio_deletion_pending', "
    "'feedback_requested', 'reveal_taken_back', 'handout_shown', "
    "'level_waiting'"
)
KINDS_SQL = KINDS_SQL_BEFORE + ", " + ", ".join(f"'{k}'" for k in INVITE_KINDS)

#: ``8a7b8c9d0e1f``'s list.
SUBJECT_TYPES_SQL_BEFORE = (
    "'session', 'campaign', 'wiki_proposal_batch', 'ownership_offer', "
    "'membership', 'server_ownership_offer', 'discussion_thread', "
    "'discussion_post', 'lore_entry'"
)
SUBJECT_TYPES_SQL = (
    SUBJECT_TYPES_SQL_BEFORE + ", " + ", ".join(f"'{s}'" for s in INVITE_SUBJECTS)
)


def _notification_checks(kinds_sql: str, subjects_sql: str) -> None:
    for name, column, values in (
        ("ck_notifications_kind", "kind", kinds_sql),
        ("ck_notifications_subject_type", "subject_type", subjects_sql),
    ):
        op.execute(f"ALTER TABLE notifications DROP CONSTRAINT IF EXISTS {name}")
        op.execute(
            f"ALTER TABLE notifications ADD CONSTRAINT {name} "
            f"CHECK ({column} IN ({values}))"
        )


def upgrade() -> None:
    op.execute(
        "ALTER TABLE campaigns ADD COLUMN IF NOT EXISTS "
        "one_shot_archive_dismissed_at TIMESTAMPTZ"
    )
    op.execute(
        "ALTER TABLE campaign_invites ADD COLUMN IF NOT EXISTS "
        "invited_role TEXT NOT NULL DEFAULT 'player'"
    )
    op.execute(
        "ALTER TABLE campaign_invites ADD CONSTRAINT ck_campaign_invites_invited_role "
        "CHECK (invited_role IN ('player', 'gm'))"
    )
    op.execute(
        "ALTER TABLE import_jobs ADD COLUMN IF NOT EXISTS "
        "kind TEXT NOT NULL DEFAULT 'import'"
    )
    op.execute("ALTER TABLE import_jobs ADD COLUMN IF NOT EXISTS clone_args JSONB")
    op.execute(
        "ALTER TABLE import_jobs ADD CONSTRAINT ck_import_jobs_kind "
        "CHECK (kind IN ('import', 'clone'))"
    )
    _notification_checks(KINDS_SQL, SUBJECT_TYPES_SQL)


def downgrade() -> None:
    kinds = ", ".join(f"'{k}'" for k in INVITE_KINDS)
    op.execute(f"DELETE FROM notifications WHERE kind IN ({kinds})")
    _notification_checks(KINDS_SQL_BEFORE, SUBJECT_TYPES_SQL_BEFORE)
    op.execute("ALTER TABLE import_jobs DROP CONSTRAINT IF EXISTS ck_import_jobs_kind")
    op.execute("ALTER TABLE import_jobs DROP COLUMN IF EXISTS clone_args")
    op.execute("ALTER TABLE import_jobs DROP COLUMN IF EXISTS kind")
    op.execute(
        "ALTER TABLE campaign_invites DROP CONSTRAINT IF EXISTS "
        "ck_campaign_invites_invited_role"
    )
    op.execute("ALTER TABLE campaign_invites DROP COLUMN IF EXISTS invited_role")
    op.execute(
        "ALTER TABLE campaigns DROP COLUMN IF EXISTS one_shot_archive_dismissed_at"
    )
