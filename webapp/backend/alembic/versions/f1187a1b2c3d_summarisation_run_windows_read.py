"""Record what applied to a summary: windows read, prompt truncation (#1187).

Two nullable columns on ``summarisation_runs``, both additive:

* ``windows_read``: how many windows the transcript was read in. The session
  page says "Summarised in parts" only when this is above 1.
* ``prompt_truncated``: whether the check that logs "the prompt may have been
  truncated" fired on the run. Until now it was only a worker log line.

Existing runs read NULL ("not measured"); the page falls back to the stored
capability gaps for those.

**Downgrade** drops both columns; nothing else refers to them.

Revision ID: f1187a1b2c3d
Revises: e1158a1b2c3d
Create Date: 2026-10-14

"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "f1187a1b2c3d"
down_revision = "e1158a1b2c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE summarisation_runs ADD COLUMN windows_read INTEGER")
    op.execute("ALTER TABLE summarisation_runs ADD COLUMN prompt_truncated BOOLEAN")


def downgrade() -> None:
    op.execute("ALTER TABLE summarisation_runs DROP COLUMN prompt_truncated")
    op.execute("ALTER TABLE summarisation_runs DROP COLUMN windows_read")
