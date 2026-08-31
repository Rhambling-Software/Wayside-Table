"""remember that a GM wrote the storyline by hand (#400)

The campaign storyline body was rebuilt from raw session summaries on every
transcription, every summary edit and every canonical-name pick — for any
session in the campaign, not just the one touched. `storyline.body = new_body`
was unconditional, and there is no history table for storylines, so an hour
spent turning six AI summaries into a readable chronicle was gone the next time
anyone recorded a session, with nothing to diff against and nothing to restore.

The `full_regenerate` flag did not help: both of its branches computed the
identical string, so no code path preserved an existing body at all.

One nullable timestamp, set by the manual-edit endpoint. Its presence means "a
human wrote this", which is the distinction the rebuild never had. The
automatic per-session trigger now leaves such a body alone; the GM's explicit
regenerate still rebuilds and clears the mark, which is what finally gives
`full_regenerate` a meaning.

A timestamp rather than a boolean because it costs the same and answers "when",
which is what a GM asking "why has my storyline stopped updating?" actually
wants to know.

Nullable with no backfill. NULL means "never hand-edited", which is honest for
every existing row: nothing recorded manual edits before this column, and
guessing that an existing body was authored rather than generated would freeze
automatic updates on campaigns that never asked for it.

Revision ID: c1d2e3f4a5b7
Revises: a8b0c1d2e3f4
Create Date: 2026-08-31

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "c1d2e3f4a5b7"
down_revision = "a8b0c1d2e3f4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "campaign_storylines",
        sa.Column("manually_edited_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("campaign_storylines", "manually_edited_at")
