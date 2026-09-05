"""per-word timings on each transcript segment (#352)

The bundled transcription server used to return a time per sentence. #352 gives
it forced alignment, so it now returns one per word — and #350's contract had
already normalised every provider onto words, waiting for them to become real.
This is where they land.

Additive and nullable, which is the whole of the upgrade story. Existing rows
keep the segment-level times they were written with and read back as ``NULL``,
meaning "this run recorded no words" rather than "this utterance had none".
Nothing is backfilled: the words were never measured for those sessions and
inventing them here would write an estimate into a column whose entire purpose
is to distinguish measured timings from estimated ones. A GM who wants word
timings on an old session reprocesses it against the new server.

JSONB rather than a `transcript_segment_words` table. A session is 1,500-2,500
segments and 25,000-30,000 words; a row per word would multiply the largest
table in the schema by fifteen for data that is only ever read as "all the words
of this segment, in order" and never joined, filtered or aggregated. The list is
opaque to SQL by design — the readers are `anchor_highlights` and the future
citation paths, both of which take the whole segment.

The shape is `[{"word": str, "start": float, "end": float, "interpolated":
bool}]`, identical across providers. `interpolated` is the load-bearing key: it
marks a word whose span was filled in rather than measured, so a reader can
always tell a citation it can trust to the second from one it cannot.

Revision ID: c7d8e9fa0b1c
Revises: b6c7d8e9fa0b
Create Date: 2026-09-04

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

# revision identifiers, used by Alembic.
revision = "c7d8e9fa0b1c"
down_revision = "b6c7d8e9fa0b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "transcript_segments",
        sa.Column("words", JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("transcript_segments", "words")
