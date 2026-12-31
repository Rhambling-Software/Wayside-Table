"""Tell someone who was added to a campaign without an invitation (#1151)

``ck_notifications_kind`` gains ``added_to_campaign``. The values before are the
ones ``a1152b2c3d4e`` left in force.

**Downgrade** deletes the ``added_to_campaign`` rows, which the narrowed CHECK
would refuse.

Revision ID: a1151b2c3d4e
Revises: a1152b2c3d4e
Create Date: 2026-12-31
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a1151b2c3d4e"
down_revision = "a1152b2c3d4e"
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
    "server_filling_up",
)


def _kinds(kinds: tuple[str, ...]) -> None:
    listed = ", ".join(f"'{kind}'" for kind in kinds)
    op.execute(
        "ALTER TABLE notifications DROP CONSTRAINT IF EXISTS ck_notifications_kind"
    )
    op.execute(
        "ALTER TABLE notifications ADD CONSTRAINT ck_notifications_kind "
        f"CHECK (kind IN ({listed}))"
    )


def upgrade() -> None:
    _kinds((*KINDS_BEFORE, "added_to_campaign"))


def downgrade() -> None:
    op.execute("DELETE FROM notifications WHERE kind = 'added_to_campaign'")
    _kinds(KINDS_BEFORE)
