"""per-member erasure notes on sessions (#118)

Adds a nullable JSONB ``erasure_notes`` list to ``sessions``. Each element is a
``{note, member_user_id, erased_at}`` object appended whenever a member's
contributions are scrubbed from that session's transcript/recording, so multiple
erasures accumulate on the same session. Null until the first erasure touches a
session.

Revision ID: a2b3c4d5e6f7
Revises: f1a2b3c4d5e6
Create Date: 2026-07-18

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "a2b3c4d5e6f7"
down_revision = "f1a2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "sessions",
        sa.Column(
            "erasure_notes", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
    )


def downgrade() -> None:
    op.drop_column("sessions", "erasure_notes")
