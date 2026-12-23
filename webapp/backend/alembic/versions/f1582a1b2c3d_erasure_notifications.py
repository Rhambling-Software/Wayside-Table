"""Tell whoever asked for an erasure how it ended (#1582).

* ``ck_notifications_kind`` gains ``erasure_finished`` and
  ``erasure_incomplete``. ``KINDS_BEFORE`` is what ``f1602a1b2c3d``, the last
  widen of this CHECK on the chain, left in force. Their subject is a
  ``membership``, which was already allowed.

**Downgrade** deletes the rows of both kinds, which the narrowed CHECK would
refuse, and narrows it. The audit log keeps every erasure.

Revision ID: f1582a1b2c3d
Revises: f1634a1b2c3d
Create Date: 2026-12-23

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "f1582a1b2c3d"
down_revision = "f1634a1b2c3d"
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
)
ERASURE_KINDS = ("erasure_finished", "erasure_incomplete")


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
    _kind_check((*KINDS_BEFORE, *ERASURE_KINDS))


def downgrade() -> None:
    op.execute(
        "DELETE FROM notifications "
        "WHERE kind IN ('erasure_finished', 'erasure_incomplete')"
    )
    _kind_check(KINDS_BEFORE)
