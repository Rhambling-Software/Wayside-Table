"""Nudge the people who have not answered "Are you in?" (#1158, D302, D303).

Three columns, all additive:

* ``campaigns.rsvp_nudge_minutes``: how long before a confirmed session the
  automatic nudge goes (D303). NULL turns it off. Every campaign that exists
  gets 2880 (48 hours), as every new one does, through the column default.
* ``sessions.rsvp_nudged_at``: when a nudge last went to the table, by the
  GM's button (D302) or by the automatic one. It is the 12-hour limit's
  clock, shared by both.
* ``sessions.rsvp_auto_nudged_for``: the ``confirmed_time`` the automatic
  nudge went out for. It is the once-only marker; a session moved to a new
  time differs from it and is nudged again for that time.

**Downgrade** drops the three columns: the nudge setting and the markers are
lost, and nothing else refers to them.

Revision ID: e1158a1b2c3d
Revises: e5f6a7b8c9d1
Create Date: 2026-10-13

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "e1158a1b2c3d"
down_revision = "e5f6a7b8c9d1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE campaigns ADD COLUMN rsvp_nudge_minutes INTEGER DEFAULT 2880"
    )
    op.execute(
        "ALTER TABLE campaigns ADD CONSTRAINT ck_campaigns_rsvp_nudge_minutes "
        "CHECK (rsvp_nudge_minutes IS NULL OR rsvp_nudge_minutes > 0)"
    )
    op.execute("ALTER TABLE sessions ADD COLUMN rsvp_nudged_at TIMESTAMPTZ")
    op.execute("ALTER TABLE sessions ADD COLUMN rsvp_auto_nudged_for TIMESTAMPTZ")


def downgrade() -> None:
    op.execute("ALTER TABLE sessions DROP COLUMN rsvp_auto_nudged_for")
    op.execute("ALTER TABLE sessions DROP COLUMN rsvp_nudged_at")
    op.execute("ALTER TABLE campaigns DROP CONSTRAINT ck_campaigns_rsvp_nudge_minutes")
    op.execute("ALTER TABLE campaigns DROP COLUMN rsvp_nudge_minutes")
