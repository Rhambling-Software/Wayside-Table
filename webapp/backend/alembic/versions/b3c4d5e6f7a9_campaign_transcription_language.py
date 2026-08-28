"""per-campaign transcription language (#419)

The language a table speaks, as an ISO 639-1 code, or NULL to detect it from
the audio.

NULL is the default and stays the default. Defaulting to 'en' would silently
mistranscribe every non-English group until someone found the setting — a quiet
failure in place of a loud one, which is the wrong trade and the opposite of
what #347 was about.

Revision ID: b3c4d5e6f7a9
Revises: a2b3c4d5e6f8
Create Date: 2026-08-26

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "b3c4d5e6f7a9"
down_revision = "a2b3c4d5e6f8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "campaigns",
        sa.Column("transcription_language", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("campaigns", "transcription_language")
