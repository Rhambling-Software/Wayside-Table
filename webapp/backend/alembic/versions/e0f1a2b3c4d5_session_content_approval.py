"""session content approval

Adds ``sessions.content_approved_at`` / ``content_approved_by_id`` — GM
sign-off on the transcript/summary content, deliberately independent of
``audio_processing_status``, which now tracks only where the audio file
physically is. Backfills existing GM approvals from the audio-trash columns
so installs that already approved content under the old (audio-gated)
semantics don't lose that state.

Revision ID: e0f1a2b3c4d5
Revises: d9e0f1a2b3c4
Create Date: 2026-08-05

"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "e0f1a2b3c4d5"
down_revision = "d9e0f1a2b3c4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sessions",
        sa.Column("content_approved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "sessions",
        sa.Column(
            "content_approved_by_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )

    # Best-effort backfill: installs whose sessions were previously approved
    # under the old (audio-gated) semantics — where ``trashed`` meant "GM
    # approved" — carry that approval forward so they aren't re-offered for
    # no reason. This is best-effort, not exhaustive: installs whose sessions
    # already aged past the grace period had audio_trashed_at nulled by the
    # cleanup_trashed_audio sweep (reminder_tasks.py:2353-2356), so those
    # sessions will be re-offered for approval once. That's harmless and
    # idempotent — approving again just sets content_approved_at.
    op.execute(
        sa.text(
            """
            UPDATE sessions
            SET content_approved_at = audio_trashed_at,
                content_approved_by_id = audio_trashed_by_id
            WHERE audio_trashed_at IS NOT NULL
            """
        )
    )


def downgrade() -> None:
    op.drop_column("sessions", "content_approved_by_id")
    op.drop_column("sessions", "content_approved_at")
