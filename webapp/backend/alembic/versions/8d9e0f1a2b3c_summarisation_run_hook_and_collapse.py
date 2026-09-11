"""An empty closing hook, and exact duplicate beats, recorded per run (#595, #588)

Two additive columns on ``summarisation_runs``, one migration because both land
in the same change to the summariser.

``hook_dropped`` BOOLEAN NOT NULL DEFAULT false. Every summary prompt asked for
"a short 'What's next?' hook", and Gemma 4 26B printed the quoted phrase as a
heading and stopped: both reruns of one session ended on a bare ``What's next?``
with nothing after it. The prompts now ask for what that paragraph must say, and
a guard strips an empty heading that gets through anyway. The column says the
guard fired, which is the only way to tell across runs whether the reworded
prompt holds for a given model. NOT NULL with a false default, like
``truncated`` (``e6f7a8b0c1d2``): false is literally true of every existing row
— nothing was removed from any of them — and a NULL "unknown" state would give a
reader a third value to handle for no question anyone asks.

``beats_collapsed`` INTEGER, nullable, no default. How many beats deduplication
removed across a run's extraction passes — the existing same-event rule plus the
new exact-duplicate one, which a real run needed for three word-for-word pairs
(Clio at 00:04:56, the GM at 00:34:29, Viq at 00:47:09) that the older rule let
through. NULL is "not measured": every existing row, and every run that never
extracted beats. ``0`` is the stronger claim that dedupe ran and removed
nothing. The convention ``3e4f5a6b7c8d`` set for ``hallucination_drops`` and
``7c8d9e0f1a2b`` followed for ``windows_failed``.

Neither is backfilled: the beats and summaries of past runs are stored, but
re-deriving either figure from them now would be a measurement made by today's
code presented as one the run made.

Raw SQL rather than ``op.add_column``, for the house reason (CLAUDE.md): DDL in
this project is written as the statement it actually is.

Revision ID: 8d9e0f1a2b3c
Revises: 7c8d9e0f1a2b
Create Date: 2026-09-10

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "8d9e0f1a2b3c"
down_revision = "7c8d9e0f1a2b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE summarisation_runs "
        "ADD COLUMN hook_dropped BOOLEAN NOT NULL DEFAULT false"
    )
    op.execute("ALTER TABLE summarisation_runs ADD COLUMN beats_collapsed INTEGER")


def downgrade() -> None:
    op.execute("ALTER TABLE summarisation_runs DROP COLUMN IF EXISTS beats_collapsed")
    op.execute("ALTER TABLE summarisation_runs DROP COLUMN IF EXISTS hook_dropped")
