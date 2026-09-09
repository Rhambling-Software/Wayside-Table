"""record which ASR vocabulary mechanism a run used (#577)

One additive text column on ``summarisation_runs``. The bundled WhisperX server
takes the campaign's proper nouns two ways — Whisper's ``initial_prompt`` and
faster-whisper's ``hotwords`` — and they are alternatives rather than layers,
sharing the same slot in the prompt. Which one a deployment uses is now an
operator switch (``QB_ASR_VOCABULARY_STYLE``), and the point of a switch is a
comparison. A comparison nobody can attribute afterwards is an anecdote, so the
style is written onto the run that used it.

Text, not ``sa.Enum`` — for the house reason (CLAUDE.md: never
``op.create_table`` with ``sa.Enum`` under SQLAlchemy 2.x) and for a second one
that outlives it: the set of styles belongs to the provider layer and is
expected to gain members, so a database-level enum would make every new one a
migration for a value nothing joins on.

No CHECK either, for the same reason. The column is read by a human comparing
runs, not branched on.

Nullable with no default and not backfilled. NULL is honest for an existing row
— nothing recorded a style on it — and it stays honest for a re-summarisation,
which reads a transcript somebody else's ASR produced. ``'none'`` is the
different, stronger claim that a run transcribed with no vocabulary bias at all.
The same call ``3e4f5a6b7c8d`` and #335 made.

Raw SQL rather than ``op.add_column``, for the house reason: DDL in this project
is written as the statement it actually is.

Revision ID: 4f5a6b7c8d9e
Revises: 3e4f5a6b7c8d
Create Date: 2026-09-09

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "4f5a6b7c8d9e"
down_revision = "3e4f5a6b7c8d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE summarisation_runs ADD COLUMN vocabulary_style TEXT")


def downgrade() -> None:
    op.execute(
        "ALTER TABLE summarisation_runs DROP COLUMN IF EXISTS vocabulary_style"
    )
