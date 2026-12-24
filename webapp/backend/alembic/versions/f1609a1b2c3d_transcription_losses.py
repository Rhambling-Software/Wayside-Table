"""The speech a transcript is missing (#1609).

``summarisation_runs.transcription_losses``: how many clips of the recording
could not be transcribed, how long they were and when. NULL when nothing was
lost, and for every run made before this revision.

**Downgrade** drops the column.

Revision ID: f1609a1b2c3d
Revises: f1644a1b2c3d
Create Date: 2026-12-24

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "f1609a1b2c3d"
down_revision = "f1644a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE summarisation_runs ADD COLUMN transcription_losses JSONB")


def downgrade() -> None:
    op.execute("ALTER TABLE summarisation_runs DROP COLUMN transcription_losses")
