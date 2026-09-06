"""a status for each of the four invisible post-session tasks (#380)

One summary event fans out six tasks (``services/summary_events.py``). Audio
processing and lore-proposal generation each have a status column and a place
in the UI. The campaign-storyline rebuild, the journal entry, the next-session
title suggestions and the party-wide recap email had neither — so if one failed,
or was never enqueued because the broker was down, nothing anywhere said so, and
"it failed" was indistinguishable from "it has not run yet".

One JSONB column rather than four (or eight) scalar ones. These are four
instances of the same shape, they are only ever read together, and adding a
fifth fan-out task should cost a dict key rather than another migration.

``{"<task>": {"status": "queued|running|succeeded|failed|skipped",
              "error": str|null, "at": iso8601}}``

Nullable with no backfill and no server default: NULL means "no record for this
session", which is the honest answer for every session that finished processing
before this column existed. Inventing a status for them would claim knowledge
the database does not have.

Revision ID: 0b1c2d3e4f5a
Revises: fa0b1c2d3e4f
Create Date: 2026-09-05

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "0b1c2d3e4f5a"
down_revision = "fa0b1c2d3e4f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sessions",
        sa.Column("post_session_tasks", postgresql.JSONB(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("sessions", "post_session_tasks")
