"""when a lore run last showed a sign of life (#416)

The lore pipeline could wedge in `extracting` or `matching` after a worker
died, and the UI hid the re-run button for every in-progress state — so the
run was unreachable from the GM's chair even though the backend would have
accepted a re-trigger. Relaxing that UI rule needs an answer to "how long has
this been going", and nothing on the session could answer it.

`updated_at` cannot: it carries `onupdate=func.now()`, so any unrelated write
to the session — a title edit, an attendance change, the summary being
saved — resets it. A session whose lore run died an hour ago looks freshly
active the moment someone renames it. It is also not exposed in
`SessionResponse`, so the frontend cannot see it regardless.

Named for progress rather than start deliberately. The column is stamped when
a run is queued *and* at each phase transition, so a long but healthy run
keeps proving it is alive instead of ageing into "stuck" and inviting a
duplicate. A start timestamp alone would force the threshold to exceed the
slowest legitimate run, which is exactly the multi-hour window this is meant
to remove.

Nullable with no backfill. NULL means "no run has reported progress since
this column existed", which is honest for every existing row — the callers
treat it as unknown and fall back to leaving the run alone, so an old row
never triggers a spurious retry offer. Inventing a timestamp for runs nothing
observed would be a guess wearing the costume of a measurement.

Revision ID: a8b0c1d2e3f4
Revises: f7a8b0c1d2e3
Create Date: 2026-08-29

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "a8b0c1d2e3f4"
down_revision = "f7a8b0c1d2e3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sessions",
        sa.Column(
            "lore_generation_progress_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("sessions", "lore_generation_progress_at")
