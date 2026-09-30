"""shelf_reveals.kind: a handout's reveal, or a stat block's (lane 11 PR 12, #737)

Show the table (D206) shows a creature's block at the table while a session
is played, as a live reveal of its page. That reveal must open nothing else
on the page — a handout's reveal makes its page readable (#916), and a
GM-only NPC's page must stay the GMs'. What a reveal *is* was not stored:
``piece_label`` is the GM's own words, and a handout piece may be called
anything. ``kind`` says it: ``handout`` (every row until now, and every
shelf card's) or ``stat_block``.

Revision ID: 11d4e5f6a7b8
Revises: 11c3d4e5f6a7
Create Date: 2026-09-30

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "11d4e5f6a7b8"
down_revision = "11c3d4e5f6a7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE shelf_reveals ADD COLUMN kind TEXT NOT NULL DEFAULT 'handout' "
        "CONSTRAINT ck_shelf_reveals_kind CHECK (kind IN ('handout', 'stat_block'))"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE shelf_reveals DROP COLUMN kind")
