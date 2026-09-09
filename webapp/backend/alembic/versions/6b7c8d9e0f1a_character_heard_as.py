"""GM-listed misspellings of a character's name, and what they corrected (#579)

Two additive JSONB columns, on either side of one step in the pipeline.

``campaign_characters.heard_as`` is the input: what a GM says the transcriber
writes when the table says this character's name. On the session that motivated
#579, "Viq" came back as Vic/Vick/Nick in all 22 mentions — with the campaign
vocabulary sent to Whisper as an initial prompt *and* as hotwords, which #577
measured no difference between. A decoder cannot be argued out of a common
English word the audio genuinely matches, so the correction is stated by a
person and applied deterministically afterwards.

NOT NULL DEFAULT ``'[]'`` rather than nullable, because "this character has no
listed misspellings" is the normal state and there is nothing a NULL would mean
that the empty list does not. PostgreSQL 11+ adds a defaulted column without
rewriting the table, so this is cheap on a large campaign_characters.

``summarisation_runs.name_snaps`` is the output: ``{canonical name: count}``,
what the snap actually changed on this run. Nullable, no default, not
backfilled — NULL is "not measured" for every existing row and for any run that
did not transcribe, and ``{}`` is the stronger claim that the step ran and found
nothing to fix. The same convention ``3e4f5a6b7c8d`` set for
``hallucination_drops``.

A dict rather than a column, and keyed by name rather than by alias: the set of
names belongs to the campaign, so a column per name is not a thing that can
exist, and the question a reader has is "how wrong was this session about Viq"
rather than "which spelling was it wrong in".

Raw SQL rather than ``op.add_column``, for the house reason (CLAUDE.md): DDL in
this project is written as the statement it actually is.

Revision ID: 6b7c8d9e0f1a
Revises: 4f5a6b7c8d9e
Create Date: 2026-09-09

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "6b7c8d9e0f1a"
down_revision = "4f5a6b7c8d9e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE campaign_characters "
        "ADD COLUMN heard_as JSONB NOT NULL DEFAULT '[]'::jsonb"
    )
    op.execute("ALTER TABLE summarisation_runs ADD COLUMN name_snaps JSONB")


def downgrade() -> None:
    op.execute("ALTER TABLE campaign_characters DROP COLUMN IF EXISTS heard_as")
    op.execute("ALTER TABLE summarisation_runs DROP COLUMN IF EXISTS name_snaps")
