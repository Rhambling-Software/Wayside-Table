"""A GM's corrections to the events behind a summary, and the job that recomposes it (#424)

Some errors are true to the transcript, so no model and no detector can catch
them. The case that motivated this: the GM misspoke — "You're in Ironroot Hold",
meaning "you were" — the event verified against the transcript because it *was*
said, and every summary since has put the party in Ironroot Hold. The only party
who can fix that is the GM, so the GM can now strike an event or rewrite its
text and have the summary composed again from the corrected list.

**Runs stay append-only.** A correction never edits the run the model produced.
Regenerating writes a *new* run: a copy of the source run's beats with the
corrections applied, composed by the same compose step as process_audio, with no
re-extraction and no transcription. The source run stays exactly as the model
left it, which is what makes the pair useful later: model output on one side, the
GM's verdict on the other.

``session_beats``:

* ``gm_action`` TEXT, NULL or one of ``struck`` / ``rewritten``, with a CHECK.
  TEXT + CHECK rather than a PostgreSQL enum, for the reason ``generation_results``
  gave (``f0a1b2c3d4e5``): adding a value to an enum is a non-transactional
  migration of its own.
* ``gm_original_summary`` TEXT. The model's wording, kept on every corrected
  beat — the rewritten one, so the GM can see what they replaced, and the struck
  one too, so the pair is complete. Together with ``problems`` (which a rewrite
  keeps, even though a GM-vouched beat is narrated) this is labelled false-event
  data for the eval work in #586.

``summarisation_runs``:

* ``recomposed_from_run_id`` UUID, FK to ``summarisation_runs`` ON DELETE SET
  NULL — which run the corrections were applied to. SET NULL rather than CASCADE
  because a run is only ever deleted with its session, and a dangling provenance
  pointer is not a reason to lose the run that has it.
* ``corrected_by_id`` UUID, FK to ``users`` ON DELETE SET NULL — the GM who
  asked, surviving their account's deletion as "someone" rather than taking the
  run with it.
* ``previous_summary`` TEXT — the summary this run replaced on the session,
  whoever wrote it. The #401 lesson: nothing a GM wrote disappears without a way
  back, and a regenerate replaces hand edits too.

``sessions`` — the job's status, following the lore run's shape (#416):

* ``summary_recompose_status`` TEXT, NULL or ``pending`` / ``done`` / ``failed``,
  with a CHECK. NULL means "never asked".
* ``summary_recompose_error`` TEXT — shown, not swallowed.
* ``summary_recompose_requested_at`` TIMESTAMPTZ — when the job was queued; what
  the staleness rule reads, and the token that tells a superseded worker its
  result is no longer wanted.
* ``summary_recompose_run_id`` UUID — the run the last successful job wrote.
  **Deliberately not a foreign key.** ``summarisation_runs.session_id`` already
  points at ``sessions``, and a key back the other way makes the two tables a
  cycle, which ``metadata.create_all`` (the test schema) can only build with
  deferred ALTERs and a warning. Runs are deleted only with their session, so the
  value cannot dangle in practice, and it is informational: nothing joins on it.

All nullable, none backfilled. NULL is true of every existing row: no run was
recomposed, no beat was corrected, no job was ever asked for.

Raw SQL rather than ``op.add_column``, for the house reason (CLAUDE.md): DDL in
this project is written as the statement it actually is.

Revision ID: 9e0f1a2b3c4d
Revises: 8d9e0f1a2b3c
Create Date: 2026-09-11

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "9e0f1a2b3c4d"
down_revision = "8d9e0f1a2b3c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── The corrected beats ──────────────────────────────────────────────────
    op.execute("ALTER TABLE session_beats ADD COLUMN gm_action TEXT")
    op.execute(
        "ALTER TABLE session_beats ADD CONSTRAINT ck_session_beats_gm_action "
        "CHECK (gm_action IN ('struck', 'rewritten'))"
    )
    op.execute("ALTER TABLE session_beats ADD COLUMN gm_original_summary TEXT")

    # ── Where a recomposed run came from ─────────────────────────────────────
    op.execute(
        "ALTER TABLE summarisation_runs ADD COLUMN recomposed_from_run_id UUID "
        "REFERENCES summarisation_runs(id) ON DELETE SET NULL"
    )
    op.execute(
        "ALTER TABLE summarisation_runs ADD COLUMN corrected_by_id UUID "
        "REFERENCES users(id) ON DELETE SET NULL"
    )
    op.execute("ALTER TABLE summarisation_runs ADD COLUMN previous_summary TEXT")

    # ── The recompose job's status, on the session ───────────────────────────
    op.execute("ALTER TABLE sessions ADD COLUMN summary_recompose_status TEXT")
    op.execute(
        "ALTER TABLE sessions ADD CONSTRAINT ck_sessions_summary_recompose_status "
        "CHECK (summary_recompose_status IN ('pending', 'done', 'failed'))"
    )
    op.execute("ALTER TABLE sessions ADD COLUMN summary_recompose_error TEXT")
    op.execute(
        "ALTER TABLE sessions ADD COLUMN summary_recompose_requested_at TIMESTAMPTZ"
    )
    op.execute("ALTER TABLE sessions ADD COLUMN summary_recompose_run_id UUID")


def downgrade() -> None:
    op.execute("ALTER TABLE sessions DROP COLUMN IF EXISTS summary_recompose_run_id")
    op.execute(
        "ALTER TABLE sessions DROP COLUMN IF EXISTS summary_recompose_requested_at"
    )
    op.execute("ALTER TABLE sessions DROP COLUMN IF EXISTS summary_recompose_error")
    op.execute(
        "ALTER TABLE sessions DROP CONSTRAINT IF EXISTS "
        "ck_sessions_summary_recompose_status"
    )
    op.execute("ALTER TABLE sessions DROP COLUMN IF EXISTS summary_recompose_status")
    op.execute("ALTER TABLE summarisation_runs DROP COLUMN IF EXISTS previous_summary")
    op.execute("ALTER TABLE summarisation_runs DROP COLUMN IF EXISTS corrected_by_id")
    op.execute(
        "ALTER TABLE summarisation_runs DROP COLUMN IF EXISTS recomposed_from_run_id"
    )
    op.execute("ALTER TABLE session_beats DROP COLUMN IF EXISTS gm_original_summary")
    op.execute(
        "ALTER TABLE session_beats DROP CONSTRAINT IF EXISTS ck_session_beats_gm_action"
    )
    op.execute("ALTER TABLE session_beats DROP COLUMN IF EXISTS gm_action")
