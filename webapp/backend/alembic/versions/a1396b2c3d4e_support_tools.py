"""What an administrator needs to help with a recording (#1396)

* ``sessions.audio_processing_progress_at``: the last sign of life of the run
  that is processing the recording, and when it ended. One that has been quiet
  for hours is stuck.
* ``maps.tiles_status_at``: when the map's picture was last taken in hand, so a
  failure can say since when.
* ``session_usage.by_administrator``: an administrator started that run from
  Admin.
* ``ck_notifications_kind`` gains the four kinds that tell a campaign's GMs what
  an administrator did. ``KINDS_BEFORE`` is what ``f1636a1b2c3d``, the last widen
  of this CHECK on the chain, left in force.

**Downgrade** deletes the rows of the new kinds, which the narrowed CHECK would
refuse, narrows it, and drops the columns.

Revision ID: a1396b2c3d4e
Revises: a1435b2c3d4e
Create Date: 2026-12-29
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a1396b2c3d4e"
down_revision = "a1435b2c3d4e"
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
    "vote_undecided",
)
NEW_KINDS = (
    "admin_processing_again",
    "admin_new_summary",
    "admin_stopped_processing",
    "admin_wiki_suggestions",
)


def _listed(kinds: tuple[str, ...]) -> str:
    return ", ".join(f"'{kind}'" for kind in kinds)


def _kind_check(kinds: tuple[str, ...]) -> None:
    op.execute(
        "ALTER TABLE notifications DROP CONSTRAINT IF EXISTS ck_notifications_kind"
    )
    op.execute(
        "ALTER TABLE notifications ADD CONSTRAINT ck_notifications_kind "
        f"CHECK (kind IN ({_listed(kinds)}))"
    )


def upgrade() -> None:
    op.execute(
        "ALTER TABLE sessions ADD COLUMN audio_processing_progress_at timestamptz"
    )
    op.execute("ALTER TABLE maps ADD COLUMN tiles_status_at timestamptz")
    op.execute(
        "ALTER TABLE session_usage ADD COLUMN by_administrator boolean "
        "NOT NULL DEFAULT false"
    )
    _kind_check((*KINDS_BEFORE, *NEW_KINDS))


def downgrade() -> None:
    op.execute(f"DELETE FROM notifications WHERE kind IN ({_listed(NEW_KINDS)})")
    _kind_check(KINDS_BEFORE)
    op.execute("ALTER TABLE session_usage DROP COLUMN by_administrator")
    op.execute("ALTER TABLE maps DROP COLUMN tiles_status_at")
    op.execute("ALTER TABLE sessions DROP COLUMN audio_processing_progress_at")
