"""record the provider gaps a summary was written under (#358)

``schema_degraded`` landed in f7a8b0c1d2e3 with a deliberately partial
criterion: it was set only when the tolerant parser had to repair the
extractor's output. That is the *symptom*. A provider that declares it cannot
enforce a schema is a fact known before the first token is generated, and the
runs where an unenforced schema produced plausible-but-wrong JSON — the ones
worth doubting most — never tripped the repair path and so were recorded as
clean. It is now set up front from the declared capability as well.

``capability_gaps`` is the wider record: everything the configured ASR and LLM
providers could not do at the moment this run was made — no word timestamps, a
window that forced the transcript into several passes, a provider guessed from
its URL. Stored rather than re-derived, for the same reason `speaker_legend` is
stored on this table: the answer changes the moment an operator changes a
setting, and a summary read next season should be explained by the
configuration that actually wrote it.

Additive and nullable, with no backfill. NULL reads as "not recorded", which is
honest for every run made before this column existed — nothing observed those
configurations, and re-deriving them from today's settings would produce
provenance that looks authoritative and is fiction. The same call d5e6f7a8b0c1
and f7a8b0c1d2e3 made. An empty list, by contrast, is a real claim: this run's
configuration had no gaps.

Revision ID: a5b6c7d8e9fa
Revises: f4a5b6c7d8ea
Create Date: 2026-09-04

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "a5b6c7d8e9fa"
down_revision = "f4a5b6c7d8ea"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "summarisation_runs",
        sa.Column("capability_gaps", postgresql.JSONB(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("summarisation_runs", "capability_gaps")
