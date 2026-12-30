"""Each campaign says whether it uses AI (#1857)

* ``campaigns.ai_enabled``: on for every campaign there is, so nothing changes
  for them. Off for each one made from now on.
* ``ck_notifications_kind`` gains the two kinds that tell a campaign's members.
  The kinds before are the ones ``a1396b2c3d4e`` left in force.

**Downgrade** deletes the rows of the new kinds, narrows the CHECK, and drops
the column. The older version then uses AI in every campaign.

Revision ID: a1857b2c3d4e
Revises: a1150b2c3d4e
Create Date: 2026-12-30
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a1857b2c3d4e"
down_revision = "a1150b2c3d4e"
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
)
NEW_KINDS = ("ai_turned_on", "ai_turned_off")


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
        "ALTER TABLE campaigns ADD COLUMN ai_enabled boolean NOT NULL DEFAULT true"
    )
    op.execute("ALTER TABLE campaigns ALTER COLUMN ai_enabled SET DEFAULT false")
    _kind_check((*KINDS_BEFORE, *NEW_KINDS))


def downgrade() -> None:
    op.execute(f"DELETE FROM notifications WHERE kind IN ({_listed(NEW_KINDS)})")
    _kind_check(KINDS_BEFORE)
    op.execute("ALTER TABLE campaigns DROP COLUMN ai_enabled")
