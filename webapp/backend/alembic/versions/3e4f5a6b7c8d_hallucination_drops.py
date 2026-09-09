"""record what the hallucination filter removed from a run (#569)

One additive JSONB column on ``summarisation_runs``. Whisper writes text for
near-silent audio — caption credits, bare "Thank you.", lone dots, terms echoed
back out of the vocabulary prompt — and a deterministic filter now drops those
before the transcript is merged. The count of what it removed is provenance in
exactly the sense the rest of this table is: a GM reading a summary should be
able to see that 143 lines were taken out of the transcript behind it, and
nobody can tell an over-eager rule from a quiet session without the per-rule
split.

A dict rather than a column per rule, because the rule set is the part expected
to move: five rules today, and a column each would make every future rule a
migration for a number nothing joins on.

Nullable with no default and not backfilled. NULL is honest for an existing row:
no filter ran on that run, so the column says "not recorded" rather than
asserting the ``{}`` that means "ran and found nothing" — the same call
``f7a8b0c1d2e3`` and #335 made.

Raw SQL rather than ``op.add_column``, for the house reason (CLAUDE.md): DDL in
this project is written as the statement it actually is.

Revision ID: 3e4f5a6b7c8d
Revises: 2d3e4f5a6b7c
Create Date: 2026-09-09

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "3e4f5a6b7c8d"
down_revision = "2d3e4f5a6b7c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE summarisation_runs ADD COLUMN hallucination_drops JSONB")


def downgrade() -> None:
    op.execute(
        "ALTER TABLE summarisation_runs DROP COLUMN IF EXISTS hallucination_drops"
    )
