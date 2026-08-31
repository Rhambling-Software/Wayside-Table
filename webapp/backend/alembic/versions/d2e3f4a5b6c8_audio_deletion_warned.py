"""remember that the deletion warning was already sent (#402)

A failed transcription's audio is the only copy of anything for that session —
no transcript was ever produced — and retention removes it when its grace
expires. Nothing told the GM. The countdown existed only on the admin
recordings page, so noticing required knowing to go and look.

The warning task runs daily, and a daily "your recording will be deleted"
message for the whole grace period trains a GM to ignore exactly the message
they must not ignore. This marker makes it once per trip through the trash.

Cleared wherever audio leaves the trash, so a recording that is restored and
later re-trashed is warned about again rather than silently skipped — the
failure mode a plain boolean would have.

Nullable, no backfill. NULL means "not warned yet", which is true of every
existing row: nothing sent these warnings before this column existed. The
alternative — treating existing rows as already warned — would suppress the
first warning for exactly the recordings closest to deletion.

Revision ID: d2e3f4a5b6c8
Revises: c1d2e3f4a5b7
Create Date: 2026-08-31

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "d2e3f4a5b6c8"
down_revision = "c1d2e3f4a5b7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sessions",
        sa.Column(
            "audio_deletion_warned_at", sa.DateTime(timezone=True), nullable=True
        ),
    )


def downgrade() -> None:
    op.drop_column("sessions", "audio_deletion_warned_at")
