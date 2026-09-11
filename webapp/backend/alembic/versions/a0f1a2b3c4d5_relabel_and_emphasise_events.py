"""A GM relabels an event, or marks it essential, before the summary is recomposed (#607)

#424 gave a GM two corrections — strike an event, or rewrite its text — applied to
a copy of a run's beats and composed again. Two errors that neither fixes:

* **The label is wrong.** The extractor calls a rules explanation a ``reveal``,
  so it competes for the summary as if it were story; or it files a real
  decision as ``table_admin`` (#596, #603), which folds it in the event log and
  keeps it out of the prose for good. The text is fine, so rewriting it is the
  wrong tool. The GM now relabels it: story to table note, or back, with the
  story kind they choose.
* **The event is left out.** Above the compose cap the summary is written from a
  time-stratified sample (#589, #603), and a model can still drop an event it was
  given (#423). An event the GM knows the story turns on can now be marked
  essential: it is composed *on top of* the cap, never in place of a sampled
  slot, and the compose prompt says marked events must appear.

``session_beats``:

* ``gm_original_kind`` TEXT NULL — the model's kind, kept on a relabelled copy
  the way ``gm_original_summary`` keeps its wording, so the model's label and
  the GM's sit on one row (labelled data for #586 as much as a marker for the
  page). NULL when the kind is the model's own, including a beat relabelled
  back to what the model said. Unconstrained, like ``kind`` itself: the kinds
  belong to ``beat_service.BEAT_TYPES``, which is expected to gain members, and
  a CHECK here would make each one a migration.
* ``gm_emphasised`` BOOLEAN NOT NULL DEFAULT false — the GM said the summary
  must include this event. NOT NULL because it is a yes/no with no third
  meaning; on PostgreSQL 11+ adding it with a constant default is a catalogue
  change, not a rewrite of the table.

Neither is backfilled: false and NULL are true of every existing row, since no
beat was relabelled or emphasised before this existed. Like ``gm_action``, both
are only ever set on a *recomposed* run's copy; the run the model produced is
never edited.

Raw SQL rather than ``op.add_column``, for the house reason (CLAUDE.md): DDL in
this project is written as the statement it actually is.

Revision ID: a0f1a2b3c4d5
Revises: 9e0f1a2b3c4d
Create Date: 2026-09-11

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "a0f1a2b3c4d5"
down_revision = "9e0f1a2b3c4d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE session_beats ADD COLUMN gm_original_kind TEXT")
    op.execute(
        "ALTER TABLE session_beats ADD COLUMN gm_emphasised BOOLEAN NOT NULL "
        "DEFAULT false"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE session_beats DROP COLUMN IF EXISTS gm_emphasised")
    op.execute("ALTER TABLE session_beats DROP COLUMN IF EXISTS gm_original_kind")
