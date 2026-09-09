"""Which extraction windows the summariser never answered for (#572)

One additive JSONB column on ``summarisation_runs``.

Beat extraction reads a session in consecutive windows. A window whose every
call failed was logged and skipped — one warning per pass, ending in the
provider's own message, which on the session that motivated #572 was the empty
string: ``Beat extraction failed for window 4/5 (pass 1): `` and nothing more.
Window 4 of 5 was the payoff of that session, it failed on every pass, and the
composed summary covered none of it with nothing anywhere to say so.

``windows_failed`` is the record of that: a list of window indices, not a count,
because "which part of my session is missing" is the question, and not time
ranges, because the index is what the logs and the extraction loop name. The
range the GM is told about is resolved from the window itself where the summary
is written, and appended to the summary as a plain sentence — this column is for
the run history.

Nullable, no default, not backfilled. NULL is "not measured" for every existing
row, and for any run whose summary was written as prose rather than from beats —
that path reads the whole transcript in one piece and has no windows to lose;
``[]`` is the stronger claim that every window was read. The
same convention ``3e4f5a6b7c8d`` set for ``hallucination_drops`` and
``6b7c8d9e0f1a`` for ``name_snaps``.

Raw SQL rather than ``op.add_column``, for the house reason (CLAUDE.md): DDL in
this project is written as the statement it actually is.

Revision ID: 7c8d9e0f1a2b
Revises: 6b7c8d9e0f1a
Create Date: 2026-09-09

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "7c8d9e0f1a2b"
down_revision = "6b7c8d9e0f1a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE summarisation_runs ADD COLUMN windows_failed JSONB")


def downgrade() -> None:
    op.execute("ALTER TABLE summarisation_runs DROP COLUMN IF EXISTS windows_failed")
