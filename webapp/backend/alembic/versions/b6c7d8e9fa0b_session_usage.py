"""record what each processing run of a session cost (#357)

Nothing in the product has ever recorded what a session costs to process. The
managed-tier price in the milestone review — about $0.95 a session, dominated by
ASR — is a projection from public rate cards, and a self-hoster has no figure at
all for the question they actually ask, which is how much GPU time an evening of
play occupies. Both are answerable from data the pipeline already has in hand
and throws away: the VAD pre-pass already computes seconds before and after,
every provider already reports its token counts, and both phases already have a
start and an end.

One row per *run*, appended. A retry, an admin reprocess and an erasure
regenerate each spend money, and collapsing them onto the session would make the
sessions that cost the most look like the cheapest. Failed runs are recorded for
the same reason: ASR completes long before most failures do, so a run that
transcribed three hours and then fell over in summarisation has already been
paid for.

New table, no backfill, nothing existing touched — there is nothing to backfill
from. Every column that can be counted is NOT NULL with a zero default, so a row
never has to be read as "0 or unknown"; the two cost columns are deliberately
nullable, because "self-hosted, no dollar figure applies" and "$0.00" are
different claims and only one of them belongs in a monthly total.

``status`` is Text, not an enum. It has two values today and adding a third
should not be a migration, and this repository has been bitten before by
``op.create_table`` with ``sa.Enum`` emitting a spurious ``CREATE TYPE``
(#feedback_alembic_enum).

Revision ID: b6c7d8e9fa0b
Revises: a5b6c7d8e9fa
Create Date: 2026-09-04

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

# revision identifiers, used by Alembic.
revision = "b6c7d8e9fa0b"
down_revision = "a5b6c7d8e9fa"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "session_usage",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "session_id",
            UUID(as_uuid=True),
            sa.ForeignKey("sessions.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        # Denormalised so the per-campaign monthly rollup is one indexed scan
        # rather than a join for a column that cannot change.
        sa.Column(
            "campaign_id",
            UUID(as_uuid=True),
            sa.ForeignKey("campaigns.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "wall_clock_seconds",
            sa.Float,
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("retry_count", sa.Integer, nullable=False, server_default="0"),
        # Summed across per-speaker tracks, before and after the VAD pre-pass.
        # Equal when VAD is off, so the reduction is always computable.
        sa.Column(
            "audio_seconds_submitted",
            sa.Float,
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "audio_seconds_transcribed",
            sa.Float,
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("asr_provider", sa.Text, nullable=True),
        sa.Column("asr_seconds", sa.Float, nullable=False, server_default=sa.text("0")),
        sa.Column("llm_provider", sa.Text, nullable=True),
        sa.Column("llm_model", sa.Text, nullable=True),
        sa.Column("llm_calls", sa.Integer, nullable=False, server_default="0"),
        sa.Column("llm_prompt_tokens", sa.Integer, nullable=False, server_default="0"),
        sa.Column(
            "llm_completion_tokens", sa.Integer, nullable=False, server_default="0"
        ),
        sa.Column("llm_cached_tokens", sa.Integer, nullable=False, server_default="0"),
        sa.Column("llm_seconds", sa.Float, nullable=False, server_default=sa.text("0")),
        # Nullable: NULL is "no dollar figure applies here", which is the normal
        # state on a self-hosted deployment and on any model the rate table does
        # not know. Numeric, not Float — money that is summed should not drift.
        sa.Column("asr_cost_usd", sa.Numeric(12, 6), nullable=True),
        sa.Column("llm_cost_usd", sa.Numeric(12, 6), nullable=True),
        sa.Column(
            "cost_is_estimate",
            sa.Boolean,
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column("pricing_as_of", sa.Date, nullable=True),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            # clock_timestamp(), not now(): now() is transaction-start time, so
            # rows written in one transaction tie and "newest first" stops
            # ordering anything.
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_session_usage_campaign_started",
        "session_usage",
        ["campaign_id", "started_at"],
    )
    op.create_index("ix_session_usage_started", "session_usage", ["started_at"])


def downgrade() -> None:
    op.drop_index("ix_session_usage_started", table_name="session_usage")
    op.drop_index("ix_session_usage_campaign_started", table_name="session_usage")
    op.drop_table("session_usage")
