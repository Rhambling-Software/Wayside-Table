"""Tell administrators when a scheduled backup fails (#1602).

* ``ck_notifications_kind`` gains ``backup_failed`` and
  ``ck_notifications_subject_type`` gains ``backup_log``. ``KINDS_BEFORE`` is
  ``e1541a1b2c3d``'s list and ``SUBJECT_TYPES_BEFORE`` is ``a125c0b1e5e1``'s,
  each the last widen of its CHECK on the chain.

**Downgrade** deletes the ``backup_failed`` rows, which the narrowed CHECKs
would refuse, and narrows both. The backups' own log keeps every failure.

Revision ID: f1602a1b2c3d
Revises: f1553a1b2c3d
Create Date: 2026-12-23

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "f1602a1b2c3d"
down_revision = "f1553a1b2c3d"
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
        (*KINDS_BEFORE, "backup_failed"), (*SUBJECT_TYPES_BEFORE, "backup_log")
    )


def downgrade() -> None:
    op.execute("DELETE FROM notifications WHERE kind = 'backup_failed'")
    _notification_checks(KINDS_BEFORE, SUBJECT_TYPES_BEFORE)
