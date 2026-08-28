"""record what a summarisation run actually did (#332, #333, #334)

Three flags that were computed on every run, carried on ``SummarisationRecord``,
and then dropped on the floor. Each was found by verifying an issue's acceptance
criteria against the code rather than by a test.

* ``used_beats`` — False when the run fell back to prose. Its own field docstring
  says the fallback "is itself worth recording" because it means chronology and
  attribution were *trusted* rather than checked. Nothing recorded it, so "how
  many sessions actually got the verified path" — the question that says whether
  this milestone is working at all — could not be answered.
* ``unsupported_sentences`` — the critic pass's count of composed sentences it
  could not ground in a verified beat or speaker. #334's commit message claims
  this "lands on SummarisationRecord, so it can be tracked like the other run
  metrics rather than only appearing in logs". It landed on the dataclass and
  went no further; there was no column and no write.
* ``schema_degraded`` — the extractor's JSON needed structural repair, meaning
  the ``json_schema`` grammar was **not** enforced by the endpoint and the beats
  came from the tolerant parser instead. #332 asks for exactly this
  ("providers without schema enforcement ... are flagged as degraded") and it
  had never been built. #281 is why it matters: a documented llama.cpp request
  shape was silently ignored by real servers, so every constrained-decoding call
  in production was doing nothing, with green unit tests throughout.

All three additive, NOT NULL with a default, and not backfilled. False and 0 are
honest for existing rows: nothing observed those runs, so the column says "not
recorded" rather than asserting a value nobody measured. Same call as
d5e6f7a8b0c1 and #335.

Revision ID: f7a8b0c1d2e3
Revises: e6f7a8b0c1d2
Create Date: 2026-08-28

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "f7a8b0c1d2e3"
down_revision = "e6f7a8b0c1d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "summarisation_runs",
        sa.Column(
            "used_beats", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
    )
    op.add_column(
        "summarisation_runs",
        sa.Column(
            "unsupported_sentences",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "summarisation_runs",
        sa.Column(
            "schema_degraded",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    # Per-beat, not per-run: what the validator corrected so a beat could be
    # trusted. Distinct from `problems`, which says why one could not be — a
    # repaired beat passed. The commonest entry is a time range re-anchored onto
    # the beat's own verified citations, which used to happen silently and, for
    # the range clamp, could not even be reported because the check that would
    # have reported it compared against the value the clamp had already written.
    op.add_column(
        "session_beats",
        sa.Column(
            "repairs",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default="{}",
        ),
    )


def downgrade() -> None:
    op.drop_column("session_beats", "repairs")
    op.drop_column("summarisation_runs", "schema_degraded")
    op.drop_column("summarisation_runs", "unsupported_sentences")
    op.drop_column("summarisation_runs", "used_beats")
