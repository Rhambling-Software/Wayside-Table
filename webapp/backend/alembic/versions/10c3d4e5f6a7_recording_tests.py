"""Test the bot: one row per run of the full-pipeline check (D124, #824, lane 10)

* **``recording_tests``** — ``id``, ``campaign_id`` (CASCADE), ``started_by``
  (SET NULL), ``keep``, ``seconds``, ``status`` (``recording`` |
  ``handing_over`` | ``transcribing`` | ``summarising`` | ``done`` | ``failed``
  | ``stopped``), ``failed_stage``, ``error`` (the plain sentence), ``stages``
  and ``heard`` (JSONB), ``voice_channel``, ``transcript``, ``summary``,
  ``audio_deleted_at``, ``created_at`` and ``finished_at``. See
  ``app.models.recording_test``.

No data moves: the table starts empty. A test is not a session, so nothing
about ``sessions`` changes.

**Downgrade** drops the table, and with it any kept test runs — the older
schema has nowhere to keep them. Their audio is already gone (D150: always
deleted once transcribed).

Revision ID: 10c3d4e5f6a7
Revises: c4e6a8b0d2f1
Create Date: 2026-09-26

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "10c3d4e5f6a7"
down_revision = "c4e6a8b0d2f1"
branch_labels = None
depends_on = None


#: ``app.models.recording_test.RECORDING_TEST_STATUSES`` (a test holds them equal).
STATUSES_SQL = (
    "'recording', 'handing_over', 'transcribing', 'summarising', "
    "'done', 'failed', 'stopped'"
)
#: ``app.models.recording_test.RECORDING_TEST_STAGES``.
STAGES_SQL = "'recording', 'handing_over', 'transcribing', 'summarising'"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS recording_tests (
            id                UUID PRIMARY KEY,
            campaign_id       UUID NOT NULL
                              REFERENCES campaigns (id) ON DELETE CASCADE,
            started_by        UUID REFERENCES users (id) ON DELETE SET NULL,
            keep              BOOLEAN NOT NULL DEFAULT false,
            seconds           INTEGER NOT NULL DEFAULT 30,
            status            TEXT NOT NULL DEFAULT 'recording',
            failed_stage      TEXT,
            error             TEXT,
            stages            JSONB NOT NULL DEFAULT '{{}}'::jsonb,
            heard             JSONB,
            voice_channel     TEXT,
            transcript        TEXT,
            summary           TEXT,
            audio_deleted_at  TIMESTAMPTZ,
            created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
            finished_at       TIMESTAMPTZ,
            CONSTRAINT ck_recording_tests_status
                CHECK (status IN ({STATUSES_SQL})),
            CONSTRAINT ck_recording_tests_failed_stage
                CHECK (failed_stage IS NULL OR failed_stage IN ({STAGES_SQL}))
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_recording_tests_campaign_id "
        "ON recording_tests (campaign_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS recording_tests")
