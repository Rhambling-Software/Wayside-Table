"""Drop History's retired keep-pin, ``generation_results.pinned`` (lane 6, #732, P12)

D39 retired History's keep-pin: a run is kept by being in a prep sheet, For
later, or a sheet's plan, and anything else clears 30 days after it was made
(or taken out of a sheet). ``f6a8b0c2d4e5`` (P4) moved every pinned run that
had finished into a sheet and cleared its pin. What it left pinned are the runs
that never finished, which have nothing in them to keep.

The owner's answer to P12: those stay ordinary, unkept runs and clear like any
other, 30 days after they were made. Nothing in the app reads or writes the
column any more (the History panel that set it is gone, and so is its
``…/pin`` and ``…/unpin``), so it goes, and with it the sweep's exemption.
A run it held that is already past 30 days goes at the next daily sweep.

**Downgrade** puts the column back as ``NOT NULL DEFAULT false``: every run
unpinned, which is how this upgrade leaves them. ``f6a8b0c2d4e5``'s own
downgrade then re-pins every run a live item keeps, so the old sweep can't
take a kept one. The pins on runs that never finished are not restored; they
kept nothing.

Revision ID: d6f8b0c2e4a7
Revises: a7b9c1d3e5f6
Create Date: 2026-09-26

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "d6f8b0c2e4a7"
down_revision = "a7b9c1d3e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE generation_results DROP COLUMN IF EXISTS pinned")


def downgrade() -> None:
    op.execute(
        "ALTER TABLE generation_results "
        "ADD COLUMN IF NOT EXISTS pinned BOOLEAN NOT NULL DEFAULT false"
    )
