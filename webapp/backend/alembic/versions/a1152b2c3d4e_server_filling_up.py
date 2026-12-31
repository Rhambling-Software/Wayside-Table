"""Tell the administrators when the server is filling up (#1152)

* ``ck_notifications_kind`` gains ``server_filling_up`` and
  ``ck_notifications_subject_type`` gains ``server_load``. The values before are
  the ones ``a1857b2c3d4e`` and ``f1602a1b2c3d`` left in force.

**Downgrade** deletes the ``server_filling_up`` rows, which the narrowed CHECKs
would refuse.

Revision ID: a1152b2c3d4e
Revises: a1857b2c3d4e
Create Date: 2026-12-31
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a1152b2c3d4e"
down_revision = "a1857b2c3d4e"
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
    "admin_processing_again",
    "admin_new_summary",
    "admin_stopped_processing",
    "admin_wiki_suggestions",
    "ai_turned_on",
    "ai_turned_off",
)
SUBJECT_TYPES_BEFORE = (
    "session",
    "campaign",
    "wiki_proposal_batch",
    "ownership_offer",
    "membership",
    "server_ownership_offer",
    "discussion_thread",
    "discussion_post",
    "lore_entry",
    "campaign_invite",
    "backup_log",
)


def _notification_checks(kinds: tuple[str, ...], subjects: tuple[str, ...]) -> None:
    for name, column, values in (
        ("ck_notifications_kind", "kind", kinds),
        ("ck_notifications_subject_type", "subject_type", subjects),
    ):
        listed = ", ".join(f"'{v}'" for v in values)
        op.execute(f"ALTER TABLE notifications DROP CONSTRAINT IF EXISTS {name}")
        op.execute(
            f"ALTER TABLE notifications ADD CONSTRAINT {name} "
            f"CHECK ({column} IN ({listed}))"
        )


def upgrade() -> None:
    _notification_checks(
        (*KINDS_BEFORE, "server_filling_up"), (*SUBJECT_TYPES_BEFORE, "server_load")
    )


def downgrade() -> None:
    op.execute("DELETE FROM notifications WHERE kind = 'server_filling_up'")
    _notification_checks(KINDS_BEFORE, SUBJECT_TYPES_BEFORE)
