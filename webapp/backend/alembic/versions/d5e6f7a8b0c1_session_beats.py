"""persist the verified events behind a summary (#332, #333, #329)

Beats were computed inside `process_audio` and discarded as soon as the prose
was written, so the summary was the only artifact of a run. Three separate
acceptance criteria depended on them outliving the task — beats persisted
(#332), validation results recorded per session (#333), and the speaker legend
stored alongside the transcript (#329) — and none could be met without a table.

Two tables, because a session can be summarised more than once and #423 showed
two runs over the same audio genuinely differ:

* `summarisation_runs` — one per summarisation, carrying what the run was given
  (the resolved speaker legend, the model) as well as what it produced (counts,
  extraction passes). The legend is stored as it was *used*, not recomputed
  later, because a member's active character can change (#330) and re-deriving
  it would describe an old session with names nobody used at the time.
* `session_beats` — one per extracted event, with the validator's verdict in
  `problems`. Empty means it passed. A beat that failed validation is flagged
  rather than dropped (#333); storing why is what makes that flag visible to
  someone who is not reading a worker log.

Purely additive. No existing column changes, nothing is backfilled — beats for
past sessions were never captured and cannot be reconstructed, and a plausible
re-derivation would produce rows that look authoritative and are not. The same
call #335 made for transcript segments, for the same reason.

Revision ID: d5e6f7a8b0c1
Revises: c4d5e6f7a8b0
Create Date: 2026-08-28

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "d5e6f7a8b0c1"
down_revision = "c4d5e6f7a8b0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "summarisation_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("speaker_legend", postgresql.JSONB(), nullable=True),
        sa.Column(
            "beats_extracted", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column("beats_valid", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "extraction_passes", sa.Integer(), nullable=False, server_default="1"
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            # clock_timestamp(), not now(): now() is transaction-start time, so
            # two runs written in one transaction would tie and "newest first"
            # would stop meaning anything.
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["session_id"], ["sessions.id"], ondelete="CASCADE"),
    )
    op.create_index(
        "ix_summarisation_runs_session",
        "summarisation_runs",
        ["session_id", "created_at"],
    )

    op.create_table(
        "session_beats",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("t_start", sa.Float(), nullable=False),
        sa.Column("t_end", sa.Float(), nullable=False),
        sa.Column(
            "actors",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column(
            "evidence_seconds",
            postgresql.ARRAY(sa.Integer()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column(
            "narrated", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "problems",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["run_id"], ["summarisation_runs.id"], ondelete="CASCADE"
        ),
    )
    op.create_index("ix_session_beats_run", "session_beats", ["run_id", "t_start"])
    # "Every beat that failed validation" is the accuracy-over-time query #333
    # asks for. Partial, because the rows that passed are the overwhelming
    # majority and are never what this index is for.
    op.create_index(
        "ix_session_beats_problems",
        "session_beats",
        ["run_id"],
        postgresql_where=sa.text("array_length(problems, 1) > 0"),
    )


def downgrade() -> None:
    op.drop_index("ix_session_beats_problems", table_name="session_beats")
    op.drop_index("ix_session_beats_run", table_name="session_beats")
    op.drop_table("session_beats")
    op.drop_index("ix_summarisation_runs_session", table_name="summarisation_runs")
    op.drop_table("summarisation_runs")
