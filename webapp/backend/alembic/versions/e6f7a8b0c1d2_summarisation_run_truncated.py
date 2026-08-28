"""mark a summary the model ran out of budget to finish (#338)

Prose truncated at the provider's output cap is **returned, not raised** — half
a summary a GM can read and correct beats no summary at all, and unlike a
partial JSON object, partial prose is merely short rather than untrustworthy.
That decision is recorded on #338 and stated in
`llm_service._reject_if_truncated`, which raises for structured output and
returns for prose on purpose.

Leniency of that kind is only defensible while the truncation is visible, and it
was not. The single trace was a line in a worker log, so a summary that stopped
mid-sentence looked exactly like one that ended there — and a GM's reasonable
reading of the second is "the model missed the last hour of our session".

One boolean on `summarisation_runs`, NOT NULL DEFAULT false. Additive, and false
is correct for every existing row rather than merely convenient: a run recorded
before this column existed either was not truncated, or was truncated in a way
nothing captured. There is no third state to lose, and nothing is backfilled
because nothing could be — the same call #335 and d5e6f7a8b0c1 made.

Revision ID: e6f7a8b0c1d2
Revises: d5e6f7a8b0c1
Create Date: 2026-08-28

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "e6f7a8b0c1d2"
down_revision = "d5e6f7a8b0c1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "summarisation_runs",
        sa.Column(
            "truncated",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("summarisation_runs", "truncated")
