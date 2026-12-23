"""When a vote opened, and a session its GM un-completed (#1636).

* ``sessions.voting_opened_at``: when the vote that is open now opened. The
  nudge to people who haven't voted, and the "closes at" on Home and This week,
  count from it. ``created_at`` was wrong for a vote started again. Votes that
  are open now get their ``created_at``, which is what was used for them until
  this revision.
* ``sessions.auto_complete_skipped_at``: a GM moved this session back from
  completed after its time was up, so the clock leaves it alone until it moves.
* ``ck_notifications_kind`` gains ``vote_undecided``: a vote came to its closing
  time with nobody free. ``KINDS_BEFORE`` is what ``f1582a1b2c3d``, the last
  widen of this CHECK on the chain, left in force. Its subject is a
  ``session``, which was already allowed.

**Downgrade** deletes the rows of the new kind, which the narrowed CHECK would
refuse, narrows it, and drops both columns.

Revision ID: f1636a1b2c3d
Revises: f1727a1b2c3d
Create Date: 2026-12-23

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "f1636a1b2c3d"
down_revision = "f1727a1b2c3d"
branch_labels = None
depends_on = None


KINDS_BEFORE = (
    "session_scheduled",
    "session_confirmed",
    "session_cancelled",
    "vote_opened",
    "rsvp_requested",
    "transcript_ready",
    "summary_ready",
    "wiki_suggestions",
    "member_joined",
    "ownership_offer",
    "ownership_answered",
    "calendar_invite",
    "transcript_failed",
    "safety_waiting",
    "server_ownership_offer",
    "campaign_handed_on",
    "thread_started",
    "thread_reply",
    "rumour_decided",
    "thread_widened",
    "session_reminder",
    "session_at_risk",
    "audio_deletion_pending",
    "feedback_requested",
    "reveal_taken_back",
    "handout_shown",
    "level_waiting",
    "campaign_invitation",
    "voices_to_name",
    "backup_failed",
    "erasure_finished",
    "erasure_incomplete",
)
NEW_KIND = "vote_undecided"


def _kind_check(kinds: tuple[str, ...]) -> None:
    listed = ", ".join(f"'{kind}'" for kind in kinds)
    op.execute(
        "ALTER TABLE notifications DROP CONSTRAINT IF EXISTS ck_notifications_kind"
    )
    op.execute(
        "ALTER TABLE notifications ADD CONSTRAINT ck_notifications_kind "
        f"CHECK (kind IN ({listed}))"
    )


def upgrade() -> None:
    op.execute("ALTER TABLE sessions ADD COLUMN voting_opened_at timestamptz")
    op.execute("ALTER TABLE sessions ADD COLUMN auto_complete_skipped_at timestamptz")
    op.execute(
        "UPDATE sessions SET voting_opened_at = created_at "
        "WHERE status = 'proposed' AND scheduling_mode = 'vote'"
    )
    _kind_check((*KINDS_BEFORE, NEW_KIND))


def downgrade() -> None:
    op.execute("DELETE FROM notifications WHERE kind = 'vote_undecided'")
    _kind_check(KINDS_BEFORE)
    op.execute("ALTER TABLE sessions DROP COLUMN auto_complete_skipped_at")
    op.execute("ALTER TABLE sessions DROP COLUMN voting_opened_at")
